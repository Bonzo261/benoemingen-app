"""Tijdelijke vervanging wegens zwangerschap en bevalling of ziekte (Kieswet X 10 – X 12)."""
import io
import os
import sys

import pytest
from docx import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, register  # noqa: E402
from tests.test_kern import con, importeer, k  # noqa: E402,F401


@pytest.fixture
def raad(con):  # noqa: F811
    """Ingelezen periode, eerste vergadering 26-3-2026, iedereen toegelaten."""
    pid, _ = importeer(con)
    con.execute("UPDATE periode SET eerste_vergadering='2026-03-26' WHERE id=?", (pid,))
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    toelaten(con)
    return con, pid


def toelaten(con, datum="2026-03-26"):
    for row in con.execute("SELECT id FROM benoeming WHERE status='open'").fetchall():
        register.registreer_besluit_benoemde(con, row["id"], "aangenomen", datum, 1)
        register.registreer_besluit_benoemde(con, row["id"], "toegelaten", datum, 1)


def vac(con, vid):
    return con.execute("SELECT * FROM vacature WHERE id=?", (vid,)).fetchone()


def test_tijdelijk_ontslag_en_vervanger(raad):
    con, pid = raad
    lid = k(con, 2, 1)
    vid = register.verleen_tijdelijk_ontslag(con, lid["id"], "ziekte", "2026-09-01", "2026-09-02", 1)
    v = vac(con, vid)
    assert v["soort"] == "tijdelijk" and v["einddatum"] == "2026-12-23"  # 16 weken na 2 september
    assert k(con, 2, 1)["status"] == "tijdelijk_ontslag"
    opv, uit, _ = register.zoek_opvolger(con, vid)
    assert opv["positie"] == 7
    bid = register.benoem_opvolger(con, vid, "2026-09-03", 1)
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (bid,)).fetchone()
    # na de eerste vergadering, toch 10 dagen (X 12 lid 1)
    assert b["termijn_dagen"] == 10 and b["uiterste_datum"] == "2026-09-14"  # 13-9 is een zondag (Atw art. 1)
    assert brieven.besluitsjabloon(con, bid) == "besluit_w1-3"  # ook bij tijdelijk ontslag model W 1-3
    toelaten(con, "2026-09-10")
    assert k(con, 2, 7)["status"] == "lid" and k(con, 2, 7)["vervanger_van"] is not None
    # het lid met tijdelijk ontslag blijft buiten beschouwing bij een andere vacature (W 2 onder b)
    assert "onder b" in register.uitsluitingsreden(con, k(con, 2, 1), None)
    # einde van rechtswege
    assert register.verwerk_einde_vervangingen(con, pid, "2026-12-22") == []
    m = register.verwerk_einde_vervangingen(con, pid, "2026-12-23")
    assert len(m) == 2
    assert k(con, 2, 1)["status"] == "lid"
    assert k(con, 2, 7)["status"] == "vertrokken" and k(con, 2, 7)["vervanger_van"] is None
    # oud-vervanger komt later weer in aanmerking
    vid2 = register.registreer_vertrek(con, k(con, 2, 3)["id"], "ontslag", "2027-01-10", 1)
    opv, _, _ = register.zoek_opvolger(con, vid2)
    assert opv["positie"] == 7


def test_zwangerschap_termijnvenster(raad):
    con, pid = raad
    lid = k(con, 1, 2)["id"]
    with pytest.raises(register.RegisterFout, match="tussen zes en vier weken"):
        register.verleen_tijdelijk_ontslag(con, lid, "zwangerschap", "2026-05-01", "2026-05-01", 1, bevallingsdatum="2026-07-01")
    vid = register.verleen_tijdelijk_ontslag(con, lid, "zwangerschap", "2026-05-01", "2026-05-20", 1, bevallingsdatum="2026-07-01")
    assert vac(con, vid)["einddatum"] == "2026-09-09"


def test_maximaal_drie_keer(raad):
    con, pid = raad
    lid = k(con, 1, 4)["id"]
    for i, (start, eind) in enumerate([("2026-04-01", "2026-07-22"), ("2026-08-01", "2026-11-21"), ("2026-12-01", "2027-03-23")]):
        register.verleen_tijdelijk_ontslag(con, lid, "ziekte", start, start, 1)
        register.verwerk_einde_vervangingen(con, pid, eind)
        assert k(con, 1, 4)["status"] == "lid"
    with pytest.raises(register.RegisterFout, match="al 3 keer"):
        register.verleen_tijdelijk_ontslag(con, lid, "ziekte", "2027-04-01", "2027-04-01", 1)


def test_vervanger_vertrekt_nieuwe_vervanger_voor_rest(raad):
    con, pid = raad
    vid = register.verleen_tijdelijk_ontslag(con, k(con, 2, 1)["id"], "ziekte", "2026-09-01", "2026-09-02", 1)
    register.benoem_opvolger(con, vid, "2026-09-03", 1)
    toelaten(con, "2026-09-10")
    vid2 = register.registreer_vertrek(con, k(con, 2, 7)["id"], "ontslag", "2026-10-01", 1)
    v2 = vac(con, vid2)
    assert v2["soort"] == "tijdelijk" and v2["einddatum"] == "2026-12-23"
    opv, _, _ = register.zoek_opvolger(con, vid2)
    assert opv["positie"] == 8
    bid = register.benoem_opvolger(con, vid2, "2026-10-02", 1)
    assert con.execute("SELECT termijn_dagen FROM benoeming WHERE id=?", (bid,)).fetchone()[0] == 10


def test_vervanger_weigert(raad):
    con, pid = raad
    vid = register.verleen_tijdelijk_ontslag(con, k(con, 2, 1)["id"], "ziekte", "2026-09-01", "2026-09-02", 1)
    bid = register.benoem_opvolger(con, vid, "2026-09-03", 1)
    register.registreer_besluit_benoemde(con, bid, "niet_aangenomen", "2026-09-05", 1)
    nieuw = con.execute("SELECT * FROM vacature WHERE status='open'").fetchone()
    assert nieuw["soort"] == "tijdelijk" and nieuw["reden"] == "niet_aangenomen"
    opv, uit, _ = register.zoek_opvolger(con, nieuw["id"])
    assert opv["positie"] == 8 and any("onder d" in r for _, r in uit)
    bid2 = register.benoem_opvolger(con, nieuw["id"], "2026-09-06", 1)
    assert brieven.besluitsjabloon(con, bid2) == "besluit_w1-1"  # vervanger nam niet aan: model W 1-1


def test_vervanger_krijgt_vaste_plaats(raad):
    """W 2 onder e: een tijdelijke vervanger komt wel in aanmerking voor een vaste plaats (X 12 lid 3: nieuwe vervanger)."""
    con, pid = raad
    vid = register.verleen_tijdelijk_ontslag(con, k(con, 2, 1)["id"], "ziekte", "2026-09-01", "2026-09-02", 1)
    register.benoem_opvolger(con, vid, "2026-09-03", 1)
    toelaten(con, "2026-09-10")
    # een ander lid van lijst 2 vertrekt definitief
    vast = register.registreer_vertrek(con, k(con, 2, 2)["id"], "ontslag", "2026-10-01", 1)
    opv, _, _ = register.zoek_opvolger(con, vast)
    assert opv["positie"] == 7  # de zittende vervanger
    bid = register.benoem_opvolger(con, vast, "2026-10-02", 1)
    assert k(con, 2, 7)["status"] == "lid"  # blijft vervanger tot de toelating in de vaste plaats
    assert con.execute("SELECT termijn_dagen FROM benoeming WHERE id=?", (bid,)).fetchone()[0] == 28
    toelaten(con, "2026-10-15")
    assert k(con, 2, 7)["vervanger_van"] is None
    rest = con.execute("SELECT * FROM vacature WHERE status='open'").fetchone()
    assert rest["soort"] == "tijdelijk" and rest["reden"] == "vervanger_weg" and rest["einddatum"] == "2026-12-23"
    opv, _, _ = register.zoek_opvolger(con, rest["id"])
    assert opv["positie"] == 2  # het oud-lid van wie de plaats is vervuld, komt weer in aanmerking (W 2 onder g)
    register.zet_vlag(con, k(con, 2, 2)["id"], "wil_niet", True, 1)
    opv, _, _ = register.zoek_opvolger(con, rest["id"])
    assert opv["positie"] == 8
    # het verlopen tijdelijk ontslag laat de nu vaste opvolger met rust
    register.verwerk_einde_vervangingen(con, pid, "2026-12-23")
    assert k(con, 2, 7)["status"] == "lid" and k(con, 2, 1)["status"] == "lid"


def test_vervanger_komt_niet_in_aanmerking_voor_andere_tijdelijke_plaats(raad):
    con, pid = raad
    v1 = register.verleen_tijdelijk_ontslag(con, k(con, 2, 1)["id"], "ziekte", "2026-09-01", "2026-09-02", 1)
    register.benoem_opvolger(con, v1, "2026-09-03", 1)
    toelaten(con, "2026-09-10")
    v2 = register.verleen_tijdelijk_ontslag(con, k(con, 2, 2)["id"], "ziekte", "2026-09-15", "2026-09-16", 1)
    opv, uit, _ = register.zoek_opvolger(con, v2)
    assert opv["positie"] == 8


def test_documenten_vervanging(raad):
    con, pid = raad
    vid = register.verleen_tijdelijk_ontslag(con, k(con, 2, 1)["id"], "zwangerschap", "2026-08-20", "2026-08-25", 1,
                                             bevallingsdatum="2026-10-01")
    bid = register.benoem_opvolger(con, vid, "2026-08-26", 1)
    teksten = {}
    for sj in ("besluit_w1-3", "besluit_x12", "kennisgeving_benoemde", "kennisgeving_orgaan", "einde_vervanging",
               "mededeling_w7"):
        did = brieven.maak(con, bid, sj, 1, pdf=False)
        d = Document(io.BytesIO(con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()[0]))
        t = "\n".join(p.text for p in d.paragraphs) + "\n".join(c.text for tb in d.tables for r in tb.rows for c in r.cells)
        assert "{{" not in t, sj
        teksten[sj] = t
    w13 = teksten["besluit_w1-3"]
    assert "tijdelijk ontslag genomen wegens zwangerschap en bevalling (artikel X 10 van de Kieswet)" in w13
    # de vervanger is lid tot en met de dag vóór het herleven van het lidmaatschap (15 december)
    assert "De benoeming geldt tot en met 14 december 2026." in w13 and "tijdelijke vervanging van" in w13 and "X 12" in w13
    assert "tot en met 14 december 2026" in teksten["mededeling_w7"]
    assert "15 december 2026" in teksten["besluit_x12"]  # het oude sjabloon blijft werken
    assert "10 dagen" in teksten["kennisgeving_benoemde"] and "15 december 2026" in teksten["kennisgeving_benoemde"]
    assert "15 december 2026" in teksten["einde_vervanging"]


def test_vernietigen_met_tijdelijke_vervanging(raad):
    con, pid = raad
    vid = register.verleen_tijdelijk_ontslag(con, k(con, 2, 1)["id"], "ziekte", "2026-09-01", "2026-09-02", 1)
    bid = register.benoem_opvolger(con, vid, "2026-09-03", 1)
    toelaten(con, "2026-09-10")
    brieven.maak(con, bid, "besluit_x12", 1, pdf=False)
    register.archiveer(con, pid, True, 1)
    t = register.vernietig_periode(con, pid, "GR2026_Juinen", 1)
    assert t["tijdelijk_ontslag"] == 1
    assert con.execute("SELECT COUNT(*) FROM tijdelijk_ontslag").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM kandidaat").fetchone()[0] == 0


def test_tijdlijn_toont_vervanger_als_huidige_bezetter(raad):
    from app import overzicht
    con, pid = raad
    lid = k(con, 2, 1)
    vid = register.verleen_tijdelijk_ontslag(con, lid["id"], "ziekte", "2026-09-01", "2026-09-02", 1)
    register.benoem_opvolger(con, vid, "2026-09-03", 1)

    def zetel():
        return next(z for z in overzicht.tijdlijnen(con, pid) if z["nu"] and z["nu"]["id"] == lid["id"])
    z = zetel()
    assert z["vervanger"] is None  # vervanger nog niet toegelaten
    toelaten(con, "2026-09-10")
    z = zetel()
    assert z["vervanger"]["kandidaat"]["positie"] == 7 and z["vervanger"]["tot"] == "2026-12-23"
    assert any("(ziekte)" in g["tekst"] for g in z["gebeurtenissen"])
    register.verwerk_einde_vervangingen(con, pid, "2026-12-23")
    assert zetel()["vervanger"] is None


def _met_vervanger(con, pid):
    lid = k(con, 2, 1)
    vid = register.verleen_tijdelijk_ontslag(con, lid["id"], "zwangerschap", "2026-09-01", "2026-09-02", 1,
                                             bevallingsdatum="2026-10-10")
    register.benoem_opvolger(con, vid, "2026-09-03", 1)
    toelaten(con, "2026-09-10")
    return lid, register.lopende_vervangingen(con, pid)[0]["t"]


def test_ontslag_tijdens_tijdelijk_ontslag_gaat_in_bij_herleving(raad):
    con, pid = raad
    lid, t = _met_vervanger(con, pid)
    assert register.ontslag_wacht_op_herleving(con, k(con, 2, 1), "ontslag") is not None
    assert register.ontslag_wacht_op_herleving(con, k(con, 2, 1), "overlijden") is None
    dag = register.plan_ontslag_bij_herleving(con, lid["id"], "ontslag", "2026-10-15", 1)
    assert dag == t["einddatum"]
    # tot de herleving: nog geen vacature, de vervanger blijft
    assert k(con, 2, 1)["status"] == "tijdelijk_ontslag" and k(con, 2, 7)["vervanger_van"] is not None
    assert not con.execute("SELECT 1 FROM vacature WHERE soort='vast' AND status='open'").fetchone()
    m = register.verwerk_einde_vervangingen(con, pid, dag)
    assert any("ontslag in" in x for x in m)
    assert k(con, 2, 1)["status"] == "vertrokken"
    assert k(con, 2, 7)["status"] == "vertrokken" and k(con, 2, 7)["vervanger_van"] is None
    v = con.execute("SELECT * FROM vacature WHERE soort='vast' AND status='open'").fetchone()
    assert v["datum"] == dag and v["kandidaat_id"] == lid["id"]
    # de oud-vervanger is de eerste die in aanmerking komt
    opv, _, _ = register.zoek_opvolger(con, v["id"])
    assert opv["positie"] == 7


def test_ontslag_tijdens_tijdelijk_ontslag_toch_direct(raad):
    con, pid = raad
    lid, t = _met_vervanger(con, pid)
    vid = register.registreer_vertrek(con, lid["id"], "ontslag", "2026-10-15", 1)
    v = con.execute("SELECT * FROM vacature WHERE id=?", (vid,)).fetchone()
    assert v["soort"] == "vast" and v["datum"] == "2026-10-15"
    # de tijdelijke vervanger komt in aanmerking voor de vaste plaats (W 2, eerste lid, onder e)
    opv, _, _ = register.zoek_opvolger(con, vid)
    assert opv["positie"] == 7
