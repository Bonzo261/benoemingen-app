"""Raadslid wordt wethouder: vacature, opnieuw in aanmerking bij een volgende plaats, waarschuwing en kennisgeving."""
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
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    con.execute("UPDATE benoeming SET status='aangenomen'")
    for b in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, b[0], "toegelaten", "2026-03-26", 1)
    return con, pid


def tekst_van(data):
    return "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)


def vul_plaats(con, vid, datum):
    bid = register.benoem_opvolger(con, vid, datum, 1)
    register.registreer_besluit_benoemde(con, bid, "aangenomen", datum, 1)
    register.registreer_besluit_benoemde(con, bid, "toegelaten", datum, 1)
    return bid


def test_wethouder_wordt_opnieuw_benoemd(raad):
    con, pid = raad
    weth = k(con, 1, 1)
    vid = register.registreer_vertrek(con, weth["id"], "wethouder", "2026-04-15", 1, "brief voorzitter raad")
    weth = con.execute("SELECT * FROM kandidaat WHERE id=?", (weth["id"],)).fetchone()
    # blijft lid tot de toelating van de opvolger (art. 13 lid 2 onder b Gemeentewet, X 6 Kieswet)
    assert weth["status"] == "lid" and weth["lid_tot_opvolger"] == vid and register.onverenigbaar(weth) == "wethouder"
    assert "wethouder" in register.REDENEN_VACATURE[con.execute("SELECT reden FROM vacature WHERE id=?", (vid,)).fetchone()[0]]
    # zolang de eigen plaats open is, blijft de wethouder buiten beschouwing (W 2 onder g)
    opv, uit, _ = register.zoek_opvolger(con, vid)
    assert opv["id"] != weth["id"]
    bid0 = register.benoem_opvolger(con, vid, "2026-04-16", 1)
    register.registreer_besluit_benoemde(con, bid0, "aangenomen", "2026-04-18", 1)
    assert con.execute("SELECT status FROM kandidaat WHERE id=?", (weth["id"],)).fetchone()[0] == "lid"
    register.registreer_besluit_benoemde(con, bid0, "toegelaten", "2026-04-20", 1)
    weth = con.execute("SELECT * FROM kandidaat WHERE id=?", (weth["id"],)).fetchone()
    assert weth["status"] == "vertrokken" and weth["lid_tot_opvolger"] is None

    # een ander lid van dezelfde lijst vertrekt: de wethouder komt weer als eerste in aanmerking
    ander = con.execute("SELECT * FROM kandidaat WHERE lijst_id=? AND status='lid' AND id<>? ORDER BY rang LIMIT 1",
                        (weth["lijst_id"], weth["id"])).fetchone()
    vid2 = register.registreer_vertrek(con, ander["id"], "ontslag", "2026-09-01", 1)
    opv, _, _ = register.zoek_opvolger(con, vid2)
    assert opv["id"] == weth["id"]
    melding = register.onverenigbaar_melding(opv)
    assert "geen reden om de kandidaat over te slaan" in melding and "artikel 43" in melding

    bid = register.benoem_opvolger(con, vid2, "2026-09-03", 1)
    did = brieven.maak(con, bid, "kennisgeving_benoemde", 1)
    t = tekst_van(con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()[0])
    assert "bent u wethouder" in t and "gemeenteraad van Juinen" in t and "{{" not in t
    did = brieven.maak(con, bid, "kennisgeving_orgaan", 1)
    t = tekst_van(con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()[0])
    assert "is de benoemde wethouder" in t

    # na toelating is de functie weg
    register.registreer_besluit_benoemde(con, bid, "aangenomen", "2026-09-05", 1)
    register.registreer_besluit_benoemde(con, bid, "toegelaten", "2026-09-10", 1)
    weth = con.execute("SELECT * FROM kandidaat WHERE id=?", (weth["id"],)).fetchone()
    assert weth["status"] == "lid" and register.onverenigbaar(weth) == ""


def test_zonder_functie_geen_alinea_en_handmatig_zetten(raad):
    con, pid = raad
    lid = k(con, 1, 1)
    vid = register.registreer_vertrek(con, lid["id"], "ontslag", "2026-06-01", 1)
    opv, _, _ = register.zoek_opvolger(con, vid)
    assert register.onverenigbaar_melding(opv) == ""
    bid = register.benoem_opvolger(con, vid, "2026-06-02", 1)
    t = tekst_van(con.execute("SELECT docx FROM document WHERE id=?",
                              (brieven.maak(con, bid, "kennisgeving_benoemde", 1),)).fetchone()[0])
    assert "onverenigbaar" not in t

    with pytest.raises(register.RegisterFout):
        register.zet_onverenigbaar(con, opv["id"], "anders", "", 1)
    with pytest.raises(register.RegisterFout):
        register.zet_onverenigbaar(con, opv["id"], "astronaut", "", 1)
    register.zet_onverenigbaar(con, opv["id"], "anders", "lid van de deelraad", 1)
    assert register.onverenigbaar(con.execute("SELECT * FROM kandidaat WHERE id=?", (opv["id"],)).fetchone()) == "lid van de deelraad"
    register.zet_onverenigbaar(con, opv["id"], "", "", 1)
    assert register.onverenigbaar(con.execute("SELECT * FROM kandidaat WHERE id=?", (opv["id"],)).fetchone()) == ""


def test_uitslag_wethouder_mag_tijdelijk_combineren(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    b = con.execute("SELECT * FROM benoeming LIMIT 1").fetchone()
    register.zet_onverenigbaar(con, b["kandidaat_id"], "wethouder", "", 1)
    kand = con.execute("SELECT * FROM kandidaat WHERE id=?", (b["kandidaat_id"],)).fetchone()
    assert "onder a" in register.onverenigbaar_melding(kand, uitslag=True)
    t = tekst_van(con.execute("SELECT docx FROM document WHERE id=?",
                              (brieven.maak(con, b["id"], "kennisgeving_benoemde", 1),)).fetchone()[0])
    assert "tot de wethouders aftreden" in t


def test_wethouder_blijft_lid_ook_als_opvolger_niet_aanneemt(raad):
    con, pid = raad
    weth = k(con, 1, 1)
    vid = register.registreer_vertrek(con, weth["id"], "wethouder", "2026-04-15", 1)
    bid = register.benoem_opvolger(con, vid, "2026-04-16", 1)
    register.registreer_besluit_benoemde(con, bid, "niet_aangenomen", "2026-04-18", 1)
    vid2 = con.execute("SELECT id FROM vacature WHERE benoeming_id=?", (bid,)).fetchone()[0]
    assert con.execute("SELECT status FROM kandidaat WHERE id=?", (weth["id"],)).fetchone()[0] == "lid"
    with pytest.raises(register.RegisterFout):
        register.registreer_vertrek(con, weth["id"], "wethouder", "2026-04-19", 1)
    vul_plaats(con, vid2, "2026-04-25")
    assert con.execute("SELECT status FROM kandidaat WHERE id=?", (weth["id"],)).fetchone()[0] == "vertrokken"


def test_wethouder_overlijdt_voor_toelating_opvolger_geen_tweede_vacature(raad):
    con, pid = raad
    weth = k(con, 1, 1)
    register.registreer_vertrek(con, weth["id"], "wethouder", "2026-04-15", 1)
    n = con.execute("SELECT COUNT(*) FROM vacature").fetchone()[0]
    assert register.registreer_vertrek(con, weth["id"], "overlijden", "2026-04-17", 1) is None
    assert con.execute("SELECT COUNT(*) FROM vacature").fetchone()[0] == n
    assert con.execute("SELECT status FROM kandidaat WHERE id=?", (weth["id"],)).fetchone()[0] == "vertrokken"


def test_tijdlijn_wethouder_blijft_tot_toelating_opvolger(raad):
    from app import overzicht
    con, pid = raad
    weth = k(con, 1, 1)
    vid = register.registreer_vertrek(con, weth["id"], "wethouder", "2026-04-15", 1)

    def zetel():
        return next(z for z in overzicht.tijdlijnen(con, pid)
                    if any("wethouder" in g["tekst"] for g in z["gebeurtenissen"]))
    assert zetel()["nu"]["id"] == weth["id"]
    bid = vul_plaats(con, vid, "2026-04-20")
    opv = con.execute("SELECT kandidaat_id FROM benoeming WHERE id=?", (bid,)).fetchone()[0]
    assert zetel()["nu"]["id"] == opv
