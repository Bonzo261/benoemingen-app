"""Lijstuitputting (W 4) en loting (W 5)."""
import io
import os
import sys

import pytest
from docx import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, register  # noqa: E402
from tests.test_kern import con, importeer  # noqa: E402,F401


def kleine_raad(con, stemmen, zetels_per_lijst, totaal_zetels=15):  # noqa: F811
    """Juinen omgebouwd tot een raad met minder dan 19 zetels. Iedereen die een zetel heeft, is lid."""
    pid, _ = importeer(con)
    con.execute("UPDATE periode SET zetels=? WHERE id=?", (totaal_zetels, pid))
    for nr, (st, z) in enumerate(zip(stemmen, zetels_per_lijst), start=1):
        con.execute("UPDATE lijst SET stemmen=?, zetels=? WHERE periode_id=? AND nr=?", (st, z, pid, nr))
        lid = con.execute("SELECT id FROM lijst WHERE periode_id=? AND nr=?", (pid, nr)).fetchone()[0]
        for i, k in enumerate(con.execute("SELECT id FROM kandidaat WHERE lijst_id=? ORDER BY rang", (lid,)).fetchall()):
            con.execute("UPDATE kandidaat SET status=?, gekozen=? WHERE id=?",
                        ("lid" if i < z else "kandidaat", 1 if i < z else 0, k[0]))
    return pid


def lijst(con, pid, nr):
    return con.execute("SELECT * FROM lijst WHERE periode_id=? AND nr=?", (pid, nr)).fetchone()


def vertrek_laatste_lid(con, pid, nr, datum="2026-06-01"):
    k = con.execute("SELECT * FROM kandidaat WHERE lijst_id=? AND status='lid' ORDER BY rang DESC LIMIT 1",
                    (lijst(con, pid, nr)["id"],)).fetchone()
    return register.registreer_vertrek(con, k["id"], "ontslag", datum, 1)


def maak_lijst_leeg(con, pid, nr):
    """Wie op de lijst nog geen lid is, verklaart niet in aanmerking te willen komen."""
    con.execute("UPDATE kandidaat SET wil_niet=1 WHERE lijst_id=? AND status IN ('kandidaat', 'vertrokken')", (lijst(con, pid, nr)["id"],))


def test_overschot_daarna_gemiddelde(con):  # noqa: F811
    # kiesdeler 1200; restzetels op overschot voor lijst 2, 1 en 3; lijst 4 en 5 alleen een volle zetel
    pid = kleine_raad(con, [6900, 4700, 3300, 1600, 1500], [6, 4, 3, 1, 1])
    maak_lijst_leeg(con, pid, 5)
    vid = vertrek_laatste_lid(con, pid, 5)
    a = register.lijstuitputting(con, vid)
    assert a["methode"] == "w4_lid1" and a["stap"] == "overschot" and a["winnaar"]["lijst"]["nr"] == 4
    bid = register.benoem_opvolger(con, vid, "2026-06-05", 1)
    b = con.execute("SELECT k.lijst_id FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id WHERE b.id=?", (bid,)).fetchone()
    assert b[0] == lijst(con, pid, 4)["id"]
    ov = con.execute("SELECT * FROM zetel_overgang WHERE vacature_id=?", (vid,)).fetchone()
    assert ov["stap"] == "overschot" and ov["naar_lijst_id"] == lijst(con, pid, 4)["id"]
    # besluit noemt de lijstuitputting
    ctx = brieven.context(con, bid)
    assert "lijstuitputting" in ctx["lijstuitputting_zin"] and ctx["artikel_opvolging"] == "de artikelen W 1 en W 4"
    assert ctx["vertrokken_lijst_nr"] == 5 and ctx["lijst_nr"] == 4
    # tweede keer: lijst 4 heeft nu een restzetel op overschot gehad, dus grootste gemiddelden (lijst 1: 6900/7).
    # Het vertrokken lid van lijst 5 zou weer in aanmerking komen (W 2 onder g); hier wil het niet.
    maak_lijst_leeg(con, pid, 5)
    maak_lijst_leeg(con, pid, 3)
    vid2 = vertrek_laatste_lid(con, pid, 3)
    a = register.lijstuitputting(con, vid2)
    assert a["stap"] == "gemiddelde" and a["winnaar"]["lijst"]["nr"] == 1
    r4 = next(r for r in a["rijen"] if r["lijst"]["nr"] == 4)
    assert r4["zetels_nu"] == 2 and r4["rest_overschot"]


def test_loting_bij_gelijke_overschotten(con):  # noqa: F811
    # kiesdeler 1200; lijst 3, 4 en 5 hebben elk 400 over; lijst 5 kreeg de restzetel (eerder door loting)
    pid = kleine_raad(con, [6000, 4800, 2800, 1600, 2800], [5, 4, 2, 1, 3])
    maak_lijst_leeg(con, pid, 5)
    vid = vertrek_laatste_lid(con, pid, 5)
    a = register.lijstuitputting(con, vid)
    assert a["winnaar"] is None and {r["lijst"]["nr"] for r in a["gelijk"]} == {3, 4}
    with pytest.raises(register.RegisterFout, match="loting"):
        register.benoem_opvolger(con, vid, "2026-06-05", 1)
    with pytest.raises(register.RegisterFout):
        register.leg_loting_vast(con, vid, lijst(con, pid, 1)["id"], "2026-06-04", "10:00", "", "", 1)
    register.leg_loting_vast(con, vid, lijst(con, pid, 3)["id"], "2026-06-04", "10:00", "J. Voorzitter", "", 1)
    did = brieven.maak_voor_vacature(con, vid, "pv_loting_w5", 1, pdf=False)
    t = "\n".join(p.text for p in Document(io.BytesIO(con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()[0])).paragraphs)
    assert "lijst 3 (Burgerbelang) en lijst 4 (Samen Sterk)" in t and "om 10.00 uur" in t and "{{" not in t
    bid = register.benoem_opvolger(con, vid, "2026-06-05", 1)
    k = con.execute("SELECT k.lijst_id FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id WHERE b.id=?", (bid,)).fetchone()
    assert k[0] == lijst(con, pid, 3)["id"]
    assert "na loting" in brieven.context(con, bid)["lijstuitputting_zin"]


def test_negentien_of_meer_zetels_geen_opvolger(con):  # noqa: F811
    pid, _ = importeer(con)  # 23 zetels
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    con.execute("UPDATE benoeming SET status='aangenomen'")
    for b in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, b[0], "toegelaten", "2026-03-26", 1)
    maak_lijst_leeg(con, pid, 5)
    vid = vertrek_laatste_lid(con, pid, 5)
    a = register.lijstuitputting(con, vid)
    assert a["methode"] == "w4_lid2"
    with pytest.raises(register.RegisterFout, match="W 4, tweede lid"):
        register.benoem_opvolger(con, vid, "2026-06-05", 1)
    register.geen_opvolger(con, vid, "2026-06-05", 1)
    assert con.execute("SELECT status FROM vacature WHERE id=?", (vid,)).fetchone()[0] == "geen_opvolger"
    did = brieven.maak_voor_vacature(con, vid, "besluit_w4", 1, pdf=False)
    t = "\n".join(p.text for p in Document(io.BytesIO(con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()[0])).paragraphs)
    assert "telt 23 leden" in t and "geen opvolger kan worden benoemd" in t and "{{" not in t


def test_alle_lijsten_leeg_en_handmatige_keuze(con):  # noqa: F811
    pid = kleine_raad(con, [6900, 4700, 3300, 1600, 1500], [6, 4, 3, 1, 1])
    for nr in (2, 3, 4, 5):
        maak_lijst_leeg(con, pid, nr)
    maak_lijst_leeg(con, pid, 1)
    vid = vertrek_laatste_lid(con, pid, 5)
    assert register.lijstuitputting(con, vid)["methode"] == "w4_lid2"
    # handmatige keuze met afwijking vraagt een toelichting
    con.execute("UPDATE kandidaat SET wil_niet=0 WHERE lijst_id IN (SELECT id FROM lijst WHERE periode_id=? AND nr IN (2, 4))", (pid,))
    a = register.lijstuitputting(con, vid)
    assert a["winnaar"]["lijst"]["nr"] == 4
    with pytest.raises(register.RegisterFout, match="toelichting"):
        register.benoem_opvolger(con, vid, "2026-06-05", 1, lijst(con, pid, 2)["id"])
    register.benoem_opvolger(con, vid, "2026-06-05", 1, lijst(con, pid, 2)["id"], "absolute meerderheid (P 9)")
    assert con.execute("SELECT stap, toelichting FROM zetel_overgang WHERE vacature_id=?", (vid,)).fetchone()[1] == "absolute meerderheid (P 9)"
