"""Algemeen bestuur van een waterschap: fictieve set testdata/ab2027.zip (waterschap Lage Venen, 22 gekozen zetels)."""
import os
import re
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, db, opmaak, register  # noqa: E402

ZIP = os.path.join(os.path.dirname(__file__), "..", "testdata", "ab2027.zip")


@pytest.fixture
def con(tmp_path):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    c.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('a','A','x',1,'')")
    c.execute("INSERT INTO csb (naam, korte_naam, voorzitter, adres, plaats, aangemaakt) VALUES "
              "('Centraal stembureau Lage Venen','CSB','P. Voorzitter','Postbus 1\n1234 AA Venhuizen','Venhuizen','')")
    c.execute("INSERT INTO orgaan (csb_id, naam, soort, adres, aangemaakt) VALUES (1,"
              "'het algemeen bestuur van het waterschap Lage Venen','AB','Postbus 3\n1234 AB Venhuizen','')")
    return c


def importeer(con):
    z = zipfile.ZipFile(ZIP)
    inv, m, g = register.lees_bestanden([(n, z.read(n)) for n in z.namelist()])
    assert not [x for x in register.controleer_invoer(inv) if x[0] == "fout"]
    return register.importeer(con, 1, inv, g, 1)


def gekozen(con, nr):
    return [r["positie"] for r in con.execute(
        "SELECT k.positie FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=? AND k.gekozen=1 ORDER BY k.rang", (nr,))]


def test_inlezen_ab(con):
    pid, m = importeer(con)
    assert not [x for x in m if x[0] in ("fout", "let_op")], m
    assert con.execute("SELECT categorie FROM periode WHERE id=?", (pid,)).fetchone()[0] == "AB"
    assert [r[0] for r in con.execute("SELECT zetels FROM lijst ORDER BY nr")] == [7, 6, 5, 3, 1]
    assert gekozen(con, 2) == [1, 7, 2, 3, 4, 5]          # nummer 7 met voorkeurstemmen
    assert register.controleer_opgeslagen_520(con, pid) == []


def test_ab_teksten(con):
    pid, _ = importeer(con)
    ids = register.benoem_na_uitslag(con, pid, "2027-03-25", 1)
    con.execute("UPDATE kandidaat SET onverenigbaar='ambtenaar' WHERE id=(SELECT kandidaat_id FROM benoeming WHERE id=?)",
                (ids[0],))
    c = brieven.context(con, ids[0])
    assert "waterschapsblad" in c["bekendmaking"]
    assert "artikel 31, tweede lid, van de Waterschapswet" in c["onverenigbaar_zin"]
    assert "waterschap" in c["onverenigbare_functie"]
    for code, sj in opmaak.STANDAARD.items():
        tekst = re.sub(r"<[^>]+>", " ", opmaak.naar_html(sj["tekst"], c))
        for woord in ("gemeenteblad", "Gemeentewet", "raadslid", "wethouder", "de raad "):
            assert woord not in tekst, (code, woord)
    k = con.execute("SELECT * FROM kandidaat WHERE id=(SELECT kandidaat_id FROM benoeming WHERE id=?)", (ids[0],)).fetchone()
    # bij AB geen tijdelijke combinatie na de verkiezing: de gewone waarschuwing
    assert "Waterschapswet" in register.onverenigbaar_melding(k, True, "AB")
    # een lid van het dagelijks bestuur blijft lid: geen reden 'bestuurder'
    assert register.orgaanwet("AB")["bestuurder"] is None


def test_vacature_ab(con):
    """Een opengevallen plaats gaat naar de volgende op de lijst (W 1), net als bij de gemeenteraad."""
    pid, _ = importeer(con)
    for bid in register.benoem_na_uitslag(con, pid, "2027-03-25", 1):
        register.registreer_besluit_benoemde(con, bid, "aangenomen", "2027-03-26", 1)
        register.registreer_besluit_benoemde(con, bid, "toegelaten", "2027-03-27", 1)
    k = con.execute("SELECT k.id FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=1 AND k.positie=1").fetchone()
    vid = register.registreer_vertrek(con, k["id"], "ontslag", "2027-06-01", 1)
    opv, _, _ = register.zoek_opvolger(con, vid)
    assert opv["positie"] == 8


def test_110a_noemt_meer_zetels_dan_de_520(con):
    """AB2023 Rijn en IJssel: de 110a noemt 30 leden (ook geborgde zetels), de 520 verdeelt er 26. De app meldt het en past
    niets zelf aan (de EML's zijn officieel); het CSB kan het aantal te verdelen zetels daarna aanpassen."""
    z = zipfile.ZipFile(ZIP)
    fs = [(n, z.read(n).replace(b"<kr:NumberOfSeats>22<", b"<kr:NumberOfSeats>25<")) for n in z.namelist()]
    inv, m, g = register.lees_bestanden(fs)
    pid, mm = register.importeer(con, 1, inv, g, 1)
    assert any("Samen 22 zetels toegewezen; de 110a noemt 25" in x[1] for x in mm)
    assert con.execute("SELECT zetels FROM periode WHERE id=?", (pid,)).fetchone()[0] == 25
    with pytest.raises(register.RegisterFout):
        register.pas_zetels_aan(con, pid, 22, "", 1)
    register.pas_zetels_aan(con, pid, 22, "110a telt geborgde zetels mee", 1)
    assert con.execute("SELECT zetels FROM periode WHERE id=?", (pid,)).fetchone()[0] == 22
    assert gekozen(con, 2) == [1, 7, 2, 3, 4, 5]
    assert con.execute("SELECT COUNT(*) FROM logboek WHERE actie='aantal te verdelen zetels aangepast'").fetchone()[0] == 1
