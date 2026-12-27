"""Samenstelling, tijdlijn per zetel en dezelfde persoon bij een ander orgaan."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import meldingen, overzicht, register  # noqa: E402
from tests.test_kern import con, importeer, k  # noqa: E402,F401


def _alles_toelaten(con, datum):  # noqa: F811
    for row in con.execute("SELECT id FROM benoeming WHERE status='open'").fetchall():
        register.registreer_besluit_benoemde(con, row["id"], "aangenomen", datum, 1)
        register.registreer_besluit_benoemde(con, row["id"], "toegelaten", datum, 1)


def test_tijdlijn_en_samenstelling(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    # zetel van lijst 1 nr 3: niet aangenomen -> nr 10 benoemd
    b3 = con.execute("SELECT id FROM benoeming WHERE kandidaat_id=?", (k(con, 1, 3)["id"],)).fetchone()["id"]
    register.registreer_besluit_benoemde(con, b3, "niet_aangenomen", "2026-03-25", 1)
    va = con.execute("SELECT * FROM vacature ORDER BY id DESC LIMIT 1").fetchone()
    register.benoem_opvolger(con, va["id"], "2026-03-25", 1)
    _alles_toelaten(con, "2026-03-30")
    # nr 10 neemt later ontslag; tijdelijk ontslag voor lijst 2 nr 1
    vb = register.registreer_vertrek(con, k(con, 1, 10)["id"], "ontslag", "2026-06-01", 1)
    register.benoem_opvolger(con, vb, "2026-06-02", 1)
    vt = register.verleen_tijdelijk_ontslag(con, k(con, 2, 1)["id"], "ziekte", "2026-09-01", "2026-09-02", 1)
    register.benoem_opvolger(con, vt, "2026-09-03", 1)
    _alles_toelaten(con, "2026-09-10")

    zetels = overzicht.tijdlijnen(con, pid)
    assert len(zetels) == 23
    z3 = next(z for z in zetels if z["gebeurtenissen"][0]["kandidaat_id"] == k(con, 1, 3)["id"])
    teksten = [g["tekst"] for g in z3["gebeurtenissen"]]
    assert "niet aangenomen" in teksten[0] and register._naam(k(con, 1, 10)) in teksten[1]
    assert any("heeft ontslag genomen" in t for t in teksten)
    # bij de nieuwe plaats komt nr 3 weer in aanmerking (andere vacature, W 2 onder d)
    assert z3["nu"]["id"] == k(con, 1, 3)["id"] and z3["wisselingen"] == 2
    zt = next(z for z in zetels if z["gebeurtenissen"][0]["kandidaat_id"] == k(con, 2, 1)["id"])
    soorten = [g["soort"] for g in zt["gebeurtenissen"]]
    assert "tijdelijk" in soorten and "vervanger" in soorten
    # elke vacature komt precies één keer voor
    alle_links = [g["link"] for z in zetels for g in z["gebeurtenissen"] if g["link"].startswith("/vacature/") and g["soort"] == "open"]
    assert len(alle_links) == len(set(alle_links))

    rijen = {r["l"]["nr"]: r for r in overzicht.samenstelling(con, pid)}
    assert rijen[1]["zetels_nu"] == rijen[1]["zetels_uitslag"]
    # volgende bij een nieuwe plaats: nr 10 vertrok, maar zijn plaats is vervuld, dus hij komt weer in aanmerking (W 2 onder g)
    assert rijen[1]["volgende"][0]["positie"] == 10
    assert len(rijen[1]["leden"]) == rijen[1]["zetels_uitslag"]


def test_zelfde_persoon_bij_ander_orgaan(con):  # noqa: F811
    pid, _ = importeer(con)
    con.execute("INSERT INTO orgaan (csb_id, naam, soort, adres, aangemaakt) VALUES (1,'provinciale staten van Fictief','PS','','')")
    con.execute("INSERT INTO periode (orgaan_id, verkiezing_id, verkiezing_naam, categorie, verkiezingsdatum, zetels, status, aangemaakt) "
                "SELECT 2, 'PS2027_Fictief', 'PS 2027', 'PS', verkiezingsdatum, 39, 'actief', aangemaakt FROM periode WHERE id=?", (pid,))
    pid2 = con.execute("SELECT max(id) FROM periode").fetchone()[0]
    con.execute("INSERT INTO lijst (periode_id, nr, naam) VALUES (?, 1, 'Partij')", (pid2,))
    lid = con.execute("SELECT max(id) FROM lijst").fetchone()[0]
    a = k(con, 1, 1)
    con.execute("INSERT INTO kandidaat (periode_id, lijst_id, positie, voorletters, tussenvoegsel, achternaam, geboortedatum, status) "
                "VALUES (?,?,?,?,?,?,?, 'lid')", (pid2, lid, 1, a["voorletters"], a["tussenvoegsel"], a["achternaam"], a["geboortedatum"]))
    andere = overzicht.andere_organen(con, a, {"is_appbeheerder": 1, "id": 1})
    assert andere and andere[0]["orgaan"] == "provinciale staten van Fictief" and andere[0]["kandidaat_id"]
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    organen = con.execute("SELECT o.*, c.korte_naam AS csb_naam FROM orgaan o JOIN csb c ON c.id=o.csb_id WHERE o.id=1").fetchall()
    m = meldingen.meldingen(con, {"is_appbeheerder": 1, "id": 1}, organen)
    assert any(x["soort"] == "elders" and "provinciale staten van Fictief" in x["tekst"] for x in m)


def test_geschiedenis_en_restzetels(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    _alles_toelaten(con, "2026-03-30")
    kid = k(con, 1, 1)["id"]
    vb = register.registreer_vertrek(con, kid, "wethouder", "2026-05-01", 1, "aanstelling als wethouder")
    register.benoem_opvolger(con, vb, "2026-05-02", 1)
    g = overzicht.geschiedenis(con, pid)
    teksten = [e["tekst"] for e in g[kid]]
    assert teksten == ["benoemd na de uitslag", "toegelaten", "ontslag: benoemd tot wethouder"]
    assert g[kid][-1]["toelichting"] == "aanstelling als wethouder"
    assert any(e["tekst"] == "benoemd in opengevallen plaats" for v in g.values() for e in v)
    r = overzicht.restzetels(con, pid)
    p = con.execute("SELECT zetels FROM periode WHERE id=?", (pid,)).fetchone()["zetels"]
    lijsten = con.execute("SELECT * FROM lijst WHERE periode_id=?", (pid,)).fetchall()
    tot = sum(l["stemmen"] for l in lijsten)
    vol = sum(l["stemmen"] * p // tot for l in lijsten)
    assert sum(r.values()) == p - vol and all(v >= 0 for v in r.values())
