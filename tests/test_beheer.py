"""Voorbeeldverkiezing, archiveren en vernietigen."""
import glob
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, db, register, voorbeeld  # noqa: E402


PAD = {}


@pytest.fixture
def con(tmp_path):
    PAD["db"] = str(tmp_path / "t.sqlite")
    c = db.connect(PAD["db"])
    db.init(c)
    c.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('a','A','x',1,'')")
    return c


def test_voorbeeld_laden(con):
    pid = voorbeeld.laad(con, 1, met_benoemingen=True)
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    from datetime import date, timedelta
    assert p["voorbeeld"] == 1 and p["verkiezing_id"] == "GR2026_Juinen"
    assert p["eerste_vergadering"] == (date.today() + timedelta(days=14)).isoformat()
    assert p["uitslag_datum"] == date.today().isoformat()
    assert con.execute("SELECT COUNT(*) FROM benoeming WHERE periode_id=?", (pid,)).fetchone()[0] == 23
    assert con.execute("SELECT korte_naam FROM csb").fetchone()[0] == voorbeeld.CSB_KORT
    bid = con.execute("SELECT b.id FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id WHERE k.achternaam='Brinkhorst'").fetchone()[0]
    assert brieven.context(con, bid)["kenmerk"].startswith("VOORBEELD-GR2026_Juinen")
    with pytest.raises(register.RegisterFout, match="al ingelezen"):
        voorbeeld.laad(con, 1)


def test_voorbeeld_bestanden_gelijk_aan_testdata():
    hier = os.path.dirname(os.path.dirname(__file__))
    for pad in glob.glob(os.path.join(hier, "testdata", "*.xml")):
        assert open(pad, "rb").read() == open(os.path.join(hier, "app", "voorbeeld", os.path.basename(pad)), "rb").read()


def test_vernietigen_alleen_na_archiveren_en_met_bevestiging(con):
    pid = voorbeeld.laad(con, 1)
    bid = con.execute("SELECT b.id FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id WHERE k.achternaam='Brinkhorst'").fetchone()[0]
    brieven.maak(con, bid, "kennisgeving_benoemde", 1, pdf=False)
    with pytest.raises(register.RegisterFout, match="Archiveer"):
        register.vernietig_periode(con, pid, "GR2026_Juinen", 1)
    register.archiveer(con, pid, True, 1)
    with pytest.raises(register.RegisterFout, match="verkiezingscode"):
        register.vernietig_periode(con, pid, "verkeerd", 1)
    t = register.vernietig_periode(con, pid, "GR2026_Juinen", 1)
    assert t["kandidaat"] == 39 and t["document"] == 1 and t["bestand"] == 5
    for tabel in ("periode", "lijst", "kandidaat", "adres", "benoeming", "vacature", "document", "bestand"):
        assert con.execute(f"SELECT COUNT(*) FROM {tabel}").fetchone()[0] == 0, tabel
    log = con.execute("SELECT * FROM logboek ORDER BY id").fetchall()
    assert [r["actie"] for r in log] == ["zittingsperiode vernietigd"]
    assert "Brinkhorst" not in log[0]["details"]
    # de gegevens zijn ook uit het databasebestand verdwenen (secure_delete + WAL leeg)
    con.close()
    for pad in glob.glob(PAD["db"] + "*"):
        inhoud = open(pad, "rb").read()
        assert b"Brinkhorst" not in inhoud and b"Vreeswijk" not in inhoud, pad
    # daarna kan het voorbeeld opnieuw worden geladen
    c2 = db.connect(PAD["db"])
    assert voorbeeld.laad(c2, 1) > 0
