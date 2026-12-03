"""Algemeen logboek, inlogregels, bewaartermijn en technische log."""
import logging
import os
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import db, logboek  # noqa: E402


@pytest.fixture
def con(tmp_path):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    c.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('a','A','x',1,'')")
    c.execute("INSERT INTO csb (naam, korte_naam, voorzitter, adres, plaats, aangemaakt) VALUES ('C','C','V','a','b','')")
    c.execute("INSERT INTO orgaan (csb_id, naam, soort, adres, aangemaakt) VALUES (1,'raad','GR','x','')")
    c.execute("INSERT INTO periode (orgaan_id, verkiezing_id, verkiezing_naam, categorie, verkiezingsdatum, zetels, drempel_pct, "
              "aangemaakt) VALUES (1,'GR2026_Test','Test','GR','2026-03-18',23,50,'')")
    return c


def regel(con, op, actie, periode=None, gebruiker=1, details=""):
    con.execute("INSERT INTO logboek (gebruiker_id, periode_id, actie, details, op) VALUES (?,?,?,?,?)",
                (gebruiker, periode, actie, details, op))


def test_min_maanden():
    assert logboek._min_maanden(date(2026, 12, 1), 12) == date(2025, 12, 1)
    assert logboek._min_maanden(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert logboek._min_maanden(date(2028, 3, 30), 1) == date(2028, 2, 29)
    assert logboek._min_maanden(date(2026, 1, 15), 13) == date(2024, 12, 15)


def test_opruimen_laat_zittingsperioden_staan(con):
    regel(con, "2025-06-01 10:00:00", "ingelogd")
    regel(con, "2025-06-01 10:00:00", "inloggen mislukt", gebruiker=None)
    regel(con, "2026-11-01 10:00:00", "ingelogd")
    regel(con, "2020-01-01 10:00:00", "CSB aangemaakt")
    regel(con, "2020-01-01 10:00:00", "benoemd", periode=1)
    weg = logboek.opruimen(con, date(2026, 12, 1))       # standaard: inloggen 12 maanden, overig altijd
    assert weg == {"inlog": 2, "algemeen": 0}
    acties = [r["actie"] for r in con.execute("SELECT actie FROM logboek ORDER BY id")]
    assert acties == ["ingelogd", "CSB aangemaakt", "benoemd", "logboek opgeruimd"]
    db.zet_instelling(con, "log_algemeen_maanden", 24)
    weg = logboek.opruimen(con, date(2026, 12, 1))
    assert weg == {"inlog": 0, "algemeen": 1}
    assert con.execute("SELECT COUNT(*) FROM logboek WHERE periode_id=1").fetchone()[0] == 1
    db.zet_instelling(con, "log_inlog_maanden", 0)          # 0 = altijd bewaren
    regel(con, "2001-01-01 00:00:00", "uitgelogd")
    assert logboek.opruimen(con, date(2026, 12, 1))["inlog"] == 0


def test_zoeken_en_csv(con):
    regel(con, "2026-11-30 09:00:00", "ingelogd", details='{"ip": "10.0.0.1"}')
    regel(con, "2026-11-30 09:05:00", "inloggen mislukt", gebruiker=None, details='{"gebruikersnaam": "jan"}')
    regel(con, "2026-11-30 10:00:00", "benoemd", periode=1, details='{"kandidaat": "Visser"}')
    regel(con, "2026-12-01 08:00:00", "CSB aangemaakt")
    assert logboek.zoek(con, {"soort": "inloggen"})[1] == 2
    assert logboek.zoek(con, {"soort": "periode"})[1] == 1
    assert logboek.zoek(con, {"soort": "algemeen"})[1] == 1
    assert logboek.zoek(con, {"q": "Visser"})[0][0]["verkiezing_id"] == "GR2026_Test"
    assert logboek.zoek(con, {"tot": "2026-11-30"})[1] == 3
    assert logboek.zoek(con, {"van": "2026-12-01"})[1] == 1
    data = logboek.csv_export(con, {"soort": "inloggen"}).decode("utf-8-sig").splitlines()
    assert data[0] == "id;wanneer;gebruiker;zittingsperiode;actie;details" and len(data) == 3


def test_technische_log_zonder_details(con, caplog):
    with caplog.at_level(logging.INFO, logger="zetelwacht"):
        db.log(con, 1, 1, "adres vastgelegd", {"kandidaat": "Jansen", "adres": "Dorpsstraat 1"})
        db.log(con, None, None, "inloggen mislukt", {"gebruikersnaam": "jan"})
    tekst = caplog.text
    assert "adres vastgelegd (gebruiker 1, periode 1)" in tekst
    assert "Jansen" not in tekst and "Dorpsstraat" not in tekst and "jan" not in tekst.replace("logboek", "")
    assert any(r.levelno == logging.WARNING and "inloggen mislukt" in r.getMessage() for r in caplog.records)


def test_mislukt_recent(con):
    db.log(con, None, None, "inloggen mislukt", {})
    db.log(con, None, None, "inloggen geblokkeerd", {})
    regel(con, "2001-01-01 00:00:00", "inloggen mislukt", gebruiker=None)
    assert logboek.mislukt_recent(con) == 2


def test_mislukte_pogingen_uit_het_logboek(con):
    from datetime import datetime, timedelta

    def geleden(minuten):
        return (datetime.now() - timedelta(minutes=minuten)).replace(microsecond=0).isoformat(sep=" ")

    for m in (20, 10, 8, 6):
        regel(con, geleden(m), "inloggen mislukt", gebruiker=None, details='{"gebruikersnaam": "a", "ip": "1.2.3.4"}')
    regel(con, geleden(5), "inloggen mislukt", gebruiker=None, details='{"gebruikersnaam": "b"}')
    assert logboek.mislukte_pogingen(con, "a") == 3  # die van 20 minuten geleden telt niet meer
    assert logboek.mislukte_pogingen(con, "b") == 1
    assert logboek.mislukte_pogingen(con, "onbekend") == 0
    regel(con, geleden(7), "ingelogd")  # geslaagde inlog van 'a' zet de teller terug
    assert logboek.mislukte_pogingen(con, "a") == 1
