"""Verklaring W 2: formulier maken, ondertekend uploaden, gevolgen voor de opvolging, intrekken en vernietigen."""
import io
import os
import sys

import pytest
from docx import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, register  # noqa: E402
from tests.test_kern import con, importeer, k  # noqa: E402,F401

PDF = b"%PDF-1.4\n% ondertekende verklaring\n"


@pytest.fixture
def raad(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    con.execute("UPDATE benoeming SET status='aangenomen'")
    for b in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, b[0], "toegelaten", "2026-03-26", 1)
    return con, pid


def eerste_niet_gekozen(con, lijst):
    return con.execute("SELECT k.* FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=? AND k.status='kandidaat' "
                       "AND k.gekozen=0 ORDER BY k.rang LIMIT 1", (lijst,)).fetchone()


def tekst_van(data):
    return "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)


def test_formulier_w2_met_en_zonder_plaats(raad):
    con, pid = raad
    kand = eerste_niet_gekozen(con, 1)
    did = brieven.maak_voor_kandidaat(con, kand["id"], "verklaring_w2", 1, pdf=False)
    d = con.execute("SELECT * FROM document WHERE id=?", (did,)).fetchone()
    assert d["kandidaat_id"] == kand["id"] and d["benoeming_id"] is None
    t = tekst_van(d["docx"])
    assert "de gemeenteraad van Juinen" in t and f"Voorletters: {kand['voorletters']}" in t
    assert "plaats van ......" in t and "{{" not in t and "-K" in d["bestandsnaam"]
    lid = k(con, 1, 1)
    vid = register.registreer_vertrek(con, lid["id"], "ontslag", "2026-06-01", 1)
    did = brieven.maak_voor_kandidaat(con, kand["id"], "verklaring_w2", 1, vacature_id=vid, pdf=False)
    t = tekst_van(con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()[0])
    naam = " ".join(x for x in (lid["voorletters"], lid["tussenvoegsel"], lid["achternaam"]) if x)
    assert f"plaats van {naam}" in t


def test_verklaring_alle_plaatsen_en_intrekken(raad):
    con, pid = raad
    kand = eerste_niet_gekozen(con, 1)
    lid = k(con, 1, 1)
    vid = register.registreer_vertrek(con, lid["id"], "ontslag", "2026-06-01", 1)
    assert register.zoek_opvolger(con, vid)[0]["id"] == kand["id"]
    with pytest.raises(register.RegisterFout):
        register.registreer_verklaring(con, kand["id"], "alle", None, "2026-05-01", "x.txt", b"tekst", 1)
    rid = register.registreer_verklaring(con, kand["id"], "alle", None, "2026-05-01", "w2.pdf", PDF, 1)
    assert con.execute("SELECT wil_niet FROM kandidaat WHERE id=?", (kand["id"],)).fetchone()[0] == 1
    opv, uit, _ = register.zoek_opvolger(con, vid)
    assert opv["id"] != kand["id"] and any(x[0]["id"] == kand["id"] and "verklaard" in x[1] for x in uit)
    # de vlag kan niet los worden uitgezet zolang de verklaring geldt
    with pytest.raises(register.RegisterFout):
        register.zet_vlag(con, kand["id"], "wil_niet", False, 1)
    register.trek_verklaring_in(con, rid, "2026-06-02", 1)
    assert con.execute("SELECT wil_niet FROM kandidaat WHERE id=?", (kand["id"],)).fetchone()[0] == 0
    assert register.zoek_opvolger(con, vid)[0]["id"] == kand["id"]
    with pytest.raises(register.RegisterFout):
        register.trek_verklaring_in(con, rid, "2026-06-03", 1)


def test_verklaring_voor_een_plaats(raad):
    con, pid = raad
    kand = eerste_niet_gekozen(con, 1)
    v1 = register.registreer_vertrek(con, k(con, 1, 1)["id"], "ontslag", "2026-06-01", 1)
    v2 = register.registreer_vertrek(con, k(con, 1, 2)["id"], "ontslag", "2026-06-01", 1)
    with pytest.raises(register.RegisterFout):
        register.registreer_verklaring(con, kand["id"], "plaats", None, "2026-06-02", "w2.pdf", PDF, 1)
    register.registreer_verklaring(con, kand["id"], "plaats", v1, "2026-06-02", "w2.pdf", PDF, 1)
    assert con.execute("SELECT wil_niet FROM kandidaat WHERE id=?", (kand["id"],)).fetchone()[0] == 0
    opv1, uit1, _ = register.zoek_opvolger(con, v1)
    assert opv1["id"] != kand["id"] and any("deze plaats" in r for _, r in uit1)
    assert register.zoek_opvolger(con, v2)[0]["id"] == kand["id"]


def test_vernietigen_neemt_verklaringen_mee(raad):
    con, pid = raad
    kand = eerste_niet_gekozen(con, 1)
    register.registreer_verklaring(con, kand["id"], "alle", None, "2026-05-01", "w2.pdf", PDF, 1)
    brieven.maak_voor_kandidaat(con, kand["id"], "verklaring_w2", 1, pdf=False)
    register.archiveer(con, pid, True, 1)
    verkiezing = con.execute("SELECT verkiezing_id FROM periode WHERE id=?", (pid,)).fetchone()[0]
    t = register.vernietig_periode(con, pid, verkiezing, 1)
    assert t["verklaring"] == 1
    assert con.execute("SELECT COUNT(*) FROM verklaring").fetchone()[0] == 0
