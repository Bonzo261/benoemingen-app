"""Voorbeeldverkiezing: de fictieve gemeenteraad van Juinen, om de app en de sjablonen te proberen.

Alle personen en adressen zijn verzonnen. De periode is gemarkeerd als voorbeeld; documenten
krijgen het kenmerk VOORBEELD.
"""
from __future__ import annotations

import os
from datetime import date, timedelta

from . import db, register

MAP = os.path.join(os.path.dirname(__file__), "voorbeeld")
CSB_KORT = "Voorbeeld Juinen"


def bestanden():
    return [(n, open(os.path.join(MAP, n), "rb").read()) for n in sorted(os.listdir(MAP)) if n.endswith(".xml")]


def laad(con, gebruiker_id: int, met_benoemingen: bool = True) -> int:
    """Maakt (zo nodig) het voorbeeld-CSB en -orgaan en leest de verkiezing in. Geeft het periode-id terug."""
    c = con.execute("SELECT * FROM csb WHERE korte_naam=?", (CSB_KORT,)).fetchone()
    if c is None:
        cid = con.execute(
            "INSERT INTO csb (naam, korte_naam, voorzitter, plaatsvervanger, adres, plaats, aangemaakt) VALUES (?,?,?,?,?,?,?)",
            ("Centraal stembureau voor de verkiezing van de gemeenteraad van Juinen (voorbeeld)", CSB_KORT,
             "J.A. Voorbeeld", "P. Plaatsvervanger", "Postbus 1\n9100 AA Juinen", "Juinen", db.nu())).lastrowid
    else:
        cid = c["id"]
    o = con.execute("SELECT * FROM orgaan WHERE csb_id=? AND soort='GR'", (cid,)).fetchone()
    if o is None:
        oid = con.execute(
            "INSERT INTO orgaan (csb_id, naam, soort, domein_id, voorzitter_aanhef, adres, aangemaakt) VALUES (?,?,?,?,?,?,?)",
            (cid, "de gemeenteraad van Juinen", "GR", "9999", "de voorzitter van de gemeenteraad van Juinen",
             "Griffie gemeente Juinen\nPostbus 2\n9100 AB Juinen", db.nu())).lastrowid
    else:
        oid = o["id"]
    bestaand = con.execute("SELECT id FROM periode WHERE orgaan_id=? AND verkiezing_id='GR2026_Juinen'", (oid,)).fetchone()
    if bestaand:
        raise register.RegisterFout("Het voorbeeld Juinen is al ingelezen. Open het via het overzicht, of archiveer en "
                                    "vernietig het eerst als u opnieuw wilt beginnen.")
    inv, _, gelezen = register.lees_bestanden(bestanden())
    pid, _ = register.importeer(con, oid, inv, gelezen, gebruiker_id)
    # Termijnen vanaf vandaag, zodat ze in het voorbeeld lopen in plaats van al verstreken te zijn.
    vandaag = date.today()
    con.execute("UPDATE periode SET voorbeeld=1, eerste_vergadering=? WHERE id=?",
                ((vandaag + timedelta(days=14)).isoformat(), pid))
    if met_benoemingen:
        register.benoem_na_uitslag(con, pid, vandaag.isoformat(), gebruiker_id)
    db.log(con, gebruiker_id, pid, "voorbeeld Juinen geladen", {"met_benoemingen": met_benoemingen})
    return pid
