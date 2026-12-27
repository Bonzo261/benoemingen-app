"""Lijstengroepen bij provinciale staten (Kieswet P 12 – P 19, W 1 lid 2–5, W 2 per persoon, W 3)."""
import os
import sys
from fractions import Fraction

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import db, eml, lijsten, lijstengroep as lg, register  # noqa: E402

PSG = os.path.join(os.path.dirname(__file__), "..", "testdata", "ps-groep")


# ------------------------------------------------------------------ berekening (zonder database)

def L(sleutel, kk, kandidaten):
    """kandidaten: [(persoon, stemmen)] in lijstvolgorde; stemcijfer = som."""
    return lg.Lijst(sleutel, kk, sum(s for _, s in kandidaten),
                    [lg.Kand(i, p, s) for i, (p, s) in enumerate(kandidaten, 1)])


def namen(r, s):
    return [pos for pos, _ in r.gekozen[s]]


def test_p12_groepskiesdeler_en_restzetels():
    r = lg.verdeel(3, [L("a", 1, [("p", 9000), ("q", 100), ("r", 100)]), L("b", 2, [("s", 3000), ("t", 100), ("u", 100)])],
                   Fraction(10 ** 9))
    # groepskiesdeler 12400/3 = 4133,33: a 9200 -> 2 volle (overschot 933), b 3200 -> 0 volle (overschot 3200) -> restzetel
    assert r.groepskiesdeler == Fraction(12400, 3)
    assert r.zetels == {"a": 2, "b": 1}
    assert [q["rest"] for q in r.p12] == [0, 1]


def test_verschillende_personen_op_hetzelfde_nummer():
    """Zoals JA21 in de testbestanden: nummer 3 is in kieskring 1 een ander dan in kieskring 2."""
    a = L(1, 1, [("berg", 9718), ("ramdin", 1417), ("kaya", 1349), ("peeters", 702)])
    b = L(2, 2, [("berg", 4767), ("ramdin", 952), ("yildiz", 324), ("berard", 250)])
    a.stemcijfer, b.stemcijfer = 13613, 6950
    r = lg.verdeel(3, [a, b], Fraction(17477318, 10000))
    assert r.zetels == {1: 2, 2: 1}
    assert namen(r, 1) == [1, 2]       # Berg en Ramdin met voorkeurstemmen (gezamenlijke lijsten) op lijst 1
    assert namen(r, 2) == [3]          # op lijst 2 schuift Yıldız door, niet Kaya
    assert r.groepsstemmen["ramdin"] == 1417 + 952


def test_p18_op_beide_lijsten_gekozen():
    a = L("a", 1, [("lt", 4000), ("twee", 200), ("a3", 150), ("a4", 100)])
    b = L("b", 3, [("lt", 1800), ("twee", 150), ("b3", 400), ("b4", 300)])
    r = lg.verdeel(4, [a, b], Fraction(500))
    assert r.zetels == {"a": 3, "b": 1}
    assert namen(r, "a") == [1, 2, 3]
    assert namen(r, "b") == [3]        # "twee" telt op a (meer stemmen), b3 schuift door
    assert r.p18 == [("twee", "a", ["b"])]


def test_p16_tweede_lid():
    # lijst a krijgt geen zetel, maar heeft een kandidaat boven de drempel die alleen op a staat
    a = L("a", 1, [("x", 700), ("a2", 10)])
    b = L("b", 2, [("y", 5000), ("b2", 500), ("b3", 400)])
    r = lg.verdeel(2, [a, b], Fraction(600))
    assert r.zetels == {"a": 1, "b": 1}
    assert r.onthouden == [("x", "a", "b")]
    assert namen(r, "a") == [1] and namen(r, "b") == [1]


def test_p13_meer_zetels_dan_kandidaten():
    a = L("a", 1, [("x", 9000)])
    b = L("b", 2, [("y", 1000), ("z", 900)])
    r = lg.verdeel(3, [a, b], Fraction(10 ** 9))
    assert r.zetels == {"a": 1, "b": 2}
    assert any("P 13" in t for _, t in r.meldingen)


def test_p19_rangschikking():
    a = L("a", 1, [("lt", 4000), ("twee", 200), ("drie", 900), ("vier", 100)])
    r = lg.verdeel(1, [a], Fraction(500))
    assert r.rangschikking["a"] == [1, 3, 2, 4]   # gekozen, dan boven de drempel, dan lijstvolgorde


# ------------------------------------------------------------------ inlezen en opvolging

@pytest.fixture
def con(tmp_path):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    c.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('a','A','x',1,'')")
    c.execute("INSERT INTO csb (naam, korte_naam, voorzitter, adres, plaats, aangemaakt) VALUES "
              "('Centraal stembureau Oostmark','CSB Oostmark','P. Voorzitter','Postbus 1\n7300 AA Oostburg','Oostburg','')")
    c.execute("INSERT INTO orgaan (csb_id, naam, soort, adres, aangemaakt) VALUES (1,'provinciale staten van Oostmark','PS',"
              "'Postbus 2\n7300 AB Oostburg','')")
    return c


def bestanden():
    return [(n, open(os.path.join(PSG, n), "rb").read()) for n in sorted(os.listdir(PSG))]


def importeer(con):
    inv, m, g = register.lees_bestanden(bestanden())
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


def test_samenvoegen_lijstengroep():
    k230 = eml.lees_230(open(os.path.join(PSG, "Totaallijsten_PS2027_Oostmark.eml.xml"), "rb").read())
    eenheden, m = lijsten.samenvoegen(k230)
    assert [(e.nr, e.kieskringen, e.groep) for e in eenheden] == [
        (1, ["1", "2"], True), (1, ["3"], True), (2, ["1", "2", "3"], False),
        (3, ["1"], True), (3, ["2"], True), (3, ["3"], True), (4, ["3"], False)]
    assert not [x for x in m if x[0] != "info"]


def test_510d_per_kieskring():
    t = eml.lees_510(open(os.path.join(PSG, "Totaaltelling_PS2027_Oostmark.eml.xml"), "rb").read())
    per = eml.eenheid_per_kieskring(t, [("1", "Oostburg"), ("2", "Marken"), ("3", "Veldhuizen")])
    assert set(per) == {"1", "2", "3"}
    # het totaal telt nummer 3 van Groen Oostmark (drie verschillende personen) bij elkaar op; per kieskring niet
    assert t.kandidaatstemmen[(3, 3)] == 200 + 120 + 560
    assert per["3"]["kandidaat"][(3, 3)] == 560


def test_inlezen_lijstengroepen(con):
    pid, m = importeer(con)
    assert not [x for x in m if x[0] == "let_op"], m
    assert con.execute("SELECT SUM(zetels) FROM lijst WHERE periode_id=?", (pid,)).fetchone()[0] == 39
    a, b = lijst(con, 1, "1,2"), lijst(con, 1, "3")
    assert (a["groep"], a["zetels"], b["zetels"]) == (1, 3, 1)
    assert a["stemmen"] == 3670 + 2300 and b["stemmen"] == 3180   # per lijst, niet per nummer opgeteld
    assert gekozen(con, 1, "1,2") == [1, 2, 3]
    assert gekozen(con, 1, "3") == [3]       # nummer 2 telt op lijst A (P 18)
    assert gekozen(con, 3, "1") == [1] and gekozen(con, 3, "2") == [4] and gekozen(con, 3, "3") == []
    y = kand(con, 3, "3", 3)
    assert y["stemmen"] == 560 and y["stemmen_groep"] == 560 and not y["gekozen"]
    lt = kand(con, 3, "2", 1)
    assert lt["stemmen"] == 600 and lt["stemmen_groep"] == 2300 and lt["persoon"] == kand(con, 3, "1", 1)["persoon"]
    assert register.controleer_opgeslagen_520(con, pid) == []


def test_520_afwijkend_geeft_waarschuwing(con):
    data = dict(bestanden())
    inv, _, g = register.lees_bestanden(list(data.items()))
    # zoals een 520 die per nummer samenvoegt: op plaats van X (C2 nr 4) staat de persoon van C1 nr 4
    p_c14 = [k for l in inv.k230.lijsten if l.nr == 3 and l.kieskring == "1" for k in l.kandidaten if k.positie == 4][0]
    for gk in inv.u520.per_lijst[3]:
        if gk.volgorde == 2:
            gk.voorletters, gk.tussenvoegsel, gk.achternaam, gk.korte_code = p_c14.voorletters, p_c14.tussenvoegsel, p_c14.achternaam, ""
    pid, m = register.importeer(con, 1, inv, g, 1)
    assert any(x[0] == "let_op" and "Lijstengroep 3" in x[1] and "520" in x[1] for x in m)
    assert gekozen(con, 3, "2") == [4]  # de berekening gaat voor


def _na_uitslag(con, pid):
    for bid in register.benoem_na_uitslag(con, pid, "2027-03-25", 1):
        register.registreer_besluit_benoemde(con, bid, "aangenomen", "2027-03-26", 1)
        register.registreer_besluit_benoemde(con, bid, "toegelaten", "2027-03-27", 1)


def test_w2_per_persoon(con):
    pid, _ = importeer(con)
    twee_b = kand(con, 1, "3", 2)
    assert "gekozen" in register.uitsluitingsreden(con, twee_b)
    _na_uitslag(con, pid)
    twee_b = kand(con, 1, "3", 2)
    r = register.uitsluitingsreden(con, twee_b)
    assert "al lid" in r and "kieskringen 1 Oostburg, 2 Marken" in r


def test_w1_derde_en_vijfde_lid(con):
    pid, _ = importeer(con)
    _na_uitslag(con, pid)
    g1 = kand(con, 3, "1", 1)
    vid = register.registreer_vertrek(con, g1["id"], "overlijden", "2027-05-01", 1)
    opv, _, melding = register.zoek_opvolger(con, vid)
    y = kand(con, 3, "3", 3)
    assert opv["id"] == y["id"] and "derde lid" in melding
    bid = register.benoem_opvolger(con, vid, "2027-05-03", 1)
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (bid,)).fetchone()
    assert b["onthouden_lijst_id"] == lijst(con, 3, "1")["id"]
    register.registreer_besluit_benoemde(con, bid, "aangenomen", "2027-05-04", 1)
    register.registreer_besluit_benoemde(con, bid, "toegelaten", "2027-05-05", 1)
    # Y vertrekt: geen kandidaat meer zoals bedoeld in het derde lid, dus de plaats gaat terug naar C1 (vijfde lid)
    vid2 = register.registreer_vertrek(con, y["id"], "ontslag", "2027-08-01", 1)
    opv2, _, melding2 = register.zoek_opvolger(con, vid2)
    assert opv2["id"] == kand(con, 3, "1", 2)["id"] and "vijfde lid" in melding2


def test_w3_lijst_van_de_groep_uitgeput(con):
    pid, _ = importeer(con)
    _na_uitslag(con, pid)
    b = lijst(con, 1, "3")
    con.execute("UPDATE kandidaat SET wil_niet=1 WHERE lijst_id=? AND positie>3", (b["id"],))
    b3 = kand(con, 1, "3", 3)
    vid = register.registreer_vertrek(con, b3["id"], "ontslag", "2027-06-01", 1)
    opv, _, _ = register.zoek_opvolger(con, vid)
    assert opv is None
    a = register.lijstuitputting(con, vid)
    assert a["methode"] == "w3" and a["winnaar"]["lijst"]["id"] == lijst(con, 1, "1,2")["id"]
    bid = register.benoem_opvolger(con, vid, "2027-06-03", 1)
    nieuw = con.execute("SELECT k.* FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id WHERE b.id=?", (bid,)).fetchone()
    assert nieuw["id"] == kand(con, 1, "1,2", 4)["id"]
    ov = con.execute("SELECT * FROM zetel_overgang WHERE vacature_id=?", (vid,)).fetchone()
    assert ov["stap"] == "w3"


def test_brief_noemt_kieskring(con):
    from app import brieven
    pid, _ = importeer(con)
    _na_uitslag(con, pid)
    g1 = kand(con, 3, "1", 1)
    vid = register.registreer_vertrek(con, g1["id"], "ontslag", "2027-05-01", 1)
    bid = register.benoem_opvolger(con, vid, "2027-05-03", 1)
    ctx = brieven.context(con, bid)
    assert "kieskring 3 Veldhuizen" in ctx["lijst_naam"] and "derde lid" in ctx["reden_benoeming"]
    assert "derde lid" in ctx["artikel_opvolging"]


def test_migratie_unique_lijst(tmp_path):
    c = db.connect(str(tmp_path / "oud.sqlite"))
    db.init(c)
    # zet de tabel terug naar de opbouw van vóór 1.17.0
    c.execute("PRAGMA foreign_keys = OFF")
    c.executescript("""
      CREATE TABLE lijst_oud (id INTEGER PRIMARY KEY, periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
        nr INTEGER NOT NULL, naam TEXT NOT NULL, type TEXT NOT NULL DEFAULT '', stemmen INTEGER, zetels INTEGER,
        kieskringen TEXT NOT NULL DEFAULT '', groep INTEGER NOT NULL DEFAULT 0, UNIQUE (periode_id, nr));
      DROP TABLE lijst; ALTER TABLE lijst_oud RENAME TO lijst; PRAGMA user_version = 13;""")
    c.execute("PRAGMA foreign_keys = ON")
    db.init(c)
    sql = c.execute("SELECT sql FROM sqlite_master WHERE name='lijst'").fetchone()[0]
    assert "UNIQUE (periode_id, nr, kieskringen)" in sql
    assert c.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSIE


def test_510d_osv2020_korte_codes():
    """OSV2020 (PS2023): het totaal noemt kandidaten alleen bij korte code; per hoofdstembureau Id en korte code,
    en de eenheid heet "Kieskring <naam>"."""
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="510d" SchemaVersion="5">
<Count><Election><ElectionIdentifier Id="PS2023_Test"><ElectionCategory>PS</ElectionCategory></ElectionIdentifier>
<Contests><Contest><ContestIdentifier Id="alle"/>
<TotalVotes><Selection><AffiliationIdentifier Id="1"><RegisteredName>A</RegisteredName></AffiliationIdentifier><ValidVotes>30</ValidVotes></Selection>
<Selection><Candidate><CandidateIdentifier ShortCode="JansenP"/></Candidate><ValidVotes>20</ValidVotes></Selection>
<Selection><Candidate><CandidateIdentifier ShortCode="VriesK"/></Candidate><ValidVotes>10</ValidVotes></Selection></TotalVotes>
<ReportingUnitVotes><ReportingUnitIdentifier Id="HSB2">Kieskring Tilburg</ReportingUnitIdentifier>
<Selection><AffiliationIdentifier Id="1"><RegisteredName>A</RegisteredName></AffiliationIdentifier><ValidVotes>30</ValidVotes></Selection>
<Selection><Candidate><CandidateIdentifier Id="1" ShortCode="JansenP"/></Candidate><ValidVotes>20</ValidVotes></Selection>
<Selection><Candidate><CandidateIdentifier Id="2" ShortCode="VriesK"/></Candidate><ValidVotes>10</ValidVotes></Selection></ReportingUnitVotes>
</Contest></Contests></Election></Count></EML>"""
    t = eml.lees_510(xml)
    assert t.kandidaatstemmen == {} and t.kandidaatstemmen_code == {(1, "JansenP"): 20, (1, "VriesK"): 10}
    per = eml.eenheid_per_kieskring(t, [("2", "Tilburg")])
    assert per["2"]["kandidaat"][(1, 2)] == 10 and per["2"]["code"][(1, 1)] == "JansenP"
    t.eenheden = {"x": dict(t.eenheden["HSB2"])}
    assert eml.eenheid_per_kieskring(t, [("2", "Tilburg")])["2"]["naam"] == "Kieskring Tilburg"


def test_230b_per_kieskring_samengevoegd():
    data = open(os.path.join(PSG, "Totaallijsten_PS2027_Oostmark.eml.xml"), "rb").read()
    k = eml.lees_230(data)
    a = eml.Kandidatenlijsten(k.soort, k.verkiezing, k.autoriteit, [l for l in k.lijsten if l.kieskring == "1"], [])
    b = eml.Kandidatenlijsten(k.soort, k.verkiezing, k.autoriteit, [l for l in k.lijsten if l.kieskring != "1"], [])
    samen = eml.voeg_230_samen(eml.voeg_230_samen(a, b), a)
    assert len(samen.lijsten) == len(k.lijsten)


def test_romeinse_kieskringen():
    assert [eml.kieskring_nr(x) for x in ("I", "II", "IV", "IX", "XII", "3", "alle")] == ["1", "2", "4", "9", "12", "3", "alle"]
    data = open(os.path.join(PSG, "Totaallijsten_PS2027_Oostmark.eml.xml"), "rb").read()
    data = data.replace(b'<ContestIdentifier Id="2">', b'<ContestIdentifier Id="II">')
    assert {l.kieskring for l in eml.lees_230(data).lijsten} == {"1", "2", "3"}


def test_belongstoset_wijkt_af():
    """e-KS markeert een stel met BelongsToSet; klopt dat niet met de kandidaten, dan een waarschuwing."""
    data = open(os.path.join(PSG, "Totaallijsten_PS2027_Oostmark.eml.xml"), "rb").read().decode()
    k = eml.lees_230(data.encode())
    for l in k.lijsten:
        if l.nr == 3:
            l.stel = "1"          # zegt: kieskring 1, 2 en 3 zijn een stel, maar de kandidaten verschillen
        if l.nr == 1:
            l.stel = "1" if l.kieskring in ("1", "2") else ""   # klopt met de kandidaten
    _, m = lijsten.samenvoegen(k)
    let_op = [t for n, t in m if n == "let_op"]
    assert len(let_op) == 1 and let_op[0].startswith("Lijst 3:") and "BelongsToSet" in let_op[0]


def _510c_uit_510d(data: bytes) -> list:
    """Maakt per hoofdstembureau een 510c uit de tellingen per eenheid in de 510d (zoals een HSB die zou leveren)."""
    from app import eml
    t = eml.lees_510(data)
    v = t.verkiezing
    uit = []
    for sleutel, e in t.eenheden.items():
        kk = sleutel.replace("HSB", "")
        sel = ""
        for nr in sorted(e["lijst"]):
            sel += (f'<Selection><AffiliationIdentifier Id="{nr}"><RegisteredName>x</RegisteredName></AffiliationIdentifier>'
                    f'<ValidVotes>{e["lijst"][nr]}</ValidVotes></Selection>')
            for (n, pos), st in sorted(e["kandidaat"].items()):
                if n == nr:
                    sel += (f'<Selection><Candidate><CandidateIdentifier Id="{pos}"/></Candidate>'
                            f'<ValidVotes>{st}</ValidVotes></Selection>')
        x = ('<?xml version="1.0" encoding="UTF-8"?><EML xmlns="urn:oasis:names:tc:evs:schema:eml" '
             'xmlns:kr="http://www.kiesraad.nl/extensions" Id="510c" SchemaVersion="5"><TransactionId>1</TransactionId>'
             f'<Count><EventIdentifier/><Election><ElectionIdentifier Id="{v.id}"><ElectionName>{v.naam}</ElectionName>'
             f'<ElectionCategory>{v.categorie}</ElectionCategory></ElectionIdentifier><Contests><Contest>'
             f'<ContestIdentifier Id="{kk}"><ContestName>{e["naam"]}</ContestName></ContestIdentifier>'
             f'<TotalVotes>{sel}</TotalVotes></Contest></Contests></Election></Count></EML>')
        uit.append((f"Telling_kieskring_{kk}.eml.xml", x.encode()))
    return uit


def test_alleen_510c_zonder_510d(con):
    """Zonder 510d telt de app de 510c's van de hoofdstembureaus op; de uitkomst is dezelfde."""
    def uitkomst(fs):
        c = con
        inv, m, g = register.lees_bestanden(fs)
        assert not [x for x in register.controleer_invoer(inv) + m if x[0] == "fout"], m
        pid, _ = register.importeer(c, 1, inv, g, 1)
        return {(r[0], r[1], r[2]): (r[3], r[4]) for r in c.execute(
            "SELECT l.nr, l.kieskringen, k.positie, k.rang, k.gekozen FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id "
            "WHERE k.periode_id=?", (pid,))}
    fs = bestanden()
    t510d = [x for x in fs if "Totaaltelling" in x[0]][0]
    met_d = uitkomst(fs)
    con.execute("DELETE FROM periode")
    zonder_d = uitkomst([x for x in fs if x is not t510d] + _510c_uit_510d(t510d[1]))
    assert met_d == zonder_d
    # een ontbrekende kieskring is een fout
    inv, m, _ = register.lees_bestanden([x for x in fs if x is not t510d] + _510c_uit_510d(t510d[1])[:-1])
    assert any("De 510c ontbreekt voor kieskring" in x[1] for x in m if x[0] == "fout")
