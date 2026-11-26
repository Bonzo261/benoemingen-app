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
