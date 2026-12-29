"""Deelname aan een aankomende verkiezing, logo's publiceren en het pakket voor de drukker."""
import csv
import io
import os
import sys
import zipfile

import pytest
from docx import Document
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import aanduidingen as A  # noqa: E402
from app import deelname, voorbeeld  # noqa: E402
from tests.test_kern import con  # noqa: F401,E402


@pytest.fixture
def plan(con):  # noqa: F811
    voorbeeld.laad_register(con, 1, 1)  # zeven aanduidingen, twee met logo
    pid = deelname.nieuw_plan(con, 1, "Gemeenteraadsverkiezing 2030", "2030-03-13", 1)
    return deelname.plan(con, pid, 1)


def ids(con):  # noqa: F811
    return {r["aanduiding"]: r["id"] for r in con.execute("SELECT id, aanduiding FROM aanduiding")}


def logo_png():
    buf = io.BytesIO()
    Image.new("RGB", (300, 100), "navy").save(buf, "PNG", dpi=(300, 300))
    return buf.getvalue()


def test_deelname_en_waarschuwingen(con, plan):  # noqa: F811
    i = ids(con)
    deelname.bewaar(con, plan, {i["Lokaal Vooruit"]: (True, "1"), i["Burgerbelang"]: (True, "1"), i["Samen Sterk"]: (True, ""),
                                i["Groen Dichtbij"]: (False, "4")}, 1)
    g = deelname.regels(con, plan)
    w = {r["naam"]: r["waarschuwingen"] for r in g["mee"]}
    assert set(w) == {"Lokaal Vooruit", "Burgerbelang", "Samen Sterk"}
    assert any("vaker" in x for x in w["Lokaal Vooruit"]) and any("logo:" in x for x in w["Burgerbelang"])
    assert w["Samen Sterk"] == ["geen lijstnummer"]
    # uitzetten verwijdert de deelname weer
    deelname.bewaar(con, plan, {i["Burgerbelang"]: (False, "")}, 1)
    assert "Burgerbelang" not in [r["naam"] for r in deelname.regels(con, plan)["mee"]]
    with pytest.raises(deelname.DeelnameFout):
        deelname.bewaar(con, plan, {i["Lokaal Vooruit"]: (True, "-3")}, 1)


def test_te_late_registratie(con):  # noqa: F811
    voorbeeld.laad_register(con, 1, 1)
    p = deelname.plan(con, deelname.nieuw_plan(con, 1, "GR 2026", "2026-03-18", 1), 1)
    deelname.bewaar(con, p, {ids(con)["Dorpsbelangen Juinen"]: (True, "6")}, 1)
    assert "geldt nog niet" in deelname.regels(con, p)["mee"][0]["waarschuwingen"][0]


def test_pakket_voor_de_drukker(con, plan):  # noqa: F811
    i = ids(con)
    deelname.bewaar(con, plan, {i["Lokaal Vooruit"]: (True, "1"), i["Groen Dichtbij"]: (True, "2"),
                                i["Burgerbelang"]: (True, "3")}, 1)
    deelname.extra(con, plan, "Landelijke Partij", "4", logo_png(), "lp.png", 1)
    data = deelname.drukker_zip(con, plan, 1)
    z = zipfile.ZipFile(io.BytesIO(data))
    namen = z.namelist()
    assert "logos/lijst_01_lokaal_vooruit.jpg" in namen and "logos/lijst_03_burgerbelang.png" in namen
    assert "logos/lijst_04_landelijke_partij.png" in namen
    assert not any("groen" in n for n in namen if n.startswith("logos/"))  # geen logo, wel in het overzicht
    # ongewijzigde originelen
    lv = con.execute("SELECT logo FROM aanduiding WHERE aanduiding='Lokaal Vooruit'").fetchone()[0]
    assert z.read("logos/lijst_01_lokaal_vooruit.jpg") == lv
    rijen = list(csv.reader(io.StringIO(z.read("overzicht.csv").decode("utf-8-sig")), delimiter=";"))
    assert [r[0] for r in rijen[1:]] == ["1", "2", "3", "4"] and rijen[2][3] == "" and rijen[4][2] == "nee"
    assert "overzicht.docx" in namen and "LEESMIJ.txt" in namen
    d = Document(io.BytesIO(z.read("overzicht.docx")))
    assert len(d.inline_shapes) == 3  # drie logo's in het overzicht
    with pytest.raises(deelname.DeelnameFout):
        deelname.drukker_zip(con, deelname.plan(con, deelname.nieuw_plan(con, 1, "Leeg", "2034-03-15", 1), 1))


def test_logos_publiceren(con, plan):  # noqa: F811
    pub = A.publicatie(con, 1)
    z = zipfile.ZipFile(io.BytesIO(A.logos_zip(con, 1, pub)))
    assert sorted(n for n in z.namelist() if n.startswith("logos/")) == ["logos/01_lokaal_vooruit.jpg", "logos/02_burgerbelang.png"]
    d = Document(io.BytesIO(A.publicatie_docx(con, 1, pub)))
    assert len(d.inline_shapes) == 2


def test_vernietigen_haalt_deelname_weg(con, plan):  # noqa: F811
    i = ids(con)
    deelname.bewaar(con, plan, {i["Juinen Liberaal"]: (True, "5")}, 1)
    A.schrap(con, i["Juinen Liberaal"], "d", "2026-04-01", "", 1)
    A.vernietig(con, i["Juinen Liberaal"], "Juinen Liberaal", 1)
    assert con.execute("SELECT COUNT(*) FROM deelname").fetchone()[0] == 0


TD = os.path.join(os.path.dirname(os.path.dirname(__file__)), "testdata")


def test_deelname_uit_kandidatenlijsten(con):  # noqa: F811
    voorbeeld.laad_register(con, 1, 1)
    p = deelname.plan(con, deelname.nieuw_plan(con, 1, "GR 2026", "2026-03-18", 1), 1)
    i = ids(con)
    deelname.bewaar(con, p, {i["Burgerbelang"]: (True, "9"), i["Dorpsbelangen Juinen"]: (True, "7")}, 1)
    data = open(os.path.join(TD, "Kandidatenlijsten_GR2026_Juinen.eml.xml"), "rb").read()
    m = deelname.uit_kandidatenlijsten(con, p, [("k.xml", data), ("x.xml", b"<geen/>")], 1)
    tekst = " ".join(t for _, t in m)
    mee = {r["naam"]: r["lijstnummer"] for r in deelname.regels(con, p)["mee"]}
    namen = [a for a in mee if a in i]
    assert {"Lokaal Vooruit", "Burgerbelang", "Groen Dichtbij", "Samen Sterk"} <= set(namen)
    assert mee["Burgerbelang"] != 9 and "Lijstnummer aangepast: Burgerbelang (9" in tekst
    assert "Aangevinkt, maar niet in de kandidatenlijsten: Dorpsbelangen Juinen" in tekst
    assert "x.xml" in tekst  # geen 230: overgeslagen met melding
    # wat niet in het register staat, komt erbij als lijst buiten het register; nog eens inlezen geeft geen dubbele
    buiten = [r for r in deelname.regels(con, p)["regels"] if r["soort"] == "extra"]
    deelname.uit_kandidatenlijsten(con, p, [("k.xml", data)], 1)
    assert len([r for r in deelname.regels(con, p)["regels"] if r["soort"] == "extra"]) == len(buiten)
    with pytest.raises(deelname.DeelnameFout):
        deelname.uit_kandidatenlijsten(con, p, [("x.xml", b"<geen/>")], 1)
