"""Termijnen volgens de Algemene termijnenwet (Atw) en de feestdagen.

- Atw art. 1 lid 1: een in een wet gestelde termijn die op een zaterdag, zondag of algemeen erkende feestdag
  eindigt, wordt verlengd tot en met de eerstvolgende dag die dat niet is.
- Atw art. 1 lid 2: geldt niet voor termijnen bepaald door terugrekening (bijv. de uiterste datum voor een verzoek
  tot registratie van een aanduiding).
- Atw art. 2: een termijn van ten minste drie dagen wordt zo nodig verlengd tot er ten minste twee gewone dagen in
  zitten.
- Atw art. 4: geldt niet voor termijnen van meer dan 90 dagen of meer dan twaalf weken (zoals 16 weken tijdelijk
  ontslag).
- Atw art. 3: algemeen erkende feestdagen, plus gelijkgestelde dagen (Goede Vrijdag; Koningsdag op 26 april als
  27 april een zondag is).

De feestdagen worden berekend. Daarnaast kan de appbeheerder extra (gelijkgestelde) dagen vastleggen, en controleert
de app af en toe online of de lijst van de Rijksoverheid nog dezelfde dagen noemt.
"""
from __future__ import annotations

import html as html_mod
import json
import os
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta

from . import db

WEEKDAGEN = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"]
MAANDEN = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober",
           "november", "december"]

# Namen zoals de Rijksoverheid ze noemt (genormaliseerd: kleine letters).
BEKENDE_NAMEN = {"nieuwjaarsdag", "goede vrijdag", "tweede paasdag", "koningsdag", "bevrijdingsdag", "hemelvaartsdag",
                 "tweede pinksterdag", "eerste en tweede kerstdag"}
BRON_URL = ("https://www.rijksoverheid.nl/vraag-en-antwoord/bescherming-van-consumenten/"
            "zijn-feestdagen-van-invloed-op-een-termijn-waarbinnen-ik-moet-reageren-of-betalen")
CONTROLE_INTERVAL_DAGEN = 30


def _pasen(jaar: int) -> date:
    """Eerste Paasdag (anonieme Gregoriaanse berekening)."""
    a = jaar % 19
    b, c = divmod(jaar, 100)
    d_, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d_ - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    maand, dag = divmod(h + l_ - 7 * m + 114, 31)
    return date(jaar, maand, dag + 1)


def wettelijke_feestdagen(jaar: int) -> dict[date, str]:
    p = _pasen(jaar)
    koning = date(jaar, 4, 27)
    if koning.weekday() == 6:
        koning = date(jaar, 4, 26)
    return {
        date(jaar, 1, 1): "Nieuwjaarsdag",
        p - timedelta(days=2): "Goede Vrijdag",
        p + timedelta(days=1): "Tweede Paasdag",
        koning: "Koningsdag",
        date(jaar, 5, 5): "Bevrijdingsdag",
        p + timedelta(days=39): "Hemelvaartsdag",
        p + timedelta(days=50): "Tweede Pinksterdag",
        date(jaar, 12, 25): "Eerste Kerstdag",
        date(jaar, 12, 26): "Tweede Kerstdag",
    }


# ------------------------------------------------------------------ extra dagen (appbeheerder)

def extra_dagen(con) -> dict[date, str]:
    if con is None:
        return {}
    try:
        lijst = json.loads(db.instelling(con, "feestdagen_extra", "[]") or "[]")
    except ValueError:
        return {}
    uit = {}
    for x in lijst:
        try:
            uit[date.fromisoformat(x["datum"])] = x.get("naam") or "Gelijkgestelde dag"
        except (KeyError, ValueError, TypeError):
            continue
    return uit


def voeg_extra_toe(con, datum: str, naam: str, gebruiker_id: int):
    try:
        dt = date.fromisoformat(datum)
    except ValueError:
        raise ValueError("Ongeldige datum.") from None
    naam = (naam or "").strip() or "Gelijkgestelde dag"
    lijst = [x for x in json.loads(db.instelling(con, "feestdagen_extra", "[]") or "[]") if x.get("datum") != dt.isoformat()]
    lijst.append({"datum": dt.isoformat(), "naam": naam})
    lijst.sort(key=lambda x: x["datum"])
    with db.transactie(con):
        db.zet_instelling(con, "feestdagen_extra", json.dumps(lijst, ensure_ascii=False))
        db.log(con, gebruiker_id, None, "feestdag toegevoegd", {"datum": dt.isoformat(), "naam": naam})


def verwijder_extra(con, datum: str, gebruiker_id: int):
    lijst = json.loads(db.instelling(con, "feestdagen_extra", "[]") or "[]")
    nieuw = [x for x in lijst if x.get("datum") != datum]
    with db.transactie(con):
        db.zet_instelling(con, "feestdagen_extra", json.dumps(nieuw, ensure_ascii=False))
        db.log(con, gebruiker_id, None, "feestdag verwijderd", {"datum": datum})


def feestdagen(jaar: int, con=None) -> dict[date, str]:
    uit = wettelijke_feestdagen(jaar)
    uit.update({k: v for k, v in extra_dagen(con).items() if k.year == jaar})
    return dict(sorted(uit.items()))


def vrij(dt: date, con=None) -> str:
    """Naam van de reden dat dt geen gewone dag is (zaterdag, zondag, feestdag), of een lege tekst."""
    if dt.weekday() == 5:
        return "zaterdag"
    if dt.weekday() == 6:
        return "zondag"
    return feestdagen(dt.year, con).get(dt, "")


# ------------------------------------------------------------------ termijnen

def einde(start: str, dagen: int, con=None) -> tuple[str, str]:
    """Laatste dag van een termijn van `dagen` dagen na `start` (ISO), volgens de Atw.
    Geeft (ISO-datum, uitleg). De uitleg is leeg als de termijn niet is verlengd."""
    s = date.fromisoformat(start[:10])
    kaal = s + timedelta(days=dagen)
    if dagen > 90:  # Atw art. 4: niet bij termijnen van meer dan 90 dagen
        return kaal.isoformat(), ""
    e = kaal
    redenen = []
    while (r := vrij(e, con)):
        redenen.append(r)
        e += timedelta(days=1)
    if dagen >= 3:  # Atw art. 2: ten minste twee gewone dagen in de termijn
        def gewone(tot):
            return sum(1 for i in range(1, (tot - s).days + 1) if not vrij(s + timedelta(days=i), con))
        while gewone(e) < 2:
            e += timedelta(days=1)
            while vrij(e, con):
                e += timedelta(days=1)
            redenen.append("minder dan twee gewone dagen")
    if e == kaal:
        return kaal.isoformat(), ""
    waarom = ", ".join(dict.fromkeys(redenen))
    return e.isoformat(), (f"Verlengd van {lang(kaal)} tot en met {lang(e)} ({waarom}; artikel "
                           f"{'2' if 'minder dan twee gewone dagen' in redenen else '1'} Algemene termijnenwet).")


def lang(dt: date | str) -> str:
    if isinstance(dt, str):
        dt = date.fromisoformat(dt[:10])
    return f"{WEEKDAGEN[dt.weekday()]} {dt.day} {MAANDEN[dt.month - 1]} {dt.year}"


def uitleg(start: str, dagen: int, con=None) -> str:
    return einde(start, dagen, con)[1]


# ------------------------------------------------------------------ online controle

def _li_teksten(pagina: str) -> list[list[str]]:
    """Alle <ul>-lijsten op de pagina, als lijst van (genormaliseerde) teksten van de <li>'s."""
    uit = []
    for ul in re.findall(r"<ul\b[^>]*>(.*?)</ul>", pagina, re.S | re.I):
        items = []
        for li in re.findall(r"<li\b[^>]*>(.*?)</li>", ul, re.S | re.I):
            t = html_mod.unescape(re.sub(r"<[^>]+>", " ", li))
            t = re.sub(r"\s+", " ", t).strip().strip(";.,").lower()
            if t:
                items.append(t)
        uit.append(items)
    return uit


def vergelijk(pagina: str) -> dict:
    """Vergelijkt de pagina van de Rijksoverheid met de bekende namen."""
    lijsten = [lst for lst in _li_teksten(pagina) if "nieuwjaarsdag" in lst]
    if not lijsten:
        return {"status": "onbekend", "tekst": "De lijst met feestdagen is niet gevonden op de pagina. Mogelijk is de "
                "pagina veranderd; controleer de feestdagen zelf.", "namen": [], "nieuw": [], "weg": []}
    namen = lijsten[0]
    nieuw = sorted(n for n in namen if n not in BEKENDE_NAMEN)
    weg = sorted(n for n in BEKENDE_NAMEN if n not in namen)
    if nieuw or weg:
        delen = []
        if nieuw:
            delen.append("nieuw genoemd: " + ", ".join(nieuw))
        if weg:
            delen.append("niet meer genoemd: " + ", ".join(weg))
        return {"status": "afwijkend", "tekst": "De Rijksoverheid noemt andere dagen dan de app (" + "; ".join(delen) +
                "). Ga na of een dag is gelijkgesteld en leg die zo nodig vast bij Beheer → Feestdagen.",
                "namen": namen, "nieuw": nieuw, "weg": weg}
    return {"status": "gelijk", "tekst": "De lijst van de Rijksoverheid komt overeen met de app.", "namen": namen,
            "nieuw": [], "weg": []}


def haal_pagina(url: str | None = None, timeout: int = 15) -> str:
    url = url or os.environ.get("BENOEMINGEN_FEESTDAGEN_URL", BRON_URL)
    req = urllib.request.Request(url, headers={"User-Agent": "Zetelwacht/termijnen-controle"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (vaste https-bron)
        return r.read(2_000_000).decode("utf-8", "replace")


def controleer_online(con, ophalen=None) -> dict:
    """Haalt de pagina op en slaat de uitkomst op. `ophalen` kan in tests worden vervangen."""
    nu = datetime.now().replace(microsecond=0).isoformat(sep=" ")
    try:
        pagina = (ophalen or haal_pagina)()
        uitkomst = vergelijk(pagina)
    except Exception as e:  # noqa: BLE001 — netwerkfouten mogen de app nooit hinderen
        uitkomst = {"status": "fout", "tekst": f"De online controle is niet gelukt ({type(e).__name__}). De app rekent "
                    "gewoon met de eigen lijst.", "namen": [], "nieuw": [], "weg": []}
        import logging
        logging.getLogger("zetelwacht.feestdagen").warning("online controle feestdagen mislukt: %s", e)
    uitkomst["op"] = nu
    uitkomst["bron"] = os.environ.get("BENOEMINGEN_FEESTDAGEN_URL", BRON_URL)
    if uitkomst["status"] != "fout":
        import logging
        logging.getLogger("zetelwacht.feestdagen").info("online controle feestdagen: %s", uitkomst["status"])
    with db.transactie(con):
        db.zet_instelling(con, "feestdagen_controle", json.dumps(uitkomst, ensure_ascii=False))
        if uitkomst["status"] != "gelijk":
            db.log(con, None, None, "feestdagen online controle", {"status": uitkomst["status"], "tekst": uitkomst["tekst"]})
    return uitkomst


def laatste_controle(con) -> dict | None:
    try:
        return json.loads(db.instelling(con, "feestdagen_controle", "") or "null")
    except ValueError:
        return None


def online_aan() -> bool:
    return os.environ.get("BENOEMINGEN_FEESTDAGEN_ONLINE", "1") != "0"


def is_aan_de_beurt(con, nu: datetime | None = None) -> bool:
    if not online_aan():
        return False
    laatst = laatste_controle(con)
    if not laatst or not laatst.get("op"):
        return True
    nu = nu or datetime.now()
    try:
        vorige = datetime.fromisoformat(laatst["op"])
    except ValueError:
        return True
    wacht = 1 if laatst.get("status") == "fout" else CONTROLE_INTERVAL_DAGEN  # na een fout morgen opnieuw
    return nu - vorige >= timedelta(days=wacht)


async def planner(interval: int = 3600):
    """Achtergrondtaak: kijkt elk uur of de online controle aan de beurt is (standaard elke 30 dagen)."""
    import asyncio

    def ronde():
        con = db.connect()
        try:
            if is_aan_de_beurt(con):
                controleer_online(con)
        finally:
            con.close()

    await asyncio.sleep(30)  # niet tegelijk met het opstarten
    while True:
        try:
            await asyncio.to_thread(ronde)
        except Exception as e:  # noqa: BLE001
            import logging
            logging.getLogger("zetelwacht.feestdagen").exception("planner feestdagen: %s", e)
        await asyncio.sleep(interval)
