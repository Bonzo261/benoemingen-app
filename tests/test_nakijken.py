"""Vier ogen: documenten laten nakijken door een collega (niet verplicht)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import auth, db, meldingen, nakijken  # noqa: E402


@pytest.fixture
def con(tmp_path):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    nu = db.nu()
    for i, naam in enumerate(("anna", "bert", "cor", "dirk"), 1):
        c.execute("INSERT INTO gebruiker (id, gebruikersnaam, naam, wachtwoord, aangemaakt) VALUES (?,?,?,?,?)",
                  (i, naam, naam.title(), "x", nu))
    c.execute("INSERT INTO csb (id, naam, korte_naam, aangemaakt) VALUES (1,'CSB','CSB',?)", (nu,))
    c.execute("INSERT INTO csb (id, naam, korte_naam, aangemaakt) VALUES (2,'Ander','Ander',?)", (nu,))
    c.execute("INSERT INTO orgaan (id, csb_id, naam, soort, aangemaakt) VALUES (1,1,'de raad','GR',?)", (nu,))
    c.execute("INSERT INTO recht (gebruiker_id, csb_id, rol) VALUES (1,1,'medewerker'),(2,1,'lezer'),(4,2,'beheerder')")
    c.execute("INSERT INTO recht (gebruiker_id, orgaan_id, rol) VALUES (3,1,'medewerker')")
    c.execute("INSERT INTO periode (id, orgaan_id, verkiezing_id, verkiezing_naam, categorie, zetels, aangemaakt) "
              "VALUES (1,1,'GR2026_Juinen','Gemeenteraad Juinen 2026','GR',23,?)", (nu,))
    for i in (1, 2):
        c.execute("INSERT INTO document (id, periode_id, sjabloon, titel, bestandsnaam, docx, door, op) VALUES (?,?,?,?,?,?,?,?)",
                  (i, 1, "x", f"Brief {i}", f"brief{i}", b"PK", 1, nu))
    return c


def g(con, i):
    return con.execute("SELECT * FROM gebruiker WHERE id=?", (i,)).fetchone()


def test_collegas_alleen_met_toegang(con):
    assert [c["id"] for c in nakijken.collega_s(con, 1, 1)] == [2, 3]


def test_voorleggen_en_akkoord(con):
    assert nakijken.vraag(con, [1, 2], 1, 2, "graag even kijken") == 2
    assert nakijken.standen(con, [1, 2]) == {1: "open", 2: "open"}
    assert [c["document_id"] for c in nakijken.voor_mij(con, g(con, 2))] == [1, 2]
    assert nakijken.voor_mij(con, g(con, 3)) == []          # niet aan hem gevraagd
    nakijken.beoordeel(con, 1, g(con, 2), True)
    assert nakijken.laatste(con, 1)["status"] == "akkoord"
    assert nakijken.laatste(con, 1)["beoordelaar"] == "Bert"


def test_eigen_document_niet_goedkeuren(con):
    nakijken.vraag(con, [1], 3, None)     # Cor legt het voor aan iedereen; Anna maakte het
    with pytest.raises(nakijken.NakijkFout):
        nakijken.beoordeel(con, 1, g(con, 1), True)       # maker
    with pytest.raises(nakijken.NakijkFout):
        nakijken.beoordeel(con, 1, g(con, 3), True)       # vrager
    with pytest.raises(nakijken.NakijkFout):
        nakijken.beoordeel(con, 1, g(con, 4), True)       # geen toegang
    nakijken.beoordeel(con, 1, g(con, 2), False, "Adres klopt niet")
    assert nakijken.laatste(con, 1)["status"] == "opmerking"


def test_opmerking_vereist_tekst(con):
    nakijken.vraag(con, [1], 1, 2)
    with pytest.raises(nakijken.NakijkFout):
        nakijken.beoordeel(con, 1, g(con, 2), False, "  ")


def test_collega_zonder_toegang_of_zelf(con):
    with pytest.raises(nakijken.NakijkFout):
        nakijken.vraag(con, [1], 1, 4)
    with pytest.raises(nakijken.NakijkFout):
        nakijken.vraag(con, [1], 1, 1)


def test_opnieuw_voorleggen_trekt_oude_in(con):
    nakijken.vraag(con, [1], 1, 2)
    nakijken.vraag(con, [1], 1, 3)
    h = nakijken.geschiedenis(con, 1)
    assert [c["status"] for c in h] == ["open", "ingetrokken"]
    assert nakijken.voor_mij(con, g(con, 2)) == []
    nakijken.trek_in(con, 1, 1)
    assert nakijken.laatste(con, 1)["status"] == "ingetrokken"


def test_meldingen(con):
    nakijken.vraag(con, [1], 1, 2)
    m = meldingen.meldingen(con, g(con, 2), auth.zichtbare_organen(con, g(con, 2)))
    assert any(x["niveau"] == "nakijken" and x["link"] == "/document/1" for x in m)
    nakijken.beoordeel(con, 1, g(con, 2), False, "Datum fout")
    m = meldingen.meldingen(con, g(con, 1), auth.zichtbare_organen(con, g(con, 1)))
    assert any(x["niveau"] == "nakijken" and "opmerking van Bert" in x["tekst"] for x in m)


def test_document_weg_dan_verzoek_weg(con):
    nakijken.vraag(con, [1], 1, 2)
    con.execute("DELETE FROM document WHERE id=1")
    assert con.execute("SELECT COUNT(*) FROM document_controle").fetchone()[0] == 0
