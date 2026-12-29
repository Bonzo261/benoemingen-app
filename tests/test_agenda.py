"""Termijnen als agenda-afspraak (.ics)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import agenda, register  # noqa: E402
from tests.test_kern import con, importeer  # noqa: E402,F401


def test_ics_vorm():
    data = agenda.ics("x@y", "2026-04-02", "Jansen, P.: aannemen; laatste dag", "Regel 1\nRegel 2 " + "lang " * 30,
                      "https://zetelwacht.example/kandidaat/1").decode()
    regels = data.split("\r\n")
    assert regels[0] == "BEGIN:VCALENDAR" and data.endswith("END:VCALENDAR\r\n")
    assert "DTSTART;VALUE=DATE:20260402" in regels and "DTEND;VALUE=DATE:20260403" in regels
    assert "SUMMARY:Jansen\\, P.: aannemen\\; laatste dag" in regels
    assert "TRIGGER:-P1DT15H" in regels       # twee dagen eerder om 9:00
    assert all(len(r.encode()) <= 75 for r in regels)
    assert "\\nRegel 2" in data.replace("\r\n ", "")


def test_afspraken(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    b = con.execute("SELECT * FROM benoeming LIMIT 1").fetchone()
    a = agenda.afspraak(con, "benoeming", b["id"])
    assert a[0] == pid and a[1] == b["uiterste_datum"] and "aan te nemen" in a[2] and a[4] == f"/kandidaat/{b['kandidaat_id']}"
    con.execute("UPDATE benoeming SET status='aangenomen' WHERE id=?", (b["id"],))
    assert agenda.afspraak(con, "benoeming", b["id"]) is None      # termijn loopt niet meer
    assert agenda.afspraak(con, "onzin", 1) is None
