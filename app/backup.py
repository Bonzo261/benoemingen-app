"""Back-up en herstel.

Een back-up is een zip met de volledige database (alle zittingsperioden, documenten, sjablonen, registers, logo's,
gebruikers en logboek) en een manifest. De database wordt gekopieerd met de back-up-functie van SQLite, zodat de
kopie consistent is terwijl de app draait. Met een wachtwoord wordt de zip versleuteld (AES-256-GCM, sleutel via
scrypt).

Ook te gebruiken vanaf de opdrachtregel, bijvoorbeeld in de container:

    python -m app.backup maak [--wachtwoord-env NAAM] [--map MAP]
    python -m app.backup lijst
    python -m app.backup herstel BESTAND [--wachtwoord-env NAAM] --ja

Let op: een back-up bevat persoonsgegevens. Bewaar hem net zo zorgvuldig als de app zelf. Gegevens van een
vernietigde zittingsperiode blijven in oudere back-ups staan tot die worden opgeruimd.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta

from . import db, versie
import logging

log = logging.getLogger("zetelwacht.backup")

APP_NAAM = "Zetelwacht"
APP_NAMEN = ("Zetelwacht", "Benoemingen CSB")   # tot en met 1.16.0 heette de app Benoemingen CSB

KOP = b"BCSB-BACKUP-1\n"  # begin van een versleutelde back-up
VOORVOEGSEL = "benoemingen-backup-"
NAAMPATROON = re.compile(r"^benoemingen-backup-(\d{8})-(\d{6})-([a-z-]+)\.(zip|bcsb)$")
SOORTEN = {"handmatig": "met de hand", "automatisch": "automatisch", "voor-herstel": "vóór terugzetten",
           "opdrachtregel": "opdrachtregel"}
MAX_GROOTTE = 2 * 1024 * 1024 * 1024


class BackupFout(ValueError):
    pass


def map_() -> str:
    return os.environ.get("BENOEMINGEN_BACKUP_MAP") or os.path.join(db.DATA_DIR, "backups")


# ------------------------------------------------------------------ versleuteling

def _sleutel(wachtwoord: str, zout: bytes) -> bytes:
    return hashlib.scrypt(wachtwoord.encode("utf-8"), salt=zout, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def versleutel(data: bytes, wachtwoord: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    zout, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return KOP + zout + nonce + AESGCM(_sleutel(wachtwoord, zout)).encrypt(nonce, data, KOP)


def ontsleutel(data: bytes, wachtwoord: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not wachtwoord:
        raise BackupFout("Deze back-up is versleuteld. Vul het wachtwoord in.")
    zout, nonce, rest = data[len(KOP):len(KOP) + 16], data[len(KOP) + 16:len(KOP) + 28], data[len(KOP) + 28:]
    try:
        return AESGCM(_sleutel(wachtwoord, zout)).decrypt(nonce, rest, KOP)
    except InvalidTag:
        raise BackupFout("Het wachtwoord klopt niet, of de back-up is beschadigd.") from None


# ------------------------------------------------------------------ maken

def _tellingen(con) -> dict:
    uit = {}
    for tabel in ("gebruiker", "csb", "orgaan", "periode", "kandidaat", "benoeming", "document", "sjabloon", "aanduiding"):
        try:
            uit[tabel] = con.execute(f"SELECT COUNT(*) FROM {tabel}").fetchone()[0]
        except sqlite3.Error:
            uit[tabel] = None
    return uit


def maak(con, soort: str = "handmatig", wachtwoord: str = "", doelmap: str | None = None, gebruiker_id=None) -> str:
    """Maakt een back-up in de back-upmap en geeft het pad terug."""
    doelmap = doelmap or map_()
    if not os.path.isdir(doelmap):
        os.makedirs(doelmap, exist_ok=True)
        _eigenaar(doelmap)
    nu = datetime.now()
    with tempfile.TemporaryDirectory() as tmp:
        kopie = os.path.join(tmp, "benoemingen.sqlite")
        doel = sqlite3.connect(kopie)
        con.backup(doel)
        doel.execute("PRAGMA journal_mode = DELETE")
        controle = doel.execute("PRAGMA integrity_check").fetchone()[0]
        schema = doel.execute("PRAGMA user_version").fetchone()[0]
        doel.row_factory = sqlite3.Row
        tellingen = _tellingen(doel)
        doel.close()
        if controle != "ok":
            raise BackupFout(f"De database is niet in orde ({controle}); er is geen back-up gemaakt.")
        inhoud = open(kopie, "rb").read()
    manifest = {
        "app": APP_NAAM, "app_versie": versie.volledig(), "schema_versie": schema,
        "gemaakt": nu.isoformat(timespec="seconds"), "soort": soort, "versleuteld": bool(wachtwoord),
        "database_sha256": hashlib.sha256(inhoud).hexdigest(), "database_bytes": len(inhoud), "tellingen": tellingen,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        z.writestr("benoemingen.sqlite", inhoud)
        z.writestr("LEESMIJ.txt", "Back-up van de app Zetelwacht (voorheen Benoemingen CSB). Bevat persoonsgegevens: zorgvuldig bewaren.\n"
                                  "Terugzetten via Beheer > Back-up en herstel, of: python -m app.backup herstel <bestand> --ja\n")
    data = buf.getvalue()
    if wachtwoord:
        data = versleutel(data, wachtwoord)
    while True:  # twee back-ups in dezelfde seconde mogen elkaar niet overschrijven
        naam = f"{VOORVOEGSEL}{nu:%Y%m%d-%H%M%S}-{soort}.{'bcsb' if wachtwoord else 'zip'}"
        pad = os.path.join(doelmap, naam)
        if not os.path.exists(pad):
            break
        nu += timedelta(seconds=1)
    tijdelijk = pad + ".deel"
    with open(tijdelijk, "wb") as f:
        f.write(data)
    os.chmod(tijdelijk, 0o600)
    os.replace(tijdelijk, pad)
    _eigenaar(pad)
    if gebruiker_id is not None or soort in ("automatisch", "opdrachtregel"):
        db.log(con, gebruiker_id, None, "back-up gemaakt", {"bestand": naam, "soort": soort, "versleuteld": bool(wachtwoord),
                                                             "bytes": len(data)})
    return pad


def _eigenaar(pad):
    """Draait dit als root (bijvoorbeeld docker exec), geef het bestand dan aan de app-gebruiker."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        try:
            st = os.stat(os.path.dirname(pad))
            os.chown(pad, st.st_uid, st.st_gid)
        except OSError:
            pass


# ------------------------------------------------------------------ lijst en opruimen

def lijst(doelmap: str | None = None) -> list[dict]:
    doelmap = doelmap or map_()
    if not os.path.isdir(doelmap):
        return []
    uit = []
    for n in os.listdir(doelmap):
        m = NAAMPATROON.match(n)
        if not m:
            continue
        pad = os.path.join(doelmap, n)
        gemaakt = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        uit.append({"naam": n, "pad": pad, "gemaakt": gemaakt, "soort": m.group(3), "versleuteld": m.group(4) == "bcsb",
                    "bytes": os.path.getsize(pad)})
    return sorted(uit, key=lambda x: x["gemaakt"], reverse=True)


def pad_van(naam: str, doelmap: str | None = None) -> str:
    if not NAAMPATROON.match(naam or ""):
        raise BackupFout("Onbekende back-up.")
    pad = os.path.join(doelmap or map_(), naam)
    if not os.path.isfile(pad):
        raise BackupFout("Deze back-up bestaat niet (meer).")
    return pad


def ruim_op(bewaren: int, doelmap: str | None = None) -> list[str]:
    """Houdt de nieuwste `bewaren` automatische back-ups; met de hand gemaakte blijven staan."""
    weg = []
    automatisch = [b for b in lijst(doelmap) if b["soort"] == "automatisch"]
    for b in automatisch[max(bewaren, 1):]:
        os.remove(b["pad"])
        weg.append(b["naam"])
    return weg


def verwijder(naam: str, con=None, gebruiker_id=None):
    os.remove(pad_van(naam))
    if con is not None:
        db.log(con, gebruiker_id, None, "back-up verwijderd", {"bestand": naam})


# ------------------------------------------------------------------ lezen en terugzetten

def lees(data: bytes, wachtwoord: str = "") -> tuple[dict, bytes]:
    """Controleert een back-up en geeft (manifest, database) terug."""
    if len(data) > MAX_GROOTTE:
        raise BackupFout("Het bestand is te groot.")
    if data.startswith(KOP):
        data = ontsleutel(data, wachtwoord)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            manifest = json.loads(z.read("manifest.json"))
            inhoud = z.read("benoemingen.sqlite")
    except (zipfile.BadZipFile, KeyError, ValueError):
        raise BackupFout("Dit is geen back-up van deze app.") from None
    if manifest.get("app") not in APP_NAMEN:
        raise BackupFout("Dit is geen back-up van deze app.")
    if hashlib.sha256(inhoud).hexdigest() != manifest.get("database_sha256"):
        raise BackupFout("De back-up is beschadigd: de controlesom klopt niet.")
    if int(manifest.get("schema_versie", 0)) > db.SCHEMA_VERSIE:
        raise BackupFout(f"Deze back-up komt van een nieuwere versie van de app ({manifest.get('app_versie')}). "
                         "Werk de app eerst bij en zet de back-up daarna terug.")
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "controle.sqlite")
        open(p, "wb").write(inhoud)
        c = sqlite3.connect(p)
        try:
            ok = c.execute("PRAGMA integrity_check").fetchone()[0]
            gebruikers = c.execute("SELECT COUNT(*) FROM gebruiker WHERE is_appbeheerder=1 AND actief=1").fetchone()[0]
        except sqlite3.DatabaseError:
            raise BackupFout("De database in de back-up is beschadigd.") from None
        finally:
            c.close()
    if ok != "ok":
        raise BackupFout(f"De database in de back-up is niet in orde ({ok}).")
    if not gebruikers:
        raise BackupFout("De back-up bevat geen actieve appbeheerder; na terugzetten zou niemand meer kunnen beheren.")
    return manifest, inhoud


def herstel(con, data: bytes, wachtwoord: str = "", gebruiker_id=None, veiligheid_wachtwoord: str = "") -> dict:
    """Zet een back-up terug in de lopende database. Maakt eerst een veiligheidsback-up van de huidige stand.

    Geeft het manifest terug, met 'veiligheidsbackup' (bestandsnaam).
    """
    manifest, inhoud = lees(data, wachtwoord)
    # De veiligheidsback-up krijgt hetzelfde wachtwoord als de teruggezette back-up, of anders dat van de
    # automatische back-ups, zodat er geen onversleutelde kopie bijkomt.
    veilig = maak(con, "voor-herstel", veiligheid_wachtwoord or (wachtwoord if data.startswith(KOP) else "")
                  or os.environ.get("BENOEMINGEN_BACKUP_WACHTWOORD", ""))
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "terug.sqlite")
        open(p, "wb").write(inhoud)
        bron = sqlite3.connect(p)
        bron.backup(con)  # vervangt de hele inhoud van de lopende database
        bron.close()
    db.init(con)  # oudere back-up: ontbrekende tabellen en kolommen aanvullen
    db.log(con, gebruiker_id if con.execute("SELECT 1 FROM gebruiker WHERE id=?", (gebruiker_id,)).fetchone() else None,
           None, "back-up teruggezet", {"gemaakt": manifest.get("gemaakt"), "app_versie": manifest.get("app_versie"),
                                        "veiligheidsback-up": os.path.basename(veilig)})
    manifest["veiligheidsbackup"] = os.path.basename(veilig)
    return manifest


# ------------------------------------------------------------------ automatische back-up

STANDAARD = {"backup_aan": "1", "backup_tijd": "02:30", "backup_bewaren": "14"}


def instellingen(con) -> dict:
    uit = {k: db.instelling(con, k, v) for k, v in STANDAARD.items()}
    uit["laatste"] = db.instelling(con, "backup_laatste")
    uit["laatste_fout"] = db.instelling(con, "backup_laatste_fout")
    uit["versleuteld"] = bool(os.environ.get("BENOEMINGEN_BACKUP_WACHTWOORD"))
    uit["map"] = map_()
    return uit


def bewaar_instellingen(con, aan: bool, tijd: str, bewaren: str, gebruiker_id):
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", tijd or ""):
        raise BackupFout("Vul de tijd in als uu:mm, bijvoorbeeld 02:30.")
    try:
        n = int(bewaren)
    except ValueError:
        n = 0
    if not 1 <= n <= 365:
        raise BackupFout("Kies tussen 1 en 365 te bewaren back-ups.")
    with db.transactie(con):
        db.zet_instelling(con, "backup_aan", "1" if aan else "0")
        db.zet_instelling(con, "backup_tijd", tijd)
        db.zet_instelling(con, "backup_bewaren", str(n))
        db.log(con, gebruiker_id, None, "instellingen back-up gewijzigd", {"aan": aan, "tijd": tijd, "bewaren": n})


def is_aan_de_beurt(con, nu: datetime) -> bool:
    i = instellingen(con)
    if i["backup_aan"] != "1":
        return False
    uur, minuut = map(int, i["backup_tijd"].split(":"))
    moment = nu.replace(hour=uur, minute=minuut, second=0, microsecond=0)
    if nu < moment:
        moment -= timedelta(days=1)
    laatste = i["laatste"]
    return not laatste or datetime.fromisoformat(laatste) < moment


def automatisch(con, nu: datetime | None = None) -> str | None:
    """Maakt de automatische back-up als die aan de beurt is. Geeft het pad terug, of None."""
    nu = nu or datetime.now()
    if not is_aan_de_beurt(con, nu):
        return None
    try:
        pad = maak(con, "automatisch", os.environ.get("BENOEMINGEN_BACKUP_WACHTWOORD", ""))
        ruim_op(int(db.instelling(con, "backup_bewaren", STANDAARD["backup_bewaren"])))
        db.zet_instelling(con, "backup_laatste", nu.isoformat(timespec="seconds"))
        db.zet_instelling(con, "backup_laatste_fout", "")
        from . import extern  # hier, om een kringverwijzing te voorkomen

        extern.na_automatische_backup(con, pad, nu)
        log.info("automatische back-up gemaakt: %s", os.path.basename(pad))
        return pad
    except Exception as e:  # noqa: BLE001 - de planner mag niet stoppen
        db.zet_instelling(con, "backup_laatste", nu.isoformat(timespec="seconds"))
        db.zet_instelling(con, "backup_laatste_fout", f"{nu:%d-%m-%Y %H:%M}: {e}")
        log.error("automatische back-up mislukt: %s", e, exc_info=True)
        return None


async def planner(interval: int = 60):
    """Achtergrondtaak in de app: kijkt elke minuut of de automatische back-up aan de beurt is."""
    def ronde():
        con = db.connect()
        try:
            automatisch(con)
        finally:
            con.close()

    while True:
        try:
            await asyncio.to_thread(ronde)
        except Exception as e:  # noqa: BLE001
            log.exception("planner back-up: %s", e)
        await asyncio.sleep(interval)


# ------------------------------------------------------------------ opdrachtregel

def _cli(argv=None):
    a = argparse.ArgumentParser(prog="python -m app.backup", description="Back-up en herstel van Zetelwacht")
    sub = a.add_subparsers(dest="opdracht", required=True)
    m = sub.add_parser("maak", help="back-up maken")
    m.add_argument("--map", help="map voor de back-up (standaard de back-upmap)")
    m.add_argument("--wachtwoord-env", help="naam van de omgevingsvariabele met het wachtwoord")
    sub.add_parser("lijst", help="back-ups tonen")
    h = sub.add_parser("herstel", help="back-up terugzetten")
    h.add_argument("bestand")
    h.add_argument("--wachtwoord-env", help="naam van de omgevingsvariabele met het wachtwoord")
    h.add_argument("--ja", action="store_true", help="bevestigen dat de huidige gegevens worden vervangen")
    args = a.parse_args(argv)
    con = db.connect()
    db.init(con)
    ww = os.environ.get(args.wachtwoord_env, "") if getattr(args, "wachtwoord_env", None) else ""
    if args.opdracht == "maak":
        print(maak(con, "opdrachtregel", ww, args.map))
    elif args.opdracht == "lijst":
        for b in lijst():
            print(f"{b['gemaakt']:%d-%m-%Y %H:%M}  {b['soort']:<13} {b['bytes'] / 1024 / 1024:8.1f} MB  "
                  f"{'versleuteld' if b['versleuteld'] else '':<11} {b['naam']}")
    elif args.opdracht == "herstel":
        if not args.ja:
            print("Terugzetten vervangt alle huidige gegevens. Herhaal met --ja om door te gaan.", file=sys.stderr)
            return 2
        m = herstel(con, open(args.bestand, "rb").read(), ww)
        print(f"Teruggezet: back-up van {m['gemaakt']} ({m.get('app_versie')}). "
              f"Veiligheidsback-up van de vorige stand: {m['veiligheidsbackup']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(_cli())
    except BackupFout as e:
        print(f"Fout: {e}", file=sys.stderr)
        sys.exit(1)
