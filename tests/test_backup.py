"""Back-up en herstel."""
import io
import json
import os
import sys
import zipfile
from datetime import datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import backup, db, versie  # noqa: E402
from tests.test_kern import con, importeer  # noqa: E402,F401


@pytest.fixture
def map_(tmp_path, monkeypatch):
    m = tmp_path / "backups"
    monkeypatch.setenv("BENOEMINGEN_BACKUP_MAP", str(m))
    return m


def test_maken_en_terugzetten(con, map_):  # noqa: F811
    importeer(con)
    pad = backup.maak(con, "handmatig", gebruiker_id=1)
    assert os.path.basename(pad).endswith("-handmatig.zip") and oct(os.stat(pad).st_mode)[-3:] == "600"
    with zipfile.ZipFile(pad) as z:
        m = json.loads(z.read("manifest.json"))
    assert m["tellingen"]["periode"] == 1 and m["schema_versie"] == db.SCHEMA_VERSIE and m["app_versie"].startswith(versie.VERSIE)
    # gegevens wijzigen, daarna terugzetten
    con.execute("DELETE FROM document")
    con.execute("UPDATE csb SET korte_naam='GEWIJZIGD'")
    con.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES ('nieuw','N','x',0,'')")
    m = backup.herstel(con, open(pad, "rb").read(), gebruiker_id=1)
    assert con.execute("SELECT korte_naam FROM csb").fetchone()[0] == "CSB Juinen"
    assert con.execute("SELECT COUNT(*) FROM gebruiker WHERE gebruikersnaam='nieuw'").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM periode").fetchone()[0] == 1
    assert m["veiligheidsbackup"].endswith("-voor-herstel.zip")  # onversleutelde bron: onversleutelde kopie
    # de veiligheidsback-up bevat de gewijzigde stand
    veilig = backup.lees(open(os.path.join(map_, m["veiligheidsbackup"]), "rb").read())[0]
    assert veilig["tellingen"]["gebruiker"] == 2
    assert con.execute("SELECT actie FROM logboek ORDER BY id DESC").fetchone()[0] == "back-up teruggezet"


def test_versleuteld(con, map_):  # noqa: F811
    pad = backup.maak(con, "handmatig", "een-lang-wachtwoord")
    data = open(pad, "rb").read()
    assert pad.endswith(".bcsb") and data.startswith(backup.KOP) and b"manifest" not in data
    with pytest.raises(backup.BackupFout, match="versleuteld"):
        backup.lees(data)
    with pytest.raises(backup.BackupFout, match="wachtwoord klopt niet"):
        backup.lees(data, "verkeerd-wachtwoord")
    assert backup.lees(data, "een-lang-wachtwoord")[0]["versleuteld"] is True


def test_weigert_vreemd_beschadigd_nieuwer_en_zonder_beheerder(con, map_):  # noqa: F811
    with pytest.raises(backup.BackupFout, match="geen back-up"):
        backup.lees(b"PK\x03\x04 rommel")
    pad = backup.maak(con)
    zin = zipfile.ZipFile(pad)
    m, inhoud = json.loads(zin.read("manifest.json")), zin.read("benoemingen.sqlite")

    def zip_met(manifest, data):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("manifest.json", json.dumps(manifest))
            z.writestr("benoemingen.sqlite", data)
        return buf.getvalue()

    with pytest.raises(backup.BackupFout, match="controlesom"):
        backup.lees(zip_met(m, inhoud[:-10] + b"x" * 10))
    with pytest.raises(backup.BackupFout, match="nieuwere versie"):
        backup.lees(zip_met({**m, "schema_versie": db.SCHEMA_VERSIE + 1}, inhoud))
    con.execute("UPDATE gebruiker SET is_appbeheerder=0")
    pad2 = backup.maak(con)
    with pytest.raises(backup.BackupFout, match="appbeheerder"):
        backup.lees(open(pad2, "rb").read())


def test_automatisch_en_opruimen(con, map_):  # noqa: F811
    backup.bewaar_instellingen(con, True, "02:30", "10", 1)
    nu = datetime(2026, 11, 25, 2, 0)
    assert backup.is_aan_de_beurt(con, nu)  # nog nooit gemaakt
    backup.maak(con, "handmatig")
    for dag in (25, 26, 27, 28):
        moment = datetime(2026, 11, dag, 3, 0)
        pad = backup.automatisch(con, moment)
        assert pad is not None
        assert backup.automatisch(con, moment.replace(hour=4)) is None  # dezelfde dag niet nog eens
        # bestandsnamen bevatten de echte tijd; geef deze automatische back-up de testdatum
        os.rename(pad, os.path.join(map_, f"benoemingen-backup-202611{dag}-030000-automatisch.zip"))
    soorten = [b["soort"] for b in backup.lijst()]
    assert soorten.count("automatisch") == 4 and "handmatig" in soorten
    backup.ruim_op(2)
    assert [b["soort"] for b in backup.lijst()].count("automatisch") == 2
    with pytest.raises(backup.BackupFout):
        backup.bewaar_instellingen(con, True, "25:00", "2", 1)
    backup.bewaar_instellingen(con, False, "02:30", "2", 1)
    assert backup.automatisch(con, datetime(2026, 12, 1, 3, 0)) is None


def test_opdrachtregel(con, map_, capsys, monkeypatch):  # noqa: F811
    monkeypatch.setattr(db, "DB_PATH", con.execute("PRAGMA database_list").fetchone()[2])
    assert backup._cli(["maak"]) == 0
    pad = capsys.readouterr().out.strip()
    assert os.path.isfile(pad) and pad.endswith("-opdrachtregel.zip")
    assert backup._cli(["lijst"]) == 0 and "opdrachtregel" in capsys.readouterr().out
    assert backup._cli(["herstel", pad]) == 2
    assert backup._cli(["herstel", pad, "--ja"]) == 0 and "Teruggezet" in capsys.readouterr().out
    with pytest.raises(backup.BackupFout):
        backup.pad_van("../../etc/passwd")


def test_wijzigingen_en_versie():
    w = versie.wijzigingen()
    assert w[0]["versie"] == versie.VERSIE and w[0]["punten"]
    assert [x["versie"] for x in w] == sorted((x["versie"] for x in w), key=lambda v: tuple(map(int, v.split("."))), reverse=True)


def test_veiligheidsbackup_versleuteld_bij_versleutelde_bron(con, map_):  # noqa: F811
    pad = backup.maak(con, "handmatig", "een-lang-wachtwoord")
    m = backup.herstel(con, open(pad, "rb").read(), "een-lang-wachtwoord")
    assert m["veiligheidsbackup"].endswith("-voor-herstel.bcsb")


def test_planner_draait_in_eigen_thread(con, map_, monkeypatch):  # noqa: F811
    import asyncio
    monkeypatch.setattr(db, "DB_PATH", con.execute("PRAGMA database_list").fetchone()[2])

    async def een_ronde():
        taak = asyncio.create_task(backup.planner(interval=3600))
        for _ in range(50):
            await asyncio.sleep(0.05)
            if backup.lijst():
                break
        taak.cancel()

    asyncio.run(een_ronde())
    assert [b["soort"] for b in backup.lijst()] == ["automatisch"]


def test_twee_backups_in_dezelfde_seconde(con, map_):  # noqa: F811
    a, b = backup.maak(con), backup.maak(con)
    assert a != b and os.path.isfile(a) and os.path.isfile(b)
