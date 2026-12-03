"""Logging van Zetelwacht.

Twee soorten:
- het **logboek** in de database (tabel `logboek`, via db.log): wie deed wat en wanneer, met details. Per zittingsperiode
  te zien op de periodepagina; alles samen voor de applicatiebeheerder op Beheer → Logboek.
- de **technische log** naar stderr (containerlog in Docker, Plesk of ZimaOS; journal bij systemd): opstarten, fouten met
  traceback, achtergrondtaken, en een korte regel per logboekactie. Daarin staan geen details en geen persoonsgegevens:
  alleen de actie en de nummers van gebruiker en zittingsperiode.

Bewaartermijn (AVG): regels over inloggen en uitloggen worden standaard na 12 maanden opgeruimd, overige algemene regels
(zonder zittingsperiode) standaard nooit. Regels van een zittingsperiode blijven staan tot de periode wordt vernietigd.
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import os
import sys
from datetime import date, datetime, timedelta

from . import db

log = logging.getLogger("zetelwacht")

INLOG_ACTIES = ("ingelogd", "inloggen mislukt", "inloggen geblokkeerd", "uitgelogd")
STANDAARD_INLOG_MAANDEN = 12
STANDAARD_ALGEMEEN_MAANDEN = 0       # 0 = altijd bewaren
WAARSCHUW_MISLUKT_24U = 10           # melding bij Beheer bij zoveel mislukte inlogpogingen in 24 uur
PER_PAGINA = 200

SOORTEN = {
    "": "Alles",
    "inloggen": "Inloggen en uitloggen",
    "algemeen": "Beheer en overig (zonder zittingsperiode)",
    "periode": "Zittingsperioden",
}

_ingesteld = False


def stel_in() -> None:
    """Technische log naar stderr. Niveau via BENOEMINGEN_LOGNIVEAU (DEBUG, INFO, WARNING, ERROR; standaard INFO)."""
    global _ingesteld
    if _ingesteld:
        return
    niveau = getattr(logging, os.environ.get("BENOEMINGEN_LOGNIVEAU", "INFO").upper(), logging.INFO)
    h = logging.StreamHandler(sys.stderr)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(h)
    log.setLevel(niveau)
    log.propagate = False
    _ingesteld = True


def actie(actie_: str, gebruiker_id, periode_id) -> None:
    """Korte regel in de technische log bij elke logboekactie (zonder details)."""
    niveau = logging.WARNING if actie_ in ("inloggen mislukt", "inloggen geblokkeerd") else logging.INFO
    log.log(niveau, "logboek: %s (gebruiker %s%s)", actie_, gebruiker_id if gebruiker_id is not None else "-",
            f", periode {periode_id}" if periode_id is not None else "")


def ip(request) -> str:
    """IP-adres van de bezoeker. Uvicorn draait met --proxy-headers, dus achter een proxy is dit het adres uit
    X-Forwarded-For."""
    c = getattr(request, "client", None)
    return c.host if c else ""


# ------------------------------------------------------------------ zoeken

def _filter(f: dict):
    w, a = [], []
    soort = f.get("soort", "")
    if soort == "inloggen":
        w.append(f"l.actie IN ({','.join('?' * len(INLOG_ACTIES))})")
        a += list(INLOG_ACTIES)
    elif soort == "algemeen":
        w.append(f"l.periode_id IS NULL AND l.actie NOT IN ({','.join('?' * len(INLOG_ACTIES))})")
        a += list(INLOG_ACTIES)
    elif soort == "periode":
        w.append("l.periode_id IS NOT NULL")
    if f.get("periode_id"):
        w.append("l.periode_id=?")
        a.append(int(f["periode_id"]))
    if f.get("gebruiker_id"):
        w.append("l.gebruiker_id=?")
        a.append(int(f["gebruiker_id"]))
    if f.get("q"):
        w.append("(l.actie LIKE ? OR l.details LIKE ?)")
        a += [f"%{f['q']}%"] * 2
    if f.get("van"):
        w.append("l.op >= ?")
        a.append(str(f["van"]))
    if f.get("tot"):
        w.append("l.op < ?")
        a.append((date.fromisoformat(str(f["tot"])) + timedelta(days=1)).isoformat())
    return (" WHERE " + " AND ".join(w)) if w else "", a


SELECT = ("SELECT l.*, g.gebruikersnaam, p.verkiezing_id FROM logboek l LEFT JOIN gebruiker g ON g.id=l.gebruiker_id "
          "LEFT JOIN periode p ON p.id=l.periode_id")


def zoek(con, f: dict, pagina: int = 1):
    waar, a = _filter(f)
    totaal = con.execute(f"SELECT COUNT(*) FROM logboek l{waar}", a).fetchone()[0]
    regels = con.execute(f"{SELECT}{waar} ORDER BY l.id DESC LIMIT ? OFFSET ?",
                         a + [PER_PAGINA, (max(pagina, 1) - 1) * PER_PAGINA]).fetchall()
    return regels, totaal


def csv_export(con, f: dict) -> bytes:
    waar, a = _filter(f)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["id", "wanneer", "gebruiker", "zittingsperiode", "actie", "details"])
    for r in con.execute(f"{SELECT}{waar} ORDER BY l.id", a):
        w.writerow([r["id"], r["op"], r["gebruikersnaam"] or "", r["verkiezing_id"] or "", r["actie"], r["details"]])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def mislukt_recent(con, uren: int = 24) -> int:
    grens = (datetime.now() - timedelta(hours=uren)).replace(microsecond=0).isoformat(sep=" ")
    return con.execute("SELECT COUNT(*) FROM logboek WHERE actie IN ('inloggen mislukt', 'inloggen geblokkeerd') AND op >= ?",
                       (grens,)).fetchone()[0]


def mislukte_pogingen(con, gebruikersnaam: str, minuten: int = 15) -> int:
    """Mislukte inlogpogingen voor deze gebruikersnaam in de laatste minuten, na de laatste geslaagde inlog.

    Telt uit het logboek, zodat de blokkade een herstart van de container overleeft.
    """
    naam = gebruikersnaam[:80]
    grens = (datetime.now() - timedelta(minutes=minuten)).replace(microsecond=0).isoformat(sep=" ")
    gelukt = con.execute("SELECT MAX(l.op) FROM logboek l JOIN gebruiker g ON g.id = l.gebruiker_id"
                         " WHERE l.actie = 'ingelogd' AND g.gebruikersnaam = ?", (naam,)).fetchone()[0]
    if gelukt and gelukt > grens:
        grens = gelukt
    return con.execute("SELECT COUNT(*) FROM logboek WHERE actie = 'inloggen mislukt' AND op >= ? AND op > ?"
                       " AND json_extract(details, '$.gebruikersnaam') = ?",
                       (grens, gelukt or "", naam)).fetchone()[0]


# ------------------------------------------------------------------ bewaartermijn

def bewaartermijnen(con) -> dict:
    def getal(sleutel, standaard):
        try:
            return max(int(db.instelling(con, sleutel, str(standaard))), 0)
        except ValueError:
            return standaard
    return {"inlog": getal("log_inlog_maanden", STANDAARD_INLOG_MAANDEN),
            "algemeen": getal("log_algemeen_maanden", STANDAARD_ALGEMEEN_MAANDEN),
            "laatst": db.instelling(con, "log_opgeruimd", "")}


def _min_maanden(d: date, maanden: int) -> date:
    j, m = divmod(d.year * 12 + d.month - 1 - maanden, 12)
    m += 1
    dag = min(d.day, [31, 29 if j % 4 == 0 and (j % 100 or j % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
    return date(j, m, dag)


def opruimen(con, vandaag: date | None = None) -> dict:
    """Verwijdert regels ouder dan de bewaartermijn. Regels van een zittingsperiode blijven altijd staan."""
    vandaag = vandaag or date.today()
    t = bewaartermijnen(con)
    weg = {"inlog": 0, "algemeen": 0}
    q = ",".join("?" * len(INLOG_ACTIES))
    with db.transactie(con):
        if t["inlog"]:
            grens = _min_maanden(vandaag, t["inlog"]).isoformat()
            weg["inlog"] = con.execute(f"DELETE FROM logboek WHERE periode_id IS NULL AND actie IN ({q}) AND op < ?",
                                       (*INLOG_ACTIES, grens)).rowcount
        if t["algemeen"]:
            grens = _min_maanden(vandaag, t["algemeen"]).isoformat()
            weg["algemeen"] = con.execute(f"DELETE FROM logboek WHERE periode_id IS NULL AND actie NOT IN ({q}) "
                                          "AND actie <> 'logboek opgeruimd' AND op < ?", (*INLOG_ACTIES, grens)).rowcount
        db.zet_instelling(con, "log_opgeruimd", db.nu())
        if weg["inlog"] or weg["algemeen"]:
            db.log(con, None, None, "logboek opgeruimd", weg)
    if weg["inlog"] or weg["algemeen"]:
        log.info("logboek opgeruimd: %s inlogregels, %s overige regels", weg["inlog"], weg["algemeen"])
    return weg


async def planner():
    """Ruimt het logboek eens per dag op (en kort na het starten)."""
    await asyncio.sleep(60)
    while True:
        try:
            con = db.connect()
            try:
                opruimen(con)
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            log.exception("opruimen logboek mislukt")
        await asyncio.sleep(24 * 3600)
