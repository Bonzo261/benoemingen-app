"""Europees Parlement, Eerste Kamer en kiescollege: fictieve sets testdata/ep2029.zip, ek2027.zip en kc2027.zip,
en de 110a en 230c die e-KS voor de Eerste Kamer maakt (EK2027, RegionCategory PROVINCIE)."""
import os
import re
import sys
import zipfile
from fractions import Fraction

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, db, eml, opmaak, register  # noqa: E402
from app.rangschikking import boven, rangschik, standaard_drempelpercentage  # noqa: E402

TD = os.path.join(os.path.dirname(__file__), "..", "testdata")
ORGAAN = {"EP": "het Europees Parlement", "EK": "de Eerste Kamer der Staten-Generaal",
          "KC": "het kiescollege niet-ingezetenen", "ER": "de eilandsraad van het openbaar lichaam Bonaire"}


def maak_con(tmp_path, soort):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    c.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('a','A','x',1,'')")
    c.execute("INSERT INTO csb (naam, korte_naam, voorzitter, adres, plaats, aangemaakt) VALUES "
              "('Centraal stembureau','CSB','P. Voorzitter','Postbus 1\n2500 AA Den Haag','Den Haag','')")
    c.execute("INSERT INTO orgaan (csb_id, naam, soort, adres, aangemaakt) VALUES (1,?,?,'Postbus 3\n2500 AB Den Haag','')",
              (ORGAAN[soort], soort))
    return c


STEMWAARDEN_2023 = {"1": 139, "2": 153, "3": 117, "4": 252, "5": 109, "6": 388, "7": 283, "8": 537, "9": 692, "10": 100,
                    "11": 478, "12": 240, "13": 27, "14": 7, "15": 4, "16": 20}


def importeer(con, naam, stemwaarden=None):
    z = zipfile.ZipFile(os.path.join(TD, naam))
    inv, m, g = register.lees_bestanden([(n, z.read(n)) for n in z.namelist()])
    fouten = [x for x in register.controleer_invoer(inv) if x[0] == "fout"]
    assert not fouten, fouten
    return register.importeer(con, 1, inv, g, 1, stemwaarden=stemwaarden)


def gekozen(con, nr):
    return [r["positie"] for r in con.execute(
        "SELECT k.positie FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=? AND k.gekozen=1 ORDER BY k.rang", (nr,))]


def test_drempels():
    assert standaard_drempelpercentage("EP", 31) == 10
    assert standaard_drempelpercentage("EK", 75) == 100
    assert standaard_drempelpercentage("KC", 25) == 25 and standaard_drempelpercentage("KC", 9) == 50
    # P 15: groter dan; U 15: groter dan of gelijk aan de kiesdeler
    assert not boven(100, Fraction(100)) and boven(100, Fraction(100), of_gelijk=True)
    assert rangschik([1, 2, 3], {1: 50, 2: 10, 3: 100}, Fraction(100))[0] == [1, 2, 3]
    assert rangschik([1, 2, 3], {1: 50, 2: 10, 3: 100}, Fraction(100), of_gelijk=True)[0] == [3, 1, 2]


def test_ep(tmp_path):
    con = maak_con(tmp_path, "EP")
    pid, m = importeer(con, "ep2029.zip")
    assert not [x for x in m if x[0] in ("fout", "let_op")], m
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    assert (p["categorie"], p["zetels"], p["drempel_pct"]) == ("EP", 31, 10)
    assert [r[0] for r in con.execute("SELECT zetels FROM lijst ORDER BY nr")] == [10, 8, 6, 5, 2]
    # met 10% van de kiesdeler (19.484 stemmen) staan veel kandidaten boven de drempel: volgorde op stemmen
    assert gekozen(con, 2) == [1, 2, 3, 4, 5, 7, 6, 9]
    assert register.controleer_opgeslagen_520(con, pid) == []
    ids = register.benoem_na_uitslag(con, pid, "2029-06-14", 1)
    con.execute("UPDATE kandidaat SET onverenigbaar='minister' WHERE id=(SELECT kandidaat_id FROM benoeming WHERE id=?)",
                (ids[0],))
    c = brieven.context(con, ids[0])
    assert "Staatscourant" in c["bekendmaking"]
    assert "Wet incompatibiliteiten Staten-Generaal en Europees Parlement" in c["onverenigbaar_zin"]
    assert "None" not in c["onverenigbaar_zin"]
    k = con.execute("SELECT * FROM kandidaat WHERE id=(SELECT kandidaat_id FROM benoeming WHERE id=?)", (ids[0],)).fetchone()
    assert "None" not in register.onverenigbaar_melding(k, True, "EP")


def test_kc(tmp_path):
    con = maak_con(tmp_path, "KC")
    pid, m = importeer(con, "kc2027.zip")
    assert not [x for x in m if x[0] in ("fout", "let_op")], m
    assert gekozen(con, 3) == [1, 2, 3, 6, 5]   # nummer 6 met voorkeurstemmen (672 > 599)
    assert register.controleer_opgeslagen_520(con, pid) == []
    register.benoem_na_uitslag(con, pid, "2027-03-23", 1)
    con.execute("UPDATE benoeming SET status='toegelaten'")
    con.execute("UPDATE kandidaat SET status='lid' WHERE gekozen=1")
    kid = con.execute("SELECT id FROM kandidaat WHERE gekozen=1 LIMIT 1").fetchone()[0]
    with pytest.raises(register.RegisterFout, match="kiescollege"):
        register.verleen_tijdelijk_ontslag(con, kid, "ziekte", "2027-05-01", "2027-05-02", 1)
    c = brieven.context(con, con.execute("SELECT id FROM benoeming LIMIT 1").fetchone()[0])
    for code, sj in opmaak.STANDAARD.items():
        tekst = re.sub(r"<[^>]+>", " ", opmaak.naar_html(sj["tekst"], c))
        for woord in ("gemeenteblad", "Gemeentewet", "raadslid", "wethouder"):
            assert woord not in tekst, (code, woord)


def test_ek(tmp_path):
    con = maak_con(tmp_path, "EK")
    with pytest.raises(register.RegisterFout, match="stemwaarde"):
        importeer(con, "ek2027.zip", {"1": 139})
    pid, m = importeer(con, "ek2027.zip", STEMWAARDEN_2023)
    assert not [x for x in m if x[0] in ("fout", "let_op")], m
    assert any("gewogen met de stemwaarden" in x[1] for x in m)
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    assert (p["categorie"], p["zetels"], p["drempel_pct"]) == ("EK", 75, 100)
    assert len(register.kieskring_namen(p)) == 16 and register.kieskring_namen(p)["16"] == "Buitenland"
    assert '"16": 20' in p["stemwaarden"]
    # gewogen: lijst 4 heeft 3 stemmen per provincie, maal de som van de stemwaarden (3.546)
    assert con.execute("SELECT stemmen FROM lijst WHERE nr=4").fetchone()[0] == 3 * sum(STEMWAARDEN_2023.values())
    assert gekozen(con, 1)[:3] == [1, 6, 2]     # nummer 6 haalt de hele kiesdeler (gewogen)
    assert gekozen(con, 3)[:2] == [1, 4]
    assert register.controleer_opgeslagen_520(con, pid) == []
    groep = con.execute("SELECT COUNT(*), SUM(zetels) FROM lijst WHERE nr=2 AND groep=1").fetchone()
    assert groep[0] == 2 and groep[1] == 19


def test_ek_eks_110a_en_230c():
    """De voorbeeldbestanden van e-KS (kiesraad/e-ks, src/models/eml/testdata) voor de Eerste Kamer 2027."""
    d = os.path.join(TD, "e-ks")
    d110 = eml.lees_110a(open(os.path.join(d, "110a-ek27.eml.xml"), "rb").read())
    assert d110.verkiezing.categorie == "EK" and d110.zetels == 75 and d110.voorkeurdrempel == 100
    assert [n for _, n in d110.kieskringen][-4:] == ["Bonaire", "Sint Eustatius", "Saba", "Buitenland"]
    k = eml.lees_230(open(os.path.join(d, "230c-ek27.eml.xml"), "rb").read())
    assert {l.kieskring for l in k.lijsten} <= {str(nr) for nr, _ in d110.kieskringen}


def test_er(tmp_path):
    con = maak_con(tmp_path, "ER")
    pid, m = importeer(con, "er2027.zip")
    assert not [x for x in m if x[0] in ("fout", "let_op")], m
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    assert (p["categorie"], p["zetels"], p["drempel_pct"]) == ("ER", 9, 50)
    assert [r[0] or 0 for r in con.execute("SELECT zetels FROM lijst ORDER BY nr")] == [3, 3, 2, 1, 0]
    assert gekozen(con, 2) == [1, 4, 2]          # nummer 4 met voorkeurstemmen (574 > 520)
    assert register.controleer_opgeslagen_520(con, pid) == []
    ids = register.benoem_na_uitslag(con, pid, "2027-03-23", 1)
    con.execute("UPDATE kandidaat SET onverenigbaar='eilandgedeputeerde' WHERE id=(SELECT kandidaat_id FROM benoeming WHERE id=?)",
                (ids[0],))
    c = brieven.context(con, ids[0])
    assert "afkondigingsblad van het openbaar lichaam" in c["bekendmaking"]
    assert "eilandgedeputeerden aftreden" in c["onverenigbaar_zin"]
    for code, sj in opmaak.STANDAARD.items():
        tekst = re.sub(r"<[^>]+>", " ", opmaak.naar_html(sj["tekst"], c))
        for woord in ("gemeenteblad", "Gemeentewet", "raadslid", "wethouder"):
            assert woord not in tekst, (code, woord)
    # vertrek wegens benoeming tot eilandgedeputeerde
    con.execute("UPDATE benoeming SET status='toegelaten'")
    con.execute("UPDATE kandidaat SET status='lid' WHERE gekozen=1")
    kid = con.execute("SELECT kandidaat_id FROM benoeming WHERE id=?", (ids[1],)).fetchone()[0]
    assert register.registreer_vertrek(con, kid, "eilandgedeputeerde", "2027-05-01", 1) is not None
    r = con.execute("SELECT onverenigbaar, status, lid_tot_opvolger FROM kandidaat WHERE id=?", (kid,)).fetchone()
    # blijft lid tot de geloofsbrief van de opvolger is goedgekeurd (art. 14, tweede lid, onder b, WolBES)
    assert (r[0], r[1]) == ("eilandgedeputeerde", "lid") and r[2] is not None


def test_blad_w7():
    assert brieven.blad_w7("KC", "het kiescollege niet-ingezetenen") == "de Staatscourant"
    assert brieven.blad_w7("KC", "het kiescollege van het openbaar lichaam Saba") == "het afkondigingsblad van het openbaar lichaam"
    assert brieven.blad_w7("ER", "de eilandsraad van Bonaire") == "het afkondigingsblad van het openbaar lichaam"
    assert brieven.blad_w7("GR") == "het gemeenteblad" and brieven.blad_w7("EK") == "de Staatscourant"
