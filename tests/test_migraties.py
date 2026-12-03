"""Een database van elke eerdere schemaversie moet bij het starten op het huidige schema uitkomen.

De bestanden in tests/schemas/ zijn lege databases zoals oudere versies van app/db.py ze maakten. Voeg er bij elke
nieuwe SCHEMA_VERSIE één bij (de lege database van de vorige versie), zodat ook die stap getest blijft.
"""
import glob
import os
import sqlite3
import sys
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import db  # noqa: E402

SCHEMAS = sorted(glob.glob(os.path.join(os.path.dirname(__file__), "schemas", "schema_v*.sql")))


def _verbind(sql: str = "") -> sqlite3.Connection:
    con = sqlite3.connect(":memory:", isolation_level=None)
    con.row_factory = sqlite3.Row
    if sql:
        con.executescript(sql)
    return con


def _vorm(con) -> dict:
    """Tabellen met hun kolommen (naam, type, niet-leeg, standaard) en unieke sleutels, en de namen van de indexen."""
    tabellen = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    vorm = {}
    for t in tabellen:
        kolommen = {(r["name"], r["type"].upper(), r["notnull"], r["dflt_value"]) for r in con.execute(f"PRAGMA table_info({t})")}
        uniek = {tuple(r["name"] for r in con.execute(f"PRAGMA index_info('{i['name']}')"))
                 for i in con.execute(f"PRAGMA index_list({t})") if i["unique"]}
        vorm[t] = (kolommen, uniek)
    vorm["_indexen"] = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='index' AND sql IS NOT NULL")}
    return vorm


def test_er_zijn_oude_schemas():
    assert len(SCHEMAS) >= 6


@pytest.mark.parametrize("pad", SCHEMAS, ids=[os.path.basename(p) for p in SCHEMAS])
def test_opwaarderen_naar_huidig_schema(pad):
    nieuw = _verbind()
    db.init(nieuw)
    con = _verbind(open(pad, encoding="utf-8").read())
    oud = con.execute("PRAGMA user_version").fetchone()[0]
    assert oud < db.SCHEMA_VERSIE
    db.init(con)
    assert con.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSIE
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    assert _vorm(con) == _vorm(nieuw)
    db.init(con)  # nog een keer starten verandert niets
    assert _vorm(con) == _vorm(nieuw)


def test_w7_meldingen_vanaf_bij_bestaande_installatie():
    pad = [p for p in SCHEMAS if p.endswith("schema_v12.sql")][0]
    con = _verbind(open(pad, encoding="utf-8").read())
    db.init(con)
    assert db.instelling(con, "w7_meldingen_vanaf") == date.today().isoformat()


def test_w7_meldingen_vanaf_bij_nieuwe_installatie():
    con = _verbind()
    db.init(con)
    assert db.instelling(con, "w7_meldingen_vanaf") == "0000-00-00"
