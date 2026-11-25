"""Register van aanduidingen: invoer, waarschuwingen, logo, inlezen, controle na verkiezing, schrappen en besluiten."""
import io
import os
import sys

import pytest
from docx import Document
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import aanduidingen as A  # noqa: E402
from app import documenten, opmaak, sjablonen  # noqa: E402
from tests.test_kern import con, importeer  # noqa: E402,F401


def logo(fmt="JPEG", maat=(300, 100), dpi=(300, 300)):
    buf = io.BytesIO()
    Image.new("RGB", maat, "white").save(buf, fmt, dpi=dpi)
    return buf.getvalue()


def test_opslaan_en_waarschuwingen(con):  # noqa: F811
    aid, w = A.opslaan(con, 1, {"aanduiding": "Lokaal Vooruit", "gemachtigde": "A. de Vries", "besluit_datum": "08-12-2025"}, 1)
    assert w == []
    a = con.execute("SELECT * FROM aanduiding WHERE id=?", (aid,)).fetchone()
    assert a["nr"] == 1 and a["besluit_datum"] == "2025-12-08"
    _, w = A.opslaan(con, 1, {"aanduiding": "Lokaal Vooruit!"}, 1)
    assert any("Lijkt op nr. 1" in x or "Staat al" in x for x in w)  # waarschuwing, geen fout
    _, w = A.opslaan(con, 1, {"aanduiding": "X" * 40}, 1)
    assert any("40 tekens" in x for x in w)
    with pytest.raises(A.RegisterFout):
        A.opslaan(con, 1, {"aanduiding": "Dubbel nummer", "nr": "1"}, 1)
    A.opslaan(con, 1, {"aanduiding": "Lokaal Vooruit Juinen"}, 1, aid)
    assert con.execute("SELECT wat FROM aanduiding_log WHERE aanduiding_id=? ORDER BY id DESC", (aid,)).fetchone()[0] == "aanduiding gewijzigd"


def test_logo_waarschuwt_maar_blokkeert_niet(con):  # noqa: F811
    aid, _ = A.opslaan(con, 1, {"aanduiding": "Groen Dichtbij"}, 1)
    assert A.zet_logo(con, aid, logo(), "logo.jpg", "2025-12-08", 1) == []
    w = A.zet_logo(con, aid, logo("PNG", (600, 200), (72, 72)), "logo.png", "", 1)
    assert len(w) == 4 and con.execute("SELECT logo_mime FROM aanduiding WHERE id=?", (aid,)).fetchone()[0] == "image/png"
    with pytest.raises(A.RegisterFout):
        A.zet_logo(con, aid, b"geen plaatje", "x.jpg", "", 1)
    A.bewaar_logo_eisen(con, 1, {"formaten": "png,jpeg", "dpi": "0", "min_breedte": "0", "max_breedte": "0", "max_hoogte": "0"}, 1)
    assert A.controleer_logo(logo("PNG", (600, 200), (72, 72)), A.logo_eisen(con, 1))[0] == []


def test_inlezen_csv_en_xlsx(con):  # noqa: F811
    csv = ("Nr;Partijnaam;Gemachtigde;Plv. gemachtigde;Datum registratie;Status;Geschrapt op\n"
           "3;Burgerbelang;C. Pieters;D. Smit;01-12-2021;geregistreerd;\n"
           "7;Oude Partij;E. Bos;;2017-11-20;geschrapt;2022-04-01\n"
           ";Samen Sterk;F. Kok;;31-12-2021;;\n").encode("cp1252")
    kop, rijen = A.lees_tabel(csv, "register.csv")
    t = A.raad_toewijzing(kop)
    assert t == {0: "nr", 1: "aanduiding", 2: "gemachtigde", 3: "pv_gemachtigde", 4: "besluit_datum", 5: "status", 6: "geschrapt_op"}
    uit = A.importeer(con, 1, kop, rijen, t, "overslaan", 1)
    assert uit["toegevoegd"] == 3
    r = {x["aanduiding"]: x for x in con.execute("SELECT * FROM aanduiding")}
    assert r["Burgerbelang"]["nr"] == 3 and r["Burgerbelang"]["besluit_datum"] == "2021-12-01"
    assert r["Oude Partij"]["status"] == "geschrapt" and r["Oude Partij"]["geschrapt_op"] == "2022-04-01"
    assert r["Samen Sterk"]["nr"] == 8
    # nogmaals: alles overslaan
    assert A.importeer(con, 1, kop, rijen, t, "overslaan", 1)["overgeslagen"] == ["Burgerbelang", "Oude Partij", "Samen Sterk"]
    # Excel
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["Aanduiding", "Vestigingsplaats"])
    ws.append(["Nieuwe Koers", "Juinen"])
    buf = io.BytesIO()
    wb.save(buf)
    kop, rijen = A.lees_tabel(buf.getvalue(), "r.xlsx")
    assert A.importeer(con, 1, kop, rijen, A.raad_toewijzing(kop), "overslaan", 1)["toegevoegd"] == 1
    with pytest.raises(A.RegisterFout):
        A.importeer(con, 1, kop, rijen, {1: "vestigingsplaats"}, "overslaan", 1)


def test_controle_na_verkiezing(con):  # noqa: F811
    for naam, datum in [("Lokaal Vooruit", "2021-12-01"), ("Groen", "2021-12-01"), ("Weg Partij", "2021-12-01"),
                        ("Te Laat", "2026-01-10"), ("Zonder Datum", "")]:
        A.opslaan(con, 1, {"aanduiding": naam, "verzoek_datum": datum, "waarborgsom_betaald": "2021-12-01"}, 1)
    pid, _ = importeer(con)  # lijsten: Lokaal Vooruit, Groen Dichtbij, Burgerbelang, Samen Sterk, Nieuwe Koers
    ctl = A.controle(con, pid)
    soort = {r["a"]["aanduiding"]: r["soort"] for r in ctl["regels"]}
    assert soort == {"Lokaal Vooruit": "meegedaan", "Groen": "controleren", "Weg Partij": "schrappen",
                     "Te Laat": "te_laat", "Zonder Datum": "schrappen"}
    assert ctl["uiterste"] == "2025-12-22"
    lv = next(r for r in ctl["regels"] if r["a"]["aanduiding"] == "Lokaal Vooruit")
    assert "terugbetaald" in lv["waarborgsom"]
    assert {l["naam"] for l in ctl["onbekend"]} == {"Burgerbelang", "Samen Sterk", "Nieuwe Koers"}
    assert ctl["aantal_schrappen"] == 2


def test_schrappen_besluiten_vernietigen(con):  # noqa: F811
    importeer(con)
    aid, _ = A.opslaan(con, 1, {"aanduiding": "Weg Partij", "statutaire_naam": "Vereniging Weg Partij", "vestigingsplaats": "Juinen",
                                "gemachtigde": "G. Visser", "pv_gemachtigde": "H. de Wit", "verzoek_datum": "2021-12-01"}, 1)
    ctx = A.context(con, aid)
    e = sjablonen.effectief(con, "besluit_registratie_aanduiding", 1, 1)
    docx, onbekend = documenten.vul(e["docx"], {k: v for k, v in ctx.items() if not k.startswith("_")})
    tekst = "\n".join(p.text for p in Document(io.BytesIO(docx)).paragraphs)
    assert onbekend == [] and "Vereniging Weg Partij, gevestigd te Juinen" in tekst and "artikel G 3 van de Kieswet" in tekst and "plaatsvervangend gemachtigde H. de Wit" in tekst
    assert "het gemeenteblad" in tekst and "zes dagen" in tekst
    with pytest.raises(A.RegisterFout):
        A.vernietig(con, aid, "Weg Partij", 1)
    A.schrap(con, aid, "d", "2026-03-25", "", 1)
    ctx = A.context(con, aid)
    e = sjablonen.effectief(con, "besluit_schrapping_aanduiding", 1, 1)
    docx, _ = documenten.vul(e["docx"], {k: v for k, v in ctx.items() if not k.startswith("_")})
    tekst = "\n".join(p.text for p in Document(io.BytesIO(docx)).paragraphs)
    assert "zevende lid, onder d" in tekst and "18 maart 2026 geen geldige kandidatenlijst" in tekst and "{{" not in tekst
    A.herstel(con, aid, 1)
    assert con.execute("SELECT status FROM aanduiding WHERE id=?", (aid,)).fetchone()[0] == "geregistreerd"
    A.schrap(con, aid, "b", "2026-04-01", "", 1)
    with pytest.raises(A.RegisterFout):
        A.vernietig(con, aid, "verkeerd", 1)
    A.vernietig(con, aid, "Weg Partij", 1)
    assert con.execute("SELECT COUNT(*) FROM aanduiding").fetchone()[0] == 0
    logs = con.execute("SELECT * FROM aanduiding_log").fetchall()
    assert len(logs) == 1 and "Visser" not in logs[0]["details"]


def test_publicatie(con):  # noqa: F811
    A.opslaan(con, 1, {"aanduiding": "Op Tijd", "verzoek_datum": "2025-12-01", "gemachtigde": "A. B"}, 1)
    A.opslaan(con, 1, {"aanduiding": "Te Laat", "verzoek_datum": "2026-01-05"}, 1)
    aid, _ = A.opslaan(con, 1, {"aanduiding": "Geschrapt"}, 1)
    A.schrap(con, aid, "b", "2025-06-01", "", 1)
    pub = A.publicatie(con, 1, "2026-03-18")
    assert [a["aanduiding"] for a in pub["rijen"]] == ["Op Tijd"]
    assert [a["aanduiding"] for a in A.publicatie(con, 1)["rijen"]] == ["Op Tijd", "Te Laat"]
    tekst = "\n".join(c.text for t in Document(io.BytesIO(A.publicatie_docx(con, 1, pub))).tables for r in t.rows for c in r.cells)
    assert "Op Tijd" in tekst and "A. B" in tekst
    assert "A. B" not in A.publicatie_csv(A.publicatie(con, 1, "", False)).decode("utf-8")


def test_registersjablonen_kennen_hun_velden():
    bekend = set(documenten.veldenlijst())
    for code in ("besluit_registratie_aanduiding", "besluit_schrapping_aanduiding"):
        assert set(opmaak.VELD.findall(opmaak.STANDAARD[code]["tekst"])) <= bekend


def test_testregister_juinen(con):  # noqa: F811
    from app import voorbeeld

    kop, _ = A.lees_tabel(voorbeeld.register_bestand("xlsx"), "t.xlsx")
    assert len(A.raad_toewijzing(kop)) == len(kop)  # alle kolommen herkend
    uit = voorbeeld.laad_register(con, 1, 1)
    assert uit["toegevoegd"] == 7 and uit["waarschuwingen"] == []
    assert voorbeeld.laad_register(con, 1, 1)["toegevoegd"] == 0  # tweede keer: alles overgeslagen
    pid, _ = importeer(con)
    soort = {r["a"]["aanduiding"]: r["soort"] for r in A.controle(con, pid)["regels"]}
    assert soort == {"Lokaal Vooruit": "meegedaan", "Burgerbelang": "meegedaan", "Groen Dichtbij": "meegedaan",
                     "Juinen Liberaal": "schrappen", "Samen Sterk": "meegedaan", "Dorpsbelangen Juinen": "te_laat"}
    logos = {r["aanduiding"]: r["logo"] for r in con.execute("SELECT aanduiding, logo FROM aanduiding")}
    eisen = A.logo_eisen(con, 1)
    assert A.controleer_logo(logos["Lokaal Vooruit"], eisen)[0] == []
    assert len(A.controleer_logo(logos["Burgerbelang"], eisen)[0]) >= 3
    assert con.execute("SELECT status FROM aanduiding WHERE aanduiding='Oude Haven Partij'").fetchone()[0] == "geschrapt"
