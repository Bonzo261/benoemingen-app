"""Back-ups naar externe opslag, via rclone.

rclone ondersteunt onder meer WebDAV (STACK van TransIP, Nextcloud, ownCloud), S3-opslag, SFTP, Google Drive,
OneDrive en Dropbox. De app schrijft één rclone-remote met de naam "backup" in een eigen configuratiebestand
in de datamap. Inloggegevens staan alleen in dat bestand, niet in de database (en dus ook niet in de back-ups).

Alleen versleutelde back-ups (.bcsb) gaan naar externe opslag: de opslagdienst krijgt de inhoud nooit te zien.
"""
from __future__ import annotations

import configparser
import io
import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime

from . import backup, db

REMOTE = "backup"
STANDAARD_MAP = "benoemingen-backups"

SOORTEN = {
    "stack": "STACK (TransIP)",
    "webdav": "WebDAV (Nextcloud, ownCloud, SharePoint via WebDAV, ...)",
    "s3": "S3-opslag (Amazon S3, Wasabi, MinIO, Scaleway, ...)",
    "sftp": "SFTP-server",
    "drive": "Google Drive",
    "dropbox": "Dropbox",
    "onedrive": "OneDrive / SharePoint (eigen rclone-configuratie)",
    "rclone": "Andere dienst (eigen rclone-configuratie)",
}


class ExternFout(backup.BackupFout):
    pass


def conf_pad() -> str:
    return os.path.join(db.DATA_DIR, "rclone.conf")


def _rclone_echt(args: list[str], timeout: int = 900) -> str:
    if shutil.which("rclone") is None:
        raise ExternFout("rclone is niet geïnstalleerd. Het zit in het Docker-image van de app; draait u de app op een "
                         "andere manier, installeer dan rclone.")
    try:
        r = subprocess.run(["rclone", "--config", conf_pad(), "--low-level-retries", "3", "--retries", "2", *args],
                           capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ExternFout("De externe opslag reageerde niet op tijd.") from None
    if r.returncode != 0:
        melding = (r.stderr or r.stdout).strip().splitlines()
        raise ExternFout("De externe opslag gaf een fout: " + (melding[-1] if melding else f"code {r.returncode}"))
    return r.stdout


# Te vervangen in tests.
RCLONE = _rclone_echt


def _obscure(wachtwoord: str) -> str:
    return RCLONE(["obscure", wachtwoord]).strip()


# ------------------------------------------------------------------ instellen

def instellingen(con) -> dict:
    return {
        "aan": db.instelling(con, "extern_aan", "0") == "1",
        "soort": db.instelling(con, "extern_soort", ""),
        "map": db.instelling(con, "extern_map", STANDAARD_MAP),
        "omschrijving": db.instelling(con, "extern_omschrijving", ""),
        "laatste": db.instelling(con, "extern_laatste"),
        "laatste_fout": db.instelling(con, "extern_laatste_fout"),
        "ingesteld": os.path.isfile(conf_pad()),
    }


def _sectie(soort: str, v: dict) -> tuple[dict, str]:
    """(rclone-instellingen, omschrijving voor op het scherm)."""
    def nodig(*namen):
        for n in namen:
            if not str(v.get(n, "")).strip():
                raise ExternFout("Vul alle verplichte velden in.")

    if soort in ("stack", "webdav"):
        if soort == "stack":
            nodig("stack_naam", "gebruiker", "wachtwoord")
            naam = str(v["stack_naam"]).strip().removeprefix("https://").split(".")[0]
            url = f"https://{naam}.stackstorage.com/remote.php/webdav/"
            vendor = "owncloud"
        else:
            nodig("url", "gebruiker", "wachtwoord")
            url, vendor = str(v["url"]).strip(), str(v.get("vendor") or "other")
        if not url.startswith("https://"):
            raise ExternFout("Gebruik een https-adres.")
        return ({"type": "webdav", "url": url, "vendor": vendor, "user": str(v["gebruiker"]).strip(),
                 "pass": _obscure(str(v["wachtwoord"]))}, f"{SOORTEN[soort]}: {url} (gebruiker {str(v['gebruiker']).strip()})")
    if soort == "s3":
        nodig("access_key", "secret_key", "bucket")
        s = {"type": "s3", "provider": str(v.get("provider") or "Other"), "access_key_id": str(v["access_key"]).strip(),
             "secret_access_key": str(v["secret_key"]).strip()}
        if str(v.get("endpoint", "")).strip():
            s["endpoint"] = str(v["endpoint"]).strip()
        if str(v.get("regio", "")).strip():
            s["region"] = str(v["regio"]).strip()
        return s, f"S3-opslag: bucket {str(v['bucket']).strip()}" + (f" bij {s['endpoint']}" if "endpoint" in s else "")
    if soort == "sftp":
        nodig("host", "gebruiker", "wachtwoord")
        return ({"type": "sftp", "host": str(v["host"]).strip(), "port": str(v.get("poort") or "22").strip(),
                 "user": str(v["gebruiker"]).strip(), "pass": _obscure(str(v["wachtwoord"]))},
                f"SFTP: {str(v['gebruiker']).strip()}@{str(v['host']).strip()}")
    if soort in ("drive", "dropbox"):
        nodig("token")
        token = str(v["token"]).strip()
        try:
            json.loads(token)
        except ValueError:
            raise ExternFout("Het token is geen geldige JSON. Plak de hele regel tussen de accolades die "
                             f"'rclone authorize \"{soort}\"' toont.") from None
        return {"type": soort, "token": token}, SOORTEN[soort]
    if soort in ("onedrive", "rclone"):
        nodig("config")
        p = configparser.ConfigParser(interpolation=None)
        try:
            p.read_string(str(v["config"]))
        except configparser.Error:
            raise ExternFout("De rclone-configuratie kan niet worden gelezen. Plak de uitvoer van 'rclone config show <naam>'.") \
                from None
        if not p.sections():
            raise ExternFout("Er staat geen [naam]-regel in de configuratie.")
        s = dict(p[p.sections()[0]])
        if "type" not in s:
            raise ExternFout("In de configuratie ontbreekt 'type ='.")
        return s, f"{SOORTEN[soort]} (type {s['type']})"
    raise ExternFout("Kies een soort opslag.")


def _remote_pad(con, naam: str = "") -> str:
    i = instellingen(con)
    m = i["map"].strip("/")
    bucket = db.instelling(con, "extern_bucket", "")
    delen = [x for x in (bucket, m, naam) if x]
    return f"{REMOTE}:" + "/".join(delen)


def bewaar(con, soort: str, velden: dict, map_: str, aan: bool, gebruiker_id) -> str:
    sectie, omschrijving = _sectie(soort, velden)
    cp = configparser.ConfigParser(interpolation=None)
    cp[REMOTE] = sectie
    buf = io.StringIO()
    cp.write(buf)
    pad = conf_pad()
    tijdelijk = pad + ".nieuw"
    with open(tijdelijk, "w") as f:
        f.write(buf.getvalue())
    os.chmod(tijdelijk, 0o600)
    os.replace(tijdelijk, pad)
    map_ = (map_ or STANDAARD_MAP).strip().strip("/") or STANDAARD_MAP
    if ".." in map_.split("/"):
        raise ExternFout("Kies een gewone mapnaam.")
    with db.transactie(con):
        db.zet_instelling(con, "extern_soort", soort)
        db.zet_instelling(con, "extern_map", map_)
        db.zet_instelling(con, "extern_bucket", str(velden.get("bucket", "")).strip() if soort == "s3" else "")
        db.zet_instelling(con, "extern_omschrijving", omschrijving)
        db.zet_instelling(con, "extern_aan", "1" if aan else "0")
        db.log(con, gebruiker_id, None, "externe opslag ingesteld", {"soort": soort, "map": map_, "aan": aan})
    return omschrijving


def zet_aan(con, aan: bool, gebruiker_id):
    if aan and not os.path.isfile(conf_pad()):
        raise ExternFout("Stel eerst de externe opslag in.")
    with db.transactie(con):
        db.zet_instelling(con, "extern_aan", "1" if aan else "0")
        db.log(con, gebruiker_id, None, "externe opslag " + ("aangezet" if aan else "uitgezet"))


def verwijder_instellingen(con, gebruiker_id):
    if os.path.isfile(conf_pad()):
        os.remove(conf_pad())
    with db.transactie(con):
        for k in ("extern_aan", "extern_soort", "extern_bucket", "extern_omschrijving", "extern_laatste", "extern_laatste_fout"):
            con.execute("DELETE FROM instelling WHERE sleutel=?", (k,))
        db.log(con, gebruiker_id, None, "externe opslag verwijderd")


# ------------------------------------------------------------------ gebruiken

def test(con) -> str:
    """Schrijft, leest en verwijdert een klein testbestand."""
    if not os.path.isfile(conf_pad()):
        raise ExternFout("Stel eerst de externe opslag in.")
    naam = f".benoemingen-test-{datetime.now():%Y%m%d%H%M%S}.txt"
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, naam)
        open(p, "w").write("test")
        RCLONE(["mkdir", _remote_pad(con)], 120)
        RCLONE(["copyto", p, _remote_pad(con, naam)], 120)
        inhoud = RCLONE(["lsf", _remote_pad(con)], 120)
        RCLONE(["deletefile", _remote_pad(con, naam)], 120)
    if naam not in inhoud.split():
        raise ExternFout("Het testbestand is geschreven maar niet teruggevonden.")
    return "De verbinding werkt: een testbestand is geschreven, gelezen en weer verwijderd."


def upload(con, pad: str, gebruiker_id=None):
    naam = os.path.basename(pad)
    if not naam.endswith(".bcsb"):
        raise ExternFout("Alleen versleutelde back-ups gaan naar externe opslag. Maak een back-up met een wachtwoord, of "
                         "stel BENOEMINGEN_BACKUP_WACHTWOORD in voor de automatische back-ups.")
    RCLONE(["copyto", pad, _remote_pad(con, naam)])
    db.log(con, gebruiker_id, None, "back-up naar externe opslag", {"bestand": naam})


def lijst(con) -> list[dict]:
    uit = []
    for regel in RCLONE(["lsf", "--format", "pst", "--separator", "|", _remote_pad(con)], 120).splitlines():
        delen = regel.split("|")
        if len(delen) < 3:
            continue
        naam, grootte = delen[0], delen[1]
        m = backup.NAAMPATROON.match(naam)
        if not m:
            continue
        uit.append({"naam": naam, "bytes": int(grootte or 0), "soort": m.group(3),
                    "gemaakt": datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")})
    return sorted(uit, key=lambda x: x["gemaakt"], reverse=True)


def haal_op(con, naam: str, gebruiker_id=None) -> str:
    if not backup.NAAMPATROON.match(naam or ""):
        raise ExternFout("Onbekende back-up.")
    os.makedirs(backup.map_(), exist_ok=True)
    doel = os.path.join(backup.map_(), naam)
    if os.path.exists(doel):
        raise ExternFout("Deze back-up staat al in de lijst hiernaast.")
    RCLONE(["copyto", _remote_pad(con, naam), doel])
    os.chmod(doel, 0o600)
    db.log(con, gebruiker_id, None, "back-up opgehaald uit externe opslag", {"bestand": naam})
    return doel


def ruim_op(con, bewaren: int) -> list[str]:
    weg = []
    for b in [x for x in lijst(con) if x["soort"] == "automatisch"][max(bewaren, 1):]:
        RCLONE(["deletefile", _remote_pad(con, b["naam"])], 120)
        weg.append(b["naam"])
    return weg


def na_automatische_backup(con, pad: str, nu: datetime):
    """Na de automatische back-up: kopie naar externe opslag, oude kopieën opruimen. Fouten komen in de status."""
    if not instellingen(con)["aan"]:
        return
    try:
        upload(con, pad)
        ruim_op(con, int(db.instelling(con, "backup_bewaren", backup.STANDAARD["backup_bewaren"])))
        db.zet_instelling(con, "extern_laatste", nu.isoformat(timespec="seconds"))
        db.zet_instelling(con, "extern_laatste_fout", "")
        import logging
        logging.getLogger("zetelwacht.backup").info("kopie naar externe opslag gemaakt: %s", os.path.basename(pad))
    except Exception as e:  # noqa: BLE001
        import logging
        logging.getLogger("zetelwacht.backup").error("kopie naar externe opslag mislukt: %s", e)
        db.zet_instelling(con, "extern_laatste_fout", f"{nu:%d-%m-%Y %H:%M}: {e}")
        db.log(con, None, None, "back-up naar externe opslag mislukt", {"fout": str(e)})
