"""Meldingen op het dashboard."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import db, meldingen, register, termijnen  # noqa: E402
from tests.test_kern import con, importeer, k  # noqa: E402,F401


def alle(con, vandaag):  # noqa: F811
    g = {"is_appbeheerder": 1, "id": 1}
    organen = con.execute("SELECT o.*, c.korte_naam AS csb_naam FROM orgaan o JOIN csb c ON c.id=o.csb_id").fetchall()
    return meldingen.meldingen(con, g, organen, vandaag)


def test_termijnen_in_meldingen(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)  # aannemen uiterlijk 2 april
    m = alle(con, date(2026, 3, 31))
    assert any(x["niveau"] == "binnenkort" and x["soort"] == "aannemen" for x in m)
    assert not any(x["niveau"] == "verlopen" for x in m)
    m = alle(con, date(2026, 4, 3))
    verlopen = [x for x in m if x["niveau"] == "verlopen"]
    assert verlopen and all(x["link"].startswith("/kandidaat/") for x in verlopen)

    con.execute("UPDATE benoeming SET status='aangenomen'")
    for b in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, b[0], "toegelaten", "2026-03-26", 1)
    assert not [x for x in alle(con, date(2026, 4, 3)) if x["soort"] in ("aannemen", "toelating")]

    lid = k(con, 1, 1)
    vid = register.registreer_vertrek(con, lid["id"], "ontslag", "2026-12-14", 1)  # 14 dagen: 28 dec (na kerst)
    vac = con.execute("SELECT * FROM vacature WHERE id=?", (vid,)).fetchone()
    assert register.termijn_csb(con, vac)[0] == "2026-12-28"
    m = alle(con, date(2026, 12, 15))
    assert any(x["soort"] == "benoemen" and x["niveau"] == "te_doen" and "28-12-2026" in x["tekst"] for x in m)
    assert any(x["soort"] == "benoemen" and x["niveau"] == "verlopen" for x in alle(con, date(2026, 12, 29)))
    # volgorde: verlopen eerst
    m = alle(con, date(2026, 12, 29))
    assert m[0]["niveau"] == "verlopen"


def test_beheermeldingen(con):  # noqa: F811
    importeer(con)
    db.zet_instelling(con, "backup_laatste_fout", "26-11-2026 02:30: schijf vol")
    termijnen.controleer_online(con, ophalen=lambda: "<html>geen lijst</html>")
    soorten = {x["soort"] for x in alle(con, date(2026, 11, 26)) if x["niveau"] == "beheer"}
    assert {"backup", "feestdagen"} <= soorten
    g = {"is_appbeheerder": 0, "id": 2}
    assert not [x for x in meldingen.meldingen(con, g, [], date(2026, 11, 26)) if x["niveau"] == "beheer"]


def test_mededeling_w7(con):  # noqa: F811
    from app import brieven
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    con.execute("UPDATE benoeming SET status='aangenomen'")
    for b in con.execute("SELECT id FROM benoeming").fetchall():
        register.registreer_besluit_benoemde(con, b[0], "toegelaten", "2026-03-26", 1)
    # benoemingen na de uitslag vallen niet onder W 7
    assert not [x for x in alle(con, date(2026, 4, 1)) if x["soort"] == "w7"]
    with __import__("pytest").raises(register.RegisterFout):
        register.leg_mededeling_vast(con, con.execute("SELECT id FROM benoeming LIMIT 1").fetchone()[0], "2026-04-01", "", "", 1)
    vid = register.registreer_vertrek(con, k(con, 1, 1)["id"], "ontslag", "2026-06-01", 1)
    bid = register.benoem_opvolger(con, vid, "2026-06-03", 1)
    m = [x for x in alle(con, date(2026, 6, 4)) if x["soort"] == "w7"]
    assert m and "mededeling in het blad en afschrift aan het orgaan" in m[0]["tekst"]
    did = brieven.maak(con, bid, "mededeling_w7", 1, pdf=False)
    from tests.test_kern import _tekst
    t = _tekst(con, did)
    assert "is benoemd tot lid van" in t and "heeft ontslag genomen" in t and "W 7, eerste lid" in t and "{{" not in t
    register.leg_mededeling_vast(con, bid, "2026-06-04", "Gemeenteblad 2026, nr. 1234", "", 1)
    m = [x for x in alle(con, date(2026, 6, 5)) if x["soort"] == "w7"]
    assert m and "afschrift aan het orgaan" in m[0]["tekst"] and "mededeling in het blad" not in m[0]["tekst"]
    register.leg_mededeling_vast(con, bid, "2026-06-04", "Gemeenteblad 2026, nr. 1234", "2026-06-04", 1)
    assert not [x for x in alle(con, date(2026, 6, 5)) if x["soort"] == "w7"]
