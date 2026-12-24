"""Tweede Kamer: 150 zetels, 20 kieskringen, stellen en lijstengroepen (fictieve set testdata/tk2027.zip)."""
import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, db, register  # noqa: E402

ZIP = os.path.join(os.path.dirname(__file__), "..", "testdata", "tk2027.zip")
ALLE = ",".join(str(i) for i in range(1, 21))


@pytest.fixture
def con(tmp_path):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    c.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('a','A','x',1,'')")
    c.execute("INSERT INTO csb (naam, korte_naam, voorzitter, adres, plaats, aangemaakt) VALUES "
              "('Kiesraad als centraal stembureau','Kiesraad','P. Voorzitter','Postbus 1\n2500 AA Den Haag','Den Haag','')")
    c.execute("INSERT INTO orgaan (csb_id, naam, soort, adres, aangemaakt) VALUES (1,'de Tweede Kamer der Staten-Generaal','TK',"
              "'Postbus 2\n2500 AB Den Haag','')")
    return c


def importeer(con):
    z = zipfile.ZipFile(ZIP)
    inv, m, g = register.lees_bestanden([(n, z.read(n)) for n in z.namelist()])
    assert not [x for x in register.controleer_invoer(inv) if x[0] == "fout"]
    return register.importeer(con, 1, inv, g, 1)


def lijst(con, nr, kks):
    return con.execute("SELECT * FROM lijst WHERE nr=? AND kieskringen=?", (nr, kks)).fetchone()


def kand(con, nr, kks, pos):
    return con.execute("SELECT k.* FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=? AND l.kieskringen=? AND "
                       "k.positie=?", (nr, kks, pos)).fetchone()


def gekozen(con, nr, kks):
    return [r["positie"] for r in con.execute(
        "SELECT k.positie FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=? AND l.kieskringen=? AND k.gekozen=1 "
        "ORDER BY k.rang", (nr, kks))]


def test_inlezen_tk(con):
    pid, m = importeer(con)
    assert not [x for x in m if x[0] in ("fout", "let_op")], m
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    assert p["categorie"] == "TK"
    assert con.execute("SELECT SUM(zetels) FROM lijst WHERE periode_id=?", (pid,)).fetchone()[0] == 150
    assert lijst(con, 1, ALLE)["zetels"] == 67 and lijst(con, 1, ALLE)["groep"] == 0
    # lijstengroep Nieuwe Koers: A (1-10) 21, B (11-19) 19, C (20, eilanden) 0
    b = ",".join(str(i) for i in range(11, 20))
    assert (lijst(con, 2, "1,2,3,4,5,6,7,8,9,10")["zetels"], lijst(con, 2, b)["zetels"], lijst(con, 2, "20")["zetels"]) == (21, 19, 0)
    assert gekozen(con, 2, b)[0] == 12                    # voorkeurstemmen
    # de eerste drie staan op alle lijsten en tellen op A (P 18); op B schuift nummer 4 door
    assert gekozen(con, 2, b)[1] == 4
    assert gekozen(con, 4, "2") == [5, 2]                 # Lokale Stem: voorkeur in kieskring 2
    assert register.controleer_opgeslagen_520(con, pid) == []


def test_minister_geeft_vacature(con):
    pid, _ = importeer(con)
    for bid in register.benoem_na_uitslag(con, pid, "2027-11-02", 1):
        register.registreer_besluit_benoemde(con, bid, "aangenomen", "2027-11-03", 1)
        register.registreer_besluit_benoemde(con, bid, "toegelaten", "2027-11-04", 1)
    f1 = kand(con, 1, ALLE, 1)
    vid = register.registreer_vertrek(con, f1["id"], "minister", "2028-01-10", 1)
    v = con.execute("SELECT * FROM vacature WHERE id=?", (vid,)).fetchone()
    assert "minister of staatssecretaris" in register.REDENEN_VACATURE[v["reden"]]
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (f1["id"],)).fetchone()
    assert k["onverenigbaar"] == "minister"
    opv, _, _ = register.zoek_opvolger(con, vid)
    assert opv["positie"] == 68
    bid = register.benoem_opvolger(con, vid, "2028-01-11", 1)
    c = brieven.context(con, bid)
    assert "de Staatscourant" in c["bekendmaking"]
    # een minister die weer kandidaat is: de melding noemt de Grondwet, niet de Gemeentewet
    tekst = register.onverenigbaar_melding(k, False, "TK")
    assert "artikel 57, tweede lid, Grondwet" in tekst and "Gemeentewet" not in tekst
    assert "57, derde lid" in register.onverenigbaar_melding(k, True, "TK")


def test_brieven_zonder_gemeentetaal(con):
    """De standaardteksten bij een TK-benoeming noemen geen gemeente, raad of gemeenteblad."""
    import re
    from app import opmaak
    pid, _ = importeer(con)
    ids = register.benoem_na_uitslag(con, pid, "2027-11-02", 1)
    con.execute("UPDATE kandidaat SET onverenigbaar='minister' WHERE id=(SELECT kandidaat_id FROM benoeming WHERE id=?)",
                (ids[0],))
    c = brieven.context(con, ids[0])
    for code, sj in opmaak.STANDAARD.items():
        if sj.get("ontvanger") == "geen" and code.startswith("besluit_w"):
            continue
        tekst = re.sub(r"<[^>]+>", " ", opmaak.naar_html(sj["tekst"], c))
        for woord in ("gemeenteblad", "Gemeentewet", "de raad ", "raadslid", "wethouder"):
            assert woord not in tekst, (code, woord)
