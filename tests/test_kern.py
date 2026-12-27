import io
import os
import sys

import pytest
from docx import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, db, eml, register  # noqa: E402

TD = os.path.join(os.path.dirname(os.path.dirname(__file__)), "testdata")
BESTANDEN = ["Verkiezingsdefinitie_GR2026_Juinen.eml.xml", "Totaallijsten_GR2026_Juinen.eml.xml",
             "Kandidatenlijsten_GR2026_Juinen.eml.xml", "Totaaltelling_GR2026_Juinen.eml.xml", "Uitslag_GR2026_Juinen.eml.xml"]


def lees(*namen):
    return [(n, open(os.path.join(TD, n), "rb").read()) for n in namen]


@pytest.fixture
def con(tmp_path):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    c.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('a','A','x',1,'')")
    c.execute("INSERT INTO csb (naam, korte_naam, voorzitter, adres, plaats, aangemaakt) VALUES "
              "('Centraal stembureau voor de verkiezing van de gemeenteraad van Juinen','CSB Juinen','J. Voorzitter',"
              "'Postbus 1\n9100 AA Juinen','Juinen','')")
    c.execute("INSERT INTO orgaan (csb_id, naam, soort, adres, aangemaakt) VALUES (1,'de gemeenteraad van Juinen','GR',"
              "'Postbus 2\n9100 AB Juinen','')")
    return c


def importeer(con, namen=BESTANDEN, zetels=None):
    inv, m, gelezen = register.lees_bestanden(lees(*namen))
    pid, mm = register.importeer(con, 1, inv, gelezen, 1, zetels)
    return pid, m + mm


def k(con, lijst, pos):
    return con.execute("SELECT k.* FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=? AND k.positie=?",
                       (lijst, pos)).fetchone()


def test_230c_adressen_en_gemachtigde():
    data = open(os.path.join(TD, BESTANDEN[1]), "rb").read()
    k230 = eml.lees_230(data)
    ks = {(x.lijst, x.positie): x for l in k230.lijsten for x in l.kandidaten}
    assert ks[(4, 3)].woonplaats == "Juinen"
    assert ks[(4, 3)].correspondentieadres.plaats == "Oosterwijk"
    assert ks[(4, 3)].correspondentieadres.regels == ["p/a Kantoor Voorstraat", "Voorstraat 88"]
    assert ks[(2, 4)].correspondentieadres is None and ks[(2, 4)].gemachtigde_naam == "M. Vreeswijk"
    assert ks[(2, 4)].woonland == "BE"
    assert ks[(3, 2)].correspondentieadres is None and ks[(3, 2)].gemachtigde_adres is None
    assert ks[(1, 1)].correspondentieadres.postcode == "9101 AB"   # 9101AB genormaliseerd


def test_osv_fragment_zonder_shortcode():
    xml = b"""<EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions"
      xmlns:xal="urn:oasis:names:tc:ciq:xsdschema:xAL:2.0" xmlns:xnl="urn:oasis:names:tc:ciq:xsdschema:xNL:2.0" Id="230c" SchemaVersion="5">
      <CandidateList><Election><ElectionIdentifier Id="X"><ElectionCategory>GR</ElectionCategory></ElectionIdentifier>
      <Contest><ContestIdentifier Id="geen"/><Affiliation><AffiliationIdentifier Id="1"><RegisteredName>P</RegisteredName></AffiliationIdentifier>
      <Type>op zichzelf staande lijst</Type><Candidate><CandidateIdentifier Id="1"/><CandidateFullName><xnl:PersonName>
      <xnl:NameLine NameType="Initials">K.</xnl:NameLine><xnl:LastName>Proef</xnl:LastName></xnl:PersonName></CandidateFullName>
      <QualifyingAddress><xal:Locality><xal:LocalityName>Woonplaats</xal:LocalityName></xal:Locality></QualifyingAddress>
      <Contact><MailingAddress><xal:Locality><xal:AddressLine>Postweg 1</xal:AddressLine><xal:LocalityName>Postplaats</xal:LocalityName>
      <xal:PostalCode><xal:PostalCodeNumber>5211 HH</xal:PostalCodeNumber></xal:PostalCode></xal:Locality></MailingAddress></Contact>
      </Candidate></Affiliation></Contest></Election></CandidateList></EML>"""
    c = eml.lees_230(xml).lijsten[0].kandidaten[0]
    assert c.woonplaats == "Woonplaats" and c.correspondentieadres.plaats == "Postplaats"
    assert c.correspondentieadres.postcode == "5211 HH"


def test_shortcode_verwijzing():
    xml = b"""<EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:xnl="urn:oasis:names:tc:ciq:xsdschema:xNL:2.0" Id="230c">
      <CandidateList><Election><ElectionIdentifier Id="X"/>
      <Contest><ContestIdentifier Id="1"/><Affiliation><AffiliationIdentifier Id="1"/>
        <Candidate><CandidateIdentifier Id="1" ShortCode="ProefK"/><CandidateFullName><xnl:PersonName><xnl:LastName>Proef</xnl:LastName></xnl:PersonName></CandidateFullName></Candidate></Affiliation></Contest>
      <Contest><ContestIdentifier Id="2"/><Affiliation><AffiliationIdentifier Id="1"/>
        <Candidate><CandidateIdentifier Id="1"><ShortCode>ProefK</ShortCode></CandidateIdentifier></Candidate></Affiliation></Contest>
      </Election></CandidateList></EML>"""
    r = eml.lees_230(xml)
    assert r.lijsten[1].kandidaten[0].achternaam == "Proef" and r.lijsten[1].kandidaten[0].verwijzing


def test_import_en_rangschikking_gelijk_aan_520(con):
    pid, m = importeer(con)
    assert not [x for x in m if x[0] == "fout"]
    assert not [x for x in m if "wijkt af" in x[1]], m
    # kandidaat 9 van lijst 1 haalt de voorkeurdrempel en is gekozen
    assert k(con, 1, 9)["gekozen"] == 1 and k(con, 1, 9)["rang"] == 2
    assert con.execute("SELECT SUM(gekozen) FROM kandidaat WHERE periode_id=?", (pid,)).fetchone()[0] == 23
    # adressen: correspondentie, gemachtigde, geen
    assert register.huidig_adres(con, k(con, 4, 3)["id"])["plaats"] == "Oosterwijk"
    assert register.huidig_adres(con, k(con, 2, 4)["id"])["soort"] == "gemachtigde"
    assert register.huidig_adres(con, k(con, 3, 2)["id"]) is None


def test_zonder_520_handmatige_zetels(con):
    namen = [n for n in BESTANDEN if not n.startswith("Uitslag")]
    with pytest.raises(register.RegisterFout):
        importeer(con, namen)
    pid, _ = importeer(con, namen, {1: 9, 2: 6, 3: 4, 4: 2, 5: 2})
    assert k(con, 1, 9)["gekozen"] == 1


def test_andere_verkiezing_geweigerd(con):
    data = open(os.path.join(TD, BESTANDEN[1]), "rb").read().replace(b"GR2026_Juinen", b"GR2026_Elders")
    inv, m, g = register.lees_bestanden(lees(BESTANDEN[0], BESTANDEN[3], BESTANDEN[4]) + [("x.xml", data)])
    assert any("verschillende verkiezingen" in x[1] for x in m)


def test_niet_ondersteunde_soort(con):
    data = open(os.path.join(TD, BESTANDEN[0]), "rb").read().replace(b"<ElectionCategory>GR", b"<ElectionCategory>ER")
    inv, m, g = register.lees_bestanden([("110a", data)] + lees(*BESTANDEN[1:]))
    assert any("Dit is ER" in x[1] and "kiescollege (KC)" in x[1] for x in register.controleer_invoer(inv))


def test_hele_cyclus(con):
    pid, _ = importeer(con)
    con.execute("UPDATE periode SET eerste_vergadering='2026-03-26' WHERE id=?", (pid,))
    ids = register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    assert len(ids) == 23
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (ids[0],)).fetchone()
    assert b["termijn_dagen"] == 10 and b["uiterste_datum"] == "2026-04-02"
    # lijst 1 nr 3 (rang 3) neemt niet aan -> vacature, opvolger is de eerstvolgende niet-gekozene: rang 10
    b13 = con.execute("SELECT b.id FROM benoeming b WHERE kandidaat_id=?", (k(con, 1, 3)["id"],)).fetchone()["id"]
    register.registreer_besluit_benoemde(con, b13, "niet_aangenomen", "2026-03-25", 1)
    v = con.execute("SELECT * FROM vacature").fetchone()
    assert v["reden"] == "niet_aangenomen" and v["na_eerste_vergadering"] == 0
    opv, uit, _ = register.zoek_opvolger(con, v["id"])
    assert (opv["positie"], opv["rang"]) == (10, 10)
    bid = register.benoem_opvolger(con, v["id"], "2026-03-25", 1)
    assert con.execute("SELECT termijn_dagen FROM benoeming WHERE id=?", (bid,)).fetchone()[0] == 10
    assert brieven.besluitsjabloon(con, bid) == "besluit_w1-1"
    # alle anderen aannemen en toelaten
    for row in con.execute("SELECT id FROM benoeming WHERE status='open'").fetchall():
        register.registreer_besluit_benoemde(con, row["id"], "aangenomen", "2026-03-26", 1)
        register.registreer_besluit_benoemde(con, row["id"], "toegelaten", "2026-03-26", 1)
    assert con.execute("SELECT COUNT(*) FROM kandidaat WHERE status='lid'").fetchone()[0] == 23
    # ontslag na de eerste vergadering -> 28 dagen; kandidaat met verklaring W 2 f wordt overgeslagen
    register.zet_vlag(con, k(con, 1, 11)["id"], "wil_niet", True, 1)
    vid = register.registreer_vertrek(con, k(con, 1, 1)["id"], "ontslag", "2026-06-01", 1)
    opv, uit, _ = register.zoek_opvolger(con, vid)
    # W 2 onder d geldt alleen voor de plaats die nr 3 niet aannam: bij deze andere plaats komt nr 3 weer in aanmerking
    assert opv["positie"] == 3
    reden = {x["positie"]: r for x, r in uit}
    assert "onder g" in reden[1]
    # wil nr 3 ook nu niet: verklaring W 2 (onder f); dan is nr 12 aan de beurt (nr 11 wil ook niet)
    register.zet_vlag(con, k(con, 1, 3)["id"], "wil_niet", True, 1)
    opv, uit, _ = register.zoek_opvolger(con, vid)
    assert opv["positie"] == 12
    reden = {x["positie"]: r for x, r in uit}
    assert "onder f" in reden[11] and "onder f" in reden[3] and "onder g" in reden[1] and "onder e" in reden[10]
    bid = register.benoem_opvolger(con, vid, "2026-06-03", 1)
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (bid,)).fetchone()
    assert b["termijn_dagen"] == 28
    import json
    alle = json.loads(b["uitgesloten"])
    assert sorted(x["positie"] for x in alle) == list(range(1, 12))  # alle hoger gerangschikten, met hun plaats op de lijst
    assert {x["soort"] for x in alle} == {"lid", "opengevallen", "overig"}
    namen = [x["naam"] for x in brieven.uitgesloten_in_besluit(alle)]
    assert namen == [register._naam(k(con, 1, 3)), register._naam(k(con, 1, 11))]  # geen zittende leden, niet de vertrekker
    t = brieven.tabel_uitgesloten(brieven.uitgesloten_in_besluit(alle))
    assert t.kop == ["Nr.", "Naam", "Woonplaats", "Reden"] and [r[0] for r in t.rijen] == ["3", "11"]
    assert t.rijen[0][3].startswith("Heeft verklaard") and "onder f" in t.rijen[0][3]
    # oude benoemingen (zonder soort en positie) blijven werken, zonder kolom Nr.
    oud = [{"naam": "A", "woonplaats": "B", "reden": "is overleden (W 2, eerste lid, onder a)"}]
    assert brieven.uitgesloten_in_besluit(oud) == oud and brieven.tabel_uitgesloten(oud).kop == ["Naam", "Woonplaats", "Reden"]
    # in het besluit staan ze als Word-tabel
    did = brieven.maak(con, bid, brieven.besluitsjabloon(con, bid), 1, pdf=False)
    data = con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()["docx"]
    if os.environ.get("BENOEMINGEN_TEST_UITVOER"):
        open(os.path.join(os.environ["BENOEMINGEN_TEST_UITVOER"], "besluit.docx"), "wb").write(data)
        from app import handtekening
        from test_handtekening import _scan
        handtekening.opslaan(con, 1, _scan())
        did2 = brieven.maak(con, bid, brieven.besluitsjabloon(con, bid), 1, pdf=False)
        open(os.path.join(os.environ["BENOEMINGEN_TEST_UITVOER"], "besluit_handtekening.docx"), "wb").write(
            con.execute("SELECT docx FROM document WHERE id=?", (did2,)).fetchone()["docx"])
        handtekening.verwijderen(con, 1)
    from docx import Document
    d = Document(io.BytesIO(data))
    tabellen = [t for t in d.tables if t.rows[0].cells[0].text == "Nr."]
    assert len(tabellen) == 1 and len(tabellen[0].rows) == 3
    assert tabellen[0].rows[1].cells[1].text == register._naam(k(con, 1, 3))
    tekst = "\n".join(p.text for p in d.paragraphs)
    assert "buiten beschouwing gelaten voor benoeming" in tekst and "{{" not in tekst


def test_w2_onder_d_alleen_voor_dezelfde_plaats(con):
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    # nr 3 neemt niet aan (geen bericht): plaats A; nr 10 wordt benoemd en neemt ook niet aan
    b3 = con.execute("SELECT id FROM benoeming WHERE kandidaat_id=?", (k(con, 1, 3)["id"],)).fetchone()["id"]
    register.registreer_besluit_benoemde(con, b3, "geacht_niet_aangenomen", "2026-04-03", 1)
    va = con.execute("SELECT * FROM vacature ORDER BY id DESC LIMIT 1").fetchone()
    assert va["reden"] == "geacht_niet_aangenomen" and va["benoeming_id"] == b3
    b10 = register.benoem_opvolger(con, va["id"], "2026-04-03", 1)
    assert brieven.besluitsjabloon(con, b10) == "besluit_w1-1"
    register.registreer_besluit_benoemde(con, b10, "niet_aangenomen", "2026-04-08", 1)
    vb = con.execute("SELECT * FROM vacature ORDER BY id DESC LIMIT 1").fetchone()
    # zelfde plaats: nr 3 en nr 10 blijven buiten beschouwing (onder d), nr 11 is aan de beurt
    assert register.plaats_sleutel(con, vb) == register.plaats_sleutel(con, va) == ("uitslag", b3)
    opv, uit, _ = register.zoek_opvolger(con, vb["id"])
    assert opv["positie"] == 11
    reden = {x["positie"]: r for x, r in uit}
    assert "onder d" in reden[3] and "onder d" in reden[10]
    b11 = register.benoem_opvolger(con, vb["id"], "2026-04-08", 1)
    for row in con.execute("SELECT id FROM benoeming WHERE status='open'").fetchall():
        register.registreer_besluit_benoemde(con, row["id"], "aangenomen", "2026-04-09", 1)
        register.registreer_besluit_benoemde(con, row["id"], "toegelaten", "2026-04-09", 1)
    assert con.execute("SELECT status FROM benoeming WHERE id=?", (b11,)).fetchone()[0] == "toegelaten"
    # andere plaats: nr 3 komt weer als eerste in aanmerking
    vc = register.registreer_vertrek(con, k(con, 1, 2)["id"], "ontslag", "2026-09-01", 1)
    opv, _, _ = register.zoek_opvolger(con, vc)
    assert opv["positie"] == 3
    did = brieven.maak(con, b10, "besluit_w1-1", 1, pdf=False)
    tekst = _tekst(con, did)
    assert "wordt daarom geacht de benoeming niet aan te nemen" in tekst and "mededeling gedaan in het gemeenteblad" in tekst


def test_termijn_28_dagen_en_besluit_w13(con):
    pid, _ = importeer(con)
    con.execute("UPDATE periode SET eerste_vergadering='2026-03-26' WHERE id=?", (pid,))
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    for row in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, row["id"], "aangenomen", "2026-03-26", 1)
        register.registreer_besluit_benoemde(con, row["id"], "toegelaten", "2026-03-26", 1)
    vid = register.registreer_vertrek(con, k(con, 2, 1)["id"], "overlijden", "2026-09-10", 1)
    bid = register.benoem_opvolger(con, vid, "2026-09-14", 1)
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (bid,)).fetchone()
    assert b["termijn_dagen"] == 28 and b["uiterste_datum"] == "2026-10-12"
    opv = con.execute("SELECT * FROM kandidaat WHERE id=?", (b["kandidaat_id"],)).fetchone()
    assert (opv["positie"]) == 7  # lijst 2: 6 zetels, nr 7 is de eerste opvolger
    assert brieven.besluitsjabloon(con, bid) == "besluit_w1-3"
    did = brieven.maak(con, bid, "besluit_w1-3", 1, pdf=False)
    tekst = _tekst(con, did)
    assert "is overleden" in tekst and "W 1" in tekst and "{{" not in tekst
    assert "buiten beschouwing" not in tekst  # geen uitgesloten kandidaten: kop en tekstblok vervallen


def _tekst(con, did):
    data = con.execute("SELECT docx FROM document WHERE id=?", (did,)).fetchone()[0]
    d = Document(io.BytesIO(data))
    t = "\n".join(p.text for p in d.paragraphs)
    t += "\n".join(c.text for tb in d.tables for r in tb.rows for c in r.cells)
    return t


def test_brief_naar_correspondentieadres_niet_woonplaats(con):
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    bid = con.execute("SELECT id FROM benoeming WHERE kandidaat_id=?", (k(con, 4, 1)["id"],)).fetchone()[0]
    # lijst 4 nr 1 heeft adres in Juinen; zet een nieuw correspondentieadres elders
    con.execute("INSERT INTO adres (kandidaat_id, soort, regels, postcode, plaats, ingangsdatum, bron, op) VALUES "
                "(?, 'correspondentie', '[\"Nieuweweg 1\"]', '9300 AA', 'Elders', '2026-03-01', 'test', '')", (k(con, 4, 1)["id"],))
    did = brieven.maak(con, bid, "kennisgeving_benoemde", 1, pdf=False)
    t = _tekst(con, did)
    assert "Nieuweweg 1" in t and "9300 AA Elders" in t and "{{" not in t
    assert "Geachte mevrouw Terpstra" in t or "Geachte heer Terpstra" in t


def test_gemachtigde_en_geen_adres(con):
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    # lijst 2 nr 4 (buitenland) is niet gekozen; maak hem benoemd via een vacature-scenario is omslachtig:
    # test de adresfunctie direct.
    blok, zin, gem = brieven.adresblok_benoemde(con, k(con, 2, 4), "2026-03-23")
    assert gem and blok.startswith("M. Vreeswijk") and "Dorpsstraat 14" in blok and "Antwerpen" not in blok
    with pytest.raises(brieven.GeenAdres):
        brieven.adresblok_benoemde(con, k(con, 3, 2), "2026-03-23")


def test_benoemde_zonder_adres_geen_brief(con):
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    bid = con.execute("SELECT id FROM benoeming WHERE kandidaat_id=?", (k(con, 3, 2)["id"],)).fetchone()
    assert bid is not None  # lijst 3 nr 2 is gekozen en heeft geen adres
    with pytest.raises(brieven.GeenAdres):
        brieven.maak(con, bid[0], "kennisgeving_benoemde", 1, pdf=False)
    assert con.execute("SELECT COUNT(*) FROM document").fetchone()[0] == 0


def test_lijstuitputting_lijst5(con):
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    for row in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, row["id"], "aangenomen", "2026-03-26", 1)
        register.registreer_besluit_benoemde(con, row["id"], "toegelaten", "2026-03-26", 1)
    v1 = register.registreer_vertrek(con, k(con, 5, 1)["id"], "overlijden", "2026-05-01", 1)
    b = register.benoem_opvolger(con, v1, "2026-05-02", 1)
    register.registreer_besluit_benoemde(con, b, "aangenomen", "2026-05-05", 1)
    register.registreer_besluit_benoemde(con, b, "toegelaten", "2026-05-06", 1)
    v2 = register.registreer_vertrek(con, k(con, 5, 2)["id"], "ontslag", "2026-06-01", 1)
    opv, uit, melding = register.zoek_opvolger(con, v2)
    assert opv is None and "lijstuitputting" in melding
    with pytest.raises(register.RegisterFout):
        register.benoem_opvolger(con, v2, "2026-06-02", 1)


def test_oud_lid_kan_later_weer_opvolger_zijn(con):
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    for row in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, row["id"], "aangenomen", "2026-03-26", 1)
        register.registreer_besluit_benoemde(con, row["id"], "toegelaten", "2026-03-26", 1)
    v1 = register.registreer_vertrek(con, k(con, 2, 2)["id"], "ontslag", "2026-05-01", 1)
    register.benoem_opvolger(con, v1, "2026-05-02", 1)  # nr 7 benoemd -> vacature 1 vervuld
    v2 = register.registreer_vertrek(con, k(con, 2, 3)["id"], "ontslag", "2026-05-10", 1)
    opv, uit, _ = register.zoek_opvolger(con, v2)
    # nr 2 was lid; zijn plaats is vervuld, dus W 2 g geldt niet meer: hij is rang 2 en komt weer in aanmerking
    assert opv["positie"] == 2


def test_naam_corrigeren(con):
    pid, _ = importeer(con)
    k = con.execute("SELECT * FROM kandidaat WHERE periode_id=? ORDER BY id LIMIT 1", (pid,)).fetchone()
    oud = (k["voorletters"], k["achternaam"])
    with pytest.raises(register.RegisterFout):
        register.corrigeer_naam(con, k["id"], {"voorletters": "F.d.C.", "achternaam": k["achternaam"]}, "", 1)
    assert register.corrigeer_naam(con, k["id"], {"voorletters": "F.d.C.", "voornaam": k["voornaam"],
                                                   "tussenvoegsel": k["tussenvoegsel"], "achternaam": k["achternaam"]},
                                   "uittreksel BRP", 1) == 1
    k2 = con.execute("SELECT * FROM kandidaat WHERE id=?", (k["id"],)).fetchone()
    assert k2["voorletters"] == "F.d.C." and k2["positie"] == k["positie"]
    c = register.naamcorrecties(con, k["id"])
    assert c[0]["oud"]["voorletters"] == oud[0] and c[0]["bron"] == "uittreksel BRP"
    # de controle van de opgeslagen 520 gaat op lijst en positie, niet op naam
    assert register.controleer_opgeslagen_520(con, pid) == []
