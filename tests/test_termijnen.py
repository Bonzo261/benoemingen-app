"""Termijnen volgens de Algemene termijnenwet, feestdagen en de online controle."""
import os
import sys
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import db, termijnen  # noqa: E402
from tests.test_kern import con  # noqa: E402,F401

PAGINA = """<html><body><p>De termijn wordt verlengd als deze eindigt op 1 van de volgende dagen:</p>
<ul><li>nieuwjaarsdag;</li><li>Goede Vrijdag;</li><li>tweede paasdag;</li><li>Koningsdag;</li>
<li>Bevrijdingsdag;</li><li>Hemelvaartsdag;</li><li>tweede pinksterdag;</li><li>eerste en tweede kerstdag.</li></ul>
<ul><li>Menu</li></ul></body></html>"""


def test_feestdagen_berekend():
    assert termijnen._pasen(2026) == date(2026, 4, 5) and termijnen._pasen(2027) == date(2027, 3, 28)
    f = termijnen.wettelijke_feestdagen(2026)
    assert f[date(2026, 4, 3)] == "Goede Vrijdag" and f[date(2026, 5, 14)] == "Hemelvaartsdag"
    assert f[date(2026, 5, 25)] == "Tweede Pinksterdag" and f[date(2026, 5, 5)] == "Bevrijdingsdag"
    assert date(2025, 4, 26) in termijnen.wettelijke_feestdagen(2025)  # 27 april 2025 was een zondag


def test_einde_volgens_atw():
    assert termijnen.einde("2026-03-23", 10) == ("2026-04-02", "")  # donderdag, geen verlenging
    e, u = termijnen.einde("2026-09-03", 10)  # eindigt op zondag 13 september
    assert e == "2026-09-14" and "zondag" in u and "artikel 1" in u
    e, u = termijnen.einde("2026-12-21", 4)  # vrijdag 25 december
    assert e == "2026-12-28" and "Eerste Kerstdag" in u
    # artikel 2: drie dagen vanaf donderdag voor Pasen; anders maar één gewone dag in de termijn
    e, u = termijnen.einde("2026-04-02", 3)
    assert e == "2026-04-08" and "artikel 2" in u
    assert termijnen.einde("2026-01-01", 112) == ("2026-04-23", "")  # meer dan 90 dagen: geen Atw


def test_extra_dag(con):  # noqa: F811
    assert termijnen.einde("2026-06-01", 10, con)[0] == "2026-06-11"
    termijnen.voeg_extra_toe(con, "2026-06-11", "Gelijkgestelde dag", 1)
    e, u = termijnen.einde("2026-06-01", 10, con)
    assert e == "2026-06-12" and "Gelijkgestelde dag" in u
    termijnen.verwijder_extra(con, "2026-06-11", 1)
    assert termijnen.einde("2026-06-01", 10, con)[0] == "2026-06-11"


def test_online_vergelijken_en_controleren(con):  # noqa: F811
    assert termijnen.vergelijk(PAGINA)["status"] == "gelijk"
    afw = termijnen.vergelijk(PAGINA.replace("<li>Hemelvaartsdag;</li>", "<li>Hemelvaartsdag;</li><li>Dag van de Arbeid;</li>"))
    assert afw["status"] == "afwijkend" and afw["nieuw"] == ["dag van de arbeid"]
    assert termijnen.vergelijk(PAGINA.replace("<li>Goede Vrijdag;</li>", ""))["weg"] == ["goede vrijdag"]
    assert termijnen.vergelijk("<html>andere pagina</html>")["status"] == "onbekend"

    assert termijnen.is_aan_de_beurt(con)
    u = termijnen.controleer_online(con, ophalen=lambda: PAGINA)
    assert u["status"] == "gelijk" and termijnen.laatste_controle(con)["status"] == "gelijk"
    assert not termijnen.is_aan_de_beurt(con)
    assert termijnen.is_aan_de_beurt(con, datetime.now().replace(year=datetime.now().year + 1))

    def kapot():
        raise OSError("geen netwerk")
    u = termijnen.controleer_online(con, ophalen=kapot)
    assert u["status"] == "fout" and "niet gelukt" in u["tekst"]
    os.environ["BENOEMINGEN_FEESTDAGEN_ONLINE"] = "0"
    try:
        assert not termijnen.is_aan_de_beurt(con)
    finally:
        del os.environ["BENOEMINGEN_FEESTDAGEN_ONLINE"]


def test_migratie_verlengt_open_benoemingen(con):  # noqa: F811
    from tests.test_kern import importeer
    from app import register
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-09-03", 1)
    b = con.execute("SELECT id FROM benoeming LIMIT 1").fetchone()
    con.execute("UPDATE benoeming SET uiterste_datum='2026-09-13' WHERE id=?", (b["id"],))  # zoals vóór 1.12.0
    con.execute("PRAGMA user_version = 11")
    db.init(con)
    assert con.execute("SELECT uiterste_datum FROM benoeming WHERE id=?", (b["id"],)).fetchone()[0] == "2026-09-14"
