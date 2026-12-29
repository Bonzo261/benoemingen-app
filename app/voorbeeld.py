"""Voorbeeldverkiezing: de fictieve gemeenteraad van Juinen, om de app en de sjablonen te proberen.

Alle personen en adressen zijn verzonnen. De periode is gemarkeerd als voorbeeld; documenten
krijgen het kenmerk VOORBEELD.
"""
from __future__ import annotations

import csv
import io
import os
from datetime import date, timedelta

from . import aanduidingen, db, register

MAP = os.path.join(os.path.dirname(__file__), "voorbeeld")
CSB_KORT = "Voorbeeld Juinen"


def bestanden():
    return [(n, open(os.path.join(MAP, n), "rb").read()) for n in sorted(os.listdir(MAP)) if n.endswith(".xml")]


# ------------------------------------------------------------------ testregister van aanduidingen

# Kolomkoppen zoals een CSB ze in een eigen Excel-lijst zou kunnen hebben; de app herkent ze bij het inlezen.
REGISTER_KOP = ["Nr", "Partijnaam", "Statutaire naam", "Vestigingsplaats", "KvK-nummer", "Gemachtigde", "Plv. gemachtigde",
                "Datum verzoek", "Datum besluit", "Gemeenteblad", "Waarborgsom betaald", "Waarborgsom terug", "Status",
                "Geschrapt op", "Grond schrapping", "Opmerking"]

# Elke regel laat een andere uitkomst van de controle na GR 2026 zien (lijsten: Lokaal Vooruit, Groen Dichtbij,
# Burgerbelang, Samen Sterk en Nieuwe Koers; uiterste dag voor een verzoek: 22-12-2025).
REGISTER = [
    ["1", "Lokaal Vooruit", "Vereniging Lokaal Vooruit Juinen", "Juinen", "40123456", "A.M. de Vries", "B. Jansen",
     "20-11-2017", "27-11-2017", "Gemeenteblad 2017, 201745", "20-11-2017", "02-04-2018", "geregistreerd", "", "",
     "logo voldoet aan de eisen"],
    ["2", "Burgerbelang", "Vereniging Burgerbelang Juinen", "Juinen", "40234567", "C.J. Pieters", "D. Smit",
     "12-12-2009", "18-12-2009", "", "12-12-2009", "15-04-2010", "geregistreerd", "", "",
     "logo te groot en 72 dpi: geeft een waarschuwing"],
    ["3", "Oude Haven Partij", "Vereniging Oude Haven Partij", "Juinen", "40345678", "E. Bos", "",
     "02-12-2013", "09-12-2013", "Gemeenteblad 2013, 99812", "02-12-2013", "", "geschrapt", "01-04-2022", "d",
     "geen kandidatenlijst bij GR 2022"],
    ["4", "Groen Dichtbij", "Vereniging Groen Dichtbij", "Juinen", "40456789", "F. Kok", "G. Visser",
     "29-11-2021", "06-12-2021", "Gemeenteblad 2021, 345120", "29-11-2021", "", "geregistreerd", "", "",
     "waarborgsom nog niet terugbetaald"],
    ["5", "Juinen Liberaal", "Liberale Vereniging Juinen", "Juinen", "40567890", "H. de Wit", "I. Mulder",
     "30-11-2021", "06-12-2021", "Gemeenteblad 2021, 345121", "30-11-2021", "01-04-2022", "geregistreerd", "", "",
     "deed niet mee aan GR 2026: advies schrappen"],
    ["6", "Samen Sterk", "Vereniging Samen Sterk Juinen", "Juinen", "40678901", "J. Bakker", "K. Meijer",
     "08-12-2025", "15-12-2025", "Gemeenteblad 2025, 512300", "08-12-2025", "", "geregistreerd", "", "",
     "nieuw voor GR 2026"],
    ["7", "Dorpsbelangen Juinen", "Vereniging Dorpsbelangen Juinen", "Juinen", "40789012", "L. Hendriks", "",
     "08-01-2026", "15-01-2026", "Gemeenteblad 2026, 10422", "08-01-2026", "", "geregistreerd", "", "",
     "verzoek na de uiterste dag: geldt pas voor de volgende verkiezing"],
]
# Nieuwe Koers staat bewust niet in het register (bijvoorbeeld doorwerking van een landelijke registratie).


def register_bestand(vorm: str = "csv") -> bytes:
    if vorm == "xlsx":
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "Register"
        ws.append(REGISTER_KOP)
        for r in REGISTER:
            ws.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(REGISTER_KOP)
    w.writerows(REGISTER)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _logo(tekst, kleur, maat, dpi, fmt) -> bytes:
    from PIL import Image, ImageDraw

    im = Image.new("RGB", maat, "white")
    d = ImageDraw.Draw(im)
    d.rectangle([4, 4, maat[1] - 4, maat[1] - 4], fill=kleur)
    d.text((maat[1] + 10, maat[1] // 2 - 6), tekst, fill=kleur)
    buf = io.BytesIO()
    im.save(buf, fmt, dpi=(dpi, dpi))
    return buf.getvalue()


def laad_register(con, orgaan_id: int, gebruiker_id: int) -> dict:
    """Leest het testregister in (via dezelfde weg als een geüpload bestand) en zet twee logo's."""
    kop, rijen = aanduidingen.lees_tabel(register_bestand("csv"), "register_aanduidingen_juinen.csv")
    uit = aanduidingen.importeer(con, orgaan_id, kop, rijen, aanduidingen.raad_toewijzing(kop), "overslaan", gebruiker_id)
    for naam, data, datum in [
        ("Lokaal Vooruit", _logo("LOKAAL VOORUIT", (196, 18, 47), (300, 100), 300, "JPEG"), "2017-11-27"),
        ("Burgerbelang", _logo("BURGERBELANG", (31, 90, 160), (600, 200), 72, "PNG"), "2009-12-18"),
    ]:
        a = con.execute("SELECT id, logo FROM aanduiding WHERE orgaan_id=? AND aanduiding=?", (orgaan_id, naam)).fetchone()
        if a is not None and a["logo"] is None:
            ext = "jpg" if data[:2] == b"\xff\xd8" else "png"
            aanduidingen.zet_logo(con, a["id"], data, f"logo_{naam.lower().replace(' ', '_')}.{ext}", datum, gebruiker_id)
    return uit


def is_voorbeeld_orgaan(con, orgaan_id: int) -> bool:
    return con.execute("SELECT 1 FROM orgaan o JOIN csb c ON c.id=o.csb_id WHERE o.id=? AND c.korte_naam=?",
                       (orgaan_id, CSB_KORT)).fetchone() is not None


def laad(con, gebruiker_id: int, met_benoemingen: bool = True, met_register: bool = True) -> int:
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
            (cid, "de gemeenteraad van Juinen", "GR", "0124", "de voorzitter van de gemeenteraad van Juinen",
             "Griffie gemeente Juinen\nPostbus 2\n9100 AB Juinen", db.nu())).lastrowid
    else:
        oid = o["id"]
        if o["domein_id"] == "9999":  # tot 1.29.1: fictieve code 9999; nu 0124, zoals de fictieve testindeling van EML-tools
            con.execute("UPDATE orgaan SET domein_id='0124' WHERE id=?", (oid,))
    bestaand = con.execute("SELECT id FROM periode WHERE orgaan_id=? AND verkiezing_id='GR2026_Juinen'", (oid,)).fetchone()
    if bestaand:
        raise register.RegisterFout("Het voorbeeld Juinen is al ingelezen. Open het via het overzicht, of archiveer en "
                                    "vernietig het eerst als u opnieuw wilt beginnen.")
    if met_register and not con.execute("SELECT 1 FROM aanduiding WHERE orgaan_id=?", (oid,)).fetchone():
        laad_register(con, oid, gebruiker_id)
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
