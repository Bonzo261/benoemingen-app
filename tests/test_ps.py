"""Provinciale staten met twee kieskringen: stellen gelijkluidende lijsten (P 2), opvolging, gedeputeerde."""
import io
import os
import sys

import pytest
from docx import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, db, eml, lijsten, register  # noqa: E402

PS = os.path.join(os.path.dirname(__file__), "..", "testdata", "ps")


def bestanden(vervang=None):
    uit = []
    for n in sorted(os.listdir(PS)):
        data = open(os.path.join(PS, n), "rb").read()
        if vervang and vervang[0] in n:
            data = vervang[1](data)
        uit.append((n, data))
    return uit


@pytest.fixture
def con(tmp_path):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    c.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('a','A','x',1,'')")
    c.execute("INSERT INTO csb (naam, korte_naam, voorzitter, adres, plaats, aangemaakt) VALUES "
              "('Centraal stembureau voor de verkiezing van de leden van provinciale staten van Zuidwold','CSB Zuidwold',"
              "'P. Voorzitter','Postbus 9\n5100 AA Noordstad','Noordstad','')")
    c.execute("INSERT INTO orgaan (csb_id, naam, soort, adres, aangemaakt) VALUES (1,'provinciale staten van Zuidwold','PS',"
              "'Postbus 10\n5100 AB Noordstad','')")
    return c


def importeer(con, vervang=None):  # noqa: F811
    inv, m, g = register.lees_bestanden(bestanden(vervang))
    return register.importeer(con, 1, inv, g, 1)


def kand(con, nr, pos):  # noqa: F811
    return con.execute("SELECT k.* FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=? AND k.positie=?", (nr, pos)).fetchone()


def test_stellen_samengevoegd(con):  # noqa: F811
    k230 = eml.lees_230(open(os.path.join(PS, "Totaallijsten_PS2027_Zuidwold.eml.xml"), "rb").read())
    assert len(k230.lijsten) == 9  # 4 stellen in 2 kieskringen + 1 losse lijst
    eenheden, m = lijsten.samenvoegen(k230)
    assert [e.nr for e in eenheden] == [1, 2, 3, 4, 5] and not m
    assert eenheden[0].kieskringen == ["1", "2"] and eenheden[4].kieskringen == ["2"]
    assert not any(k.verwijzing for e in eenheden for k in e.kandidaten)


def test_inlezen_ps(con):  # noqa: F811
    pid, m = importeer(con)
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    assert p["categorie"] == "PS" and p["zetels"] == 39 and p["drempel_pct"] == 25
    assert con.execute("SELECT COUNT(*) FROM lijst WHERE periode_id=?", (pid,)).fetchone()[0] == 5
    assert con.execute("SELECT COUNT(*) FROM kandidaat WHERE gekozen=1").fetchone()[0] == 39
    assert kand(con, 2, 7)["gekozen"] == 1  # met voorkeurstemmen
    # iedereen heeft een correspondentieadres, ook wie in kieskring 2 alleen als verwijzing staat
    zonder = con.execute("SELECT COUNT(*) FROM kandidaat k WHERE NOT EXISTS (SELECT 1 FROM adres a WHERE a.kandidaat_id=k.id)").fetchone()[0]
    assert zonder == 0
    assert not [x for x in m if x[0] in ("fout",) or "wijken af" in x[1]]


def test_lijstengroep_zonder_telling_per_kieskring(con):  # noqa: F811
    def wijzig(data):
        # lijst 3 in kieskring 2 een andere kandidaat 2: geen stel meer maar een lijstengroep
        txt = data.decode()
        i = txt.index('<ContestIdentifier Id="2">')
        j = txt.index('<AffiliationIdentifier Id="3">', i)
        k = txt.index("<ShortCode>", txt.index('<CandidateIdentifier Id="2">', j))
        return (txt[:k] + "<ShortCode>Onbekend" + txt[k + len("<ShortCode>"):]).encode()
    inv, m, g = register.lees_bestanden(bestanden(("Totaallijsten", wijzig)))
    # de testset Zuidwold heeft alleen een totaal in de 510d: voor een lijstengroep is de telling per kieskring nodig
    fouten = [x for x in m + register.controleer_invoer(inv) if x[0] == "fout"]
    assert any("lijstengroep" in x[1] and "per kieskring" in x[1] for x in fouten)


def test_opvolging_en_gedeputeerde(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2027-03-24", 1)
    for b in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, b[0], "aangenomen", "2027-03-26", 1)
        register.registreer_besluit_benoemde(con, b[0], "toegelaten", "2027-03-26", 1)
    lid = kand(con, 3, 1)
    vid = register.registreer_vertrek(con, lid["id"], "gedeputeerde", "2027-05-01", 1)
    v = con.execute("SELECT * FROM vacature WHERE id=?", (vid,)).fetchone()
    assert "gedeputeerde" in register.REDENEN_VACATURE[v["reden"]] and "Provinciewet" in register.REDENEN_VACATURE[v["reden"]]
    opv, _, _ = register.zoek_opvolger(con, vid)
    assert opv["lijst_id"] == lid["lijst_id"] and opv["rang"] == 10  # lijst 3 heeft 9 zetels
    bid = register.benoem_opvolger(con, vid, "2027-05-03", 1)
    did = brieven.maak(con, bid, "besluit_w1-3", 1, pdf=False)
    t = "\n".join(p.text for p in Document(io.BytesIO(con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()[0])).paragraphs)
    assert "provinciaal blad" in t and "gedeputeerde" in t and "{{" not in t
    # de oud-statenlid is gedeputeerde; bij een volgende plaats komt hij weer in aanmerking, met een waarschuwing
    weg = kand(con, 3, 1)
    assert register.onverenigbaar(weg) == "gedeputeerde"
    m = register.onverenigbaar_melding(weg, False, "PS")
    assert "Provinciewet" in m and "provinciale staten" in m and "Gemeentewet" not in m


def test_lijstuitputting_ps_geen_opvolger(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2027-03-24", 1)
    for b in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, b[0], "aangenomen", "2027-03-26", 1)
        register.registreer_besluit_benoemde(con, b[0], "toegelaten", "2027-03-26", 1)
    # lijst 1 heeft 14 kandidaten en 14 zetels: bij een vacature is de lijst uitgeput; 39 zetels, dus W 4 tweede lid
    vid = register.registreer_vertrek(con, kand(con, 1, 1)["id"], "ontslag", "2027-06-01", 1)
    opv, _, melding = register.zoek_opvolger(con, vid)
    assert opv is None and "lijstuitputting" in melding
    lu = register.lijstuitputting(con, vid)
    assert lu["methode"] == "w4_lid2"
