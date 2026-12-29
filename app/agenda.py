"""Termijnen als agenda-afspraak (.ics, RFC 5545) om zelf in Outlook of een andere agenda te zetten.

Bewust geen abonnement (feed): een agenda kan niet inloggen, en Outlook en Google halen een feed op vanaf hun eigen
servers, die een Zetelwacht achter de firewall niet bereiken. Een los bestand werkt overal en de gebruiker kiest
zelf wat in zijn agenda komt.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from . import register

HERINNERING_DAGEN = 2


def _tekst(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _vouw(regel: str) -> str:
    """Regels langer dan 75 octetten vouwen (RFC 5545, 3.1)."""
    b = regel.encode()
    if len(b) <= 75:
        return regel
    delen, huidig = [], b""
    for teken in regel:
        t = teken.encode()
        if len(huidig) + len(t) > (75 if not delen else 74):
            delen.append(huidig.decode())
            huidig = b""
        huidig += t
    delen.append(huidig.decode())
    return "\r\n ".join(delen)


def ics(uid: str, dag: str, titel: str, omschrijving: str, url: str, herinnering: int = HERINNERING_DAGEN) -> bytes:
    """Eén afspraak voor de hele dag op `dag` (JJJJ-MM-DD), met een herinnering `herinnering` dagen eerder om 9:00."""
    d = date.fromisoformat(dag)
    nu = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    regels = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Zetelwacht//Termijnen//NL", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{nu}",
        f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
        f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}",
        f"SUMMARY:{_tekst(titel)}",
        f"DESCRIPTION:{_tekst(omschrijving + (chr(10) + chr(10) + url if url else ''))}",
        *([f"URL:{url}"] if url else []),
        "TRANSP:TRANSPARENT",
        "CLASS:PRIVATE",
    ]
    if herinnering:
        regels += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_tekst(titel)}",
                   f"TRIGGER:-P{herinnering - 1}DT15H", "END:VALARM"]  # middernacht min (x-1) dagen en 15 uur = 9:00, x dagen eerder
    regels += ["END:VEVENT", "END:VCALENDAR"]
    return ("\r\n".join(_vouw(r) for r in regels) + "\r\n").encode()


def _naam(k) -> str:
    return " ".join(x for x in (k["voorletters"], k["tussenvoegsel"], k["achternaam"]) if x)


def afspraak(con, soort: str, id_: int):
    """(periode_id, dag, titel, omschrijving, pad, bestandsnaam) voor een termijn, of None als er geen open termijn is."""
    if soort == "benoeming":
        b = con.execute("SELECT b.*, k.voorletters, k.tussenvoegsel, k.achternaam, o.naam AS orgaan FROM benoeming b "
                        "JOIN kandidaat k ON k.id=b.kandidaat_id JOIN periode p ON p.id=b.periode_id JOIN orgaan o ON o.id=p.orgaan_id "
                        "WHERE b.id=?", (id_,)).fetchone()
        if b is None or b["status"] != "open" or not b["uiterste_datum"]:
            return None
        return (b["periode_id"], b["uiterste_datum"], f"{_naam(b)}: laatste dag om de benoeming aan te nemen",
                f"Benoemd op {b['datum']} in {b['orgaan']}. Zonder bericht van aanneming geldt de benoeming als niet aangenomen (V 2).",
                f"/kandidaat/{b['kandidaat_id']}", f"aannemen_{b['achternaam']}")
    if soort == "vacature":
        v = con.execute("SELECT v.*, k.voorletters, k.tussenvoegsel, k.achternaam, o.naam AS orgaan FROM vacature v "
                        "JOIN kandidaat k ON k.id=v.kandidaat_id JOIN periode p ON p.id=v.periode_id JOIN orgaan o ON o.id=p.orgaan_id "
                        "WHERE v.id=?", (id_,)).fetchone()
        if v is None or v["status"] != "open":
            return None
        dag = register.termijn_csb(con, v)[0]
        wat = "vervanger" if v["soort"] == "tijdelijk" else "opvolger"
        return (v["periode_id"], dag, f"Plaats van {_naam(v)}: {wat} benoemen uiterlijk vandaag",
                f"De plaats in {v['orgaan']} viel open op {v['datum']}. Het CSB benoemt binnen 14 dagen (W 1, eerste lid).",
                f"/vacature/{v['id']}", f"benoemen_{v['achternaam']}")
    if soort == "vervanging":
        t = con.execute("SELECT t.*, k.voorletters, k.tussenvoegsel, k.achternaam, o.naam AS orgaan FROM tijdelijk_ontslag t "
                        "JOIN kandidaat k ON k.id=t.kandidaat_id JOIN periode p ON p.id=t.periode_id JOIN orgaan o ON o.id=p.orgaan_id "
                        "WHERE t.id=?", (id_,)).fetchone()
        if t is None or t["status"] != "lopend":
            return None
        return (t["periode_id"], t["einddatum"], f"{_naam(t)}: lidmaatschap herleeft, tijdelijke vervanging eindigt",
                f"Tijdelijk ontslag in {t['orgaan']} sinds {t['ingangsdatum']}. Met ingang van deze dag herleeft het lidmaatschap "
                "en eindigt de vervanging van rechtswege (X 12).", f"/kandidaat/{t['kandidaat_id']}", f"vervanging_{t['achternaam']}")
    return None
