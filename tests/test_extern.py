"""Back-ups naar externe opslag (rclone nagebootst met een map)."""
import configparser
import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import backup, db, extern  # noqa: E402
from tests.test_kern import con  # noqa: E402,F401


@pytest.fixture
def wolk(tmp_path, monkeypatch, con):  # noqa: F811
    """Nagebootste rclone: 'backup:pad' is een map op schijf."""
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path / "data"))
    os.makedirs(db.DATA_DIR, exist_ok=True)
    monkeypatch.setenv("BENOEMINGEN_BACKUP_MAP", str(tmp_path / "backups"))
    buiten = tmp_path / "buiten"
    aanroepen = []

    def pad(x):
        return str(buiten / x.split(":", 1)[1]) if x.startswith("backup:") else x

    def nep(args, timeout=900):
        aanroepen.append(args)
        if args[0] == "obscure":
            return "VERHULD-" + args[1][::-1] + "\n"
        if args[0] == "mkdir":
            os.makedirs(pad(args[1]), exist_ok=True)
            return ""
        if args[0] == "copyto":
            os.makedirs(os.path.dirname(pad(args[2])), exist_ok=True)
            with open(pad(args[1]), "rb") as a, open(pad(args[2]), "wb") as b:
                b.write(a.read())
            return ""
        if args[0] == "lsf":
            m = pad(args[-1])
            if not os.path.isdir(m):
                return ""
            return "".join(f"{n}|{os.path.getsize(os.path.join(m, n))}|2026-11-25 10:00:00\n" if "--format" in args else f"{n}\n"
                           for n in sorted(os.listdir(m)))
        if args[0] == "deletefile":
            os.remove(pad(args[1]))
            return ""
        raise AssertionError(args)

    monkeypatch.setattr(extern, "RCLONE", nep)
    return {"buiten": buiten, "aanroepen": aanroepen}


def test_instellen_stack_en_testen(con, wolk):  # noqa: F811
    oms = extern.bewaar(con, "stack", {"stack_naam": "gemeentejuinen", "gebruiker": "csb", "wachtwoord": "geheim"},
                        "csb/backups", True, 1)
    assert "gemeentejuinen.stackstorage.com" in oms
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(extern.conf_pad())
    s = cp["backup"]
    assert s["type"] == "webdav" and s["vendor"] == "owncloud" and s["pass"] == "VERHULD-" + "geheim"[::-1]
    assert oct(os.stat(extern.conf_pad()).st_mode)[-3:] == "600"
    assert "geheim" not in open(extern.conf_pad()).read()
    assert "werkt" in extern.test(con)
    assert os.listdir(wolk["buiten"] / "csb" / "backups") == []  # testbestand weer weg
    assert db.instelling(con, "extern_soort") == "stack"
    # wachtwoorden staan niet in de database
    assert "geheim" not in str(con.execute("SELECT * FROM instelling").fetchall())


@pytest.mark.parametrize("soort,velden,type_", [
    ("webdav", {"url": "https://cloud.example.nl/dav/", "vendor": "nextcloud", "gebruiker": "a", "wachtwoord": "b"}, "webdav"),
    ("s3", {"provider": "Wasabi", "bucket": "bk", "access_key": "AK", "secret_key": "SK", "endpoint": "https://s3.wasabisys.com"}, "s3"),
    ("sftp", {"host": "backup.example.nl", "gebruiker": "a", "wachtwoord": "b"}, "sftp"),
    ("drive", {"token": '{"access_token":"x","refresh_token":"y"}'}, "drive"),
    ("dropbox", {"token": '{"access_token":"x"}'}, "dropbox"),
    ("onedrive", {"config": "[mijn]\ntype = onedrive\ntoken = {}\ndrive_id = abc\ndrive_type = business\n"}, "onedrive"),
])
def test_soorten(con, wolk, soort, velden, type_):  # noqa: F811
    extern.bewaar(con, soort, velden, "", True, 1)
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(extern.conf_pad())
    assert cp["backup"]["type"] == type_
    if soort == "s3":
        assert extern._remote_pad(con, "x") == "backup:bk/benoemingen-backups/x"


@pytest.mark.parametrize("soort,velden,fout", [
    ("stack", {"stack_naam": "x"}, "verplichte"),
    ("webdav", {"url": "http://onveilig", "gebruiker": "a", "wachtwoord": "b"}, "https"),
    ("drive", {"token": "geen json"}, "JSON"),
    ("rclone", {"config": "type = s3"}, "configuratie"),
    ("onbekend", {}, "Kies"),
])
def test_foute_invoer(con, wolk, soort, velden, fout):  # noqa: F811
    with pytest.raises(extern.ExternFout, match=fout):
        extern.bewaar(con, soort, velden, "", True, 1)


def test_alleen_versleuteld_naar_buiten_en_ophalen(con, wolk):  # noqa: F811
    extern.bewaar(con, "sftp", {"host": "h", "gebruiker": "a", "wachtwoord": "b"}, "", True, 1)
    open_ = backup.maak(con)
    with pytest.raises(extern.ExternFout, match="versleutelde"):
        extern.upload(con, open_)
    dicht = backup.maak(con, "handmatig", "een-lang-wachtwoord")
    extern.upload(con, dicht, 1)
    lijst = extern.lijst(con)
    assert [b["naam"] for b in lijst] == [os.path.basename(dicht)]
    os.remove(dicht)
    terug = extern.haal_op(con, lijst[0]["naam"], 1)
    assert backup.lees(open(terug, "rb").read(), "een-lang-wachtwoord")[0]["versleuteld"]
    with pytest.raises(extern.ExternFout):
        extern.haal_op(con, "../../geheim", 1)


def test_automatisch_kopie_en_opruimen(con, wolk, monkeypatch):  # noqa: F811
    monkeypatch.setenv("BENOEMINGEN_BACKUP_WACHTWOORD", "automatisch-wachtwoord")
    extern.bewaar(con, "sftp", {"host": "h", "gebruiker": "a", "wachtwoord": "b"}, "", True, 1)
    backup.bewaar_instellingen(con, True, "02:30", "2", 1)
    for dag in (25, 26, 27):
        pad = backup.automatisch(con, datetime(2026, 11, dag, 3, 0))
        nieuw = os.path.join(os.path.dirname(pad), f"benoemingen-backup-202611{dag}-030000-automatisch.bcsb")
        os.rename(pad, nieuw)
        # ook buiten de testdatum geven
        m = wolk["buiten"] / "benoemingen-backups"
        os.rename(m / os.path.basename(pad), m / os.path.basename(nieuw))
    extern.ruim_op(con, 2)
    assert sorted(b["naam"][19:27] for b in extern.lijst(con)) == ["20261126", "20261127"]
    assert extern.instellingen(con)["laatste_fout"] == ""


def test_fout_bij_kopie_komt_in_status(con, wolk, monkeypatch):  # noqa: F811
    extern.bewaar(con, "sftp", {"host": "h", "gebruiker": "a", "wachtwoord": "b"}, "", True, 1)
    monkeypatch.delenv("BENOEMINGEN_BACKUP_WACHTWOORD", raising=False)
    pad = backup.automatisch(con, datetime(2026, 11, 25, 3, 0))
    assert pad is not None  # de lokale back-up gaat gewoon door
    assert "versleutelde" in extern.instellingen(con)["laatste_fout"]


def test_zonder_rclone(con, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(extern.shutil, "which", lambda n: None)
    with pytest.raises(extern.ExternFout, match="niet geïnstalleerd"):
        extern._rclone_echt(["version"])
