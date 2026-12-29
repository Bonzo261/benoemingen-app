"""Wachtwoorden en rechten.

Wachtwoorden: scrypt (standaardbibliotheek), met een eigen salt per gebruiker.
Rechten gelden per CSB (voor alle organen van dat CSB) of per orgaan.
Rollen: beheerder > medewerker > lezer. De applicatiebeheerder mag alles.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets

ROLLEN = {"lezer": 1, "medewerker": 2, "beheerder": 3}
_N, _R, _P = 2 ** 14, 8, 1


def hash_wachtwoord(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return "scrypt$%d$%d$%d$%s$%s" % (_N, _R, _P, base64.b64encode(salt).decode(), base64.b64encode(h).decode())


def controleer_wachtwoord(pw: str, opgeslagen: str) -> bool:
    try:
        _, n, r, p, salt, h = opgeslagen.split("$")
        nieuw = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(nieuw, base64.b64decode(h))
    except Exception:
        return False


def wachtwoord_eisen(pw: str) -> str | None:
    if len(pw) < 12:
        return "Het wachtwoord moet minstens 12 tekens hebben."
    return None


def nieuw_token() -> str:
    return secrets.token_urlsafe(32)


def rol_voor_orgaan(con, gebruiker, orgaan_id: int) -> str | None:
    """Hoogste rol van de gebruiker voor dit orgaan (via het orgaan zelf of het CSB)."""
    if gebruiker is None:
        return None
    if gebruiker["is_appbeheerder"]:
        return "beheerder"
    rij = con.execute(
        "SELECT r.rol FROM recht r JOIN orgaan o ON (r.orgaan_id = o.id OR r.csb_id = o.csb_id) "
        "WHERE r.gebruiker_id=? AND o.id=?", (gebruiker["id"], orgaan_id)).fetchall()
    if not rij:
        return None
    return max((x["rol"] for x in rij), key=lambda x: ROLLEN[x])


def rol_voor_csb(con, gebruiker, csb_id: int) -> str | None:
    if gebruiker is None:
        return None
    if gebruiker["is_appbeheerder"]:
        return "beheerder"
    rij = con.execute("SELECT rol FROM recht WHERE gebruiker_id=? AND csb_id=?", (gebruiker["id"], csb_id)).fetchall()
    return max((x["rol"] for x in rij), key=lambda x: ROLLEN[x]) if rij else None


def mag(rol: str | None, minimaal: str) -> bool:
    return rol is not None and ROLLEN[rol] >= ROLLEN[minimaal]


def zichtbare_organen(con, gebruiker):
    if gebruiker["is_appbeheerder"]:
        return con.execute("SELECT o.*, c.korte_naam AS csb_naam FROM orgaan o JOIN csb c ON c.id=o.csb_id ORDER BY c.korte_naam, o.naam").fetchall()
    return con.execute(
        "SELECT DISTINCT o.*, c.korte_naam AS csb_naam FROM orgaan o JOIN csb c ON c.id=o.csb_id "
        "JOIN recht r ON (r.orgaan_id=o.id OR r.csb_id=o.csb_id) WHERE r.gebruiker_id=? ORDER BY c.korte_naam, o.naam",
        (gebruiker["id"],)).fetchall()


# ------------------------------------------------------------------ tweestapsverificatie (TOTP, RFC 6238)
# Een authenticator-app (Microsoft Authenticator, Google Authenticator, FreeOTP, ...) maakt elke 30 seconden een
# code van zes cijfers uit een gedeeld geheim. Herstelcodes zijn voor wie zijn telefoon kwijt is; elke code werkt één keer.

TOTP_STAP = 30
HERSTEL_TEKENS = "abcdefghjkmnpqrstuvwxyz23456789"  # zonder i, l, o, 0, 1


def nieuw_totp_geheim() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def totp(geheim: str, stap: int) -> str:
    sleutel = base64.b32decode(geheim + "=" * (-len(geheim) % 8))
    h = hmac.new(sleutel, stap.to_bytes(8, "big"), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return "%06d" % ((int.from_bytes(h[o:o + 4], "big") & 0x7FFFFFFF) % 1_000_000)


def controleer_totp(geheim: str, code: str, laatste_stap: int = 0, nu: float | None = None) -> int | None:
    """Geeft de tijdstap van een geldige code terug (een halve minuut speling), of None. Een code die al is gebruikt
    (stap niet na de laatste) telt niet: zo kan een afgekeken code niet nog eens worden gebruikt."""
    import time
    code = "".join(c for c in str(code) if c.isdigit())
    if len(code) != 6 or not geheim:
        return None
    t = int((time.time() if nu is None else nu) // TOTP_STAP)
    for stap in (t, t - 1, t + 1):
        if stap > laatste_stap and hmac.compare_digest(totp(geheim, stap), code):
            return stap
    return None


def totp_uri(geheim: str, gebruikersnaam: str, uitgever: str = "Zetelwacht") -> str:
    from urllib.parse import quote
    return (f"otpauth://totp/{quote(uitgever)}:{quote(gebruikersnaam)}?secret={geheim}&issuer={quote(uitgever)}"
            f"&algorithm=SHA1&digits=6&period={TOTP_STAP}")


def _herstel_hash(code: str) -> str:
    return hashlib.sha256(code.replace("-", "").replace(" ", "").lower().encode()).hexdigest()


def nieuwe_herstelcodes(aantal: int = 10) -> tuple[list[str], str]:
    """(codes om te tonen, wat er wordt opgeslagen). Opgeslagen worden alleen de hashes."""
    import json
    codes = ["".join(secrets.choice(HERSTEL_TEKENS) for _ in range(4)) + "-" +
             "".join(secrets.choice(HERSTEL_TEKENS) for _ in range(4)) for _ in range(aantal)]
    return codes, json.dumps([_herstel_hash(c) for c in codes])


def gebruik_herstelcode(opgeslagen: str, code: str) -> str | None:
    """Klopt de herstelcode, dan de nieuwe opgeslagen lijst (zonder deze code); anders None."""
    import json
    try:
        lijst = json.loads(opgeslagen or "[]")
    except ValueError:
        return None
    h = _herstel_hash(code)
    for x in lijst:
        if hmac.compare_digest(x, h):
            lijst.remove(x)
            return json.dumps(lijst)
    return None


def aantal_herstelcodes(opgeslagen: str) -> int:
    import json
    try:
        return len(json.loads(opgeslagen or "[]"))
    except ValueError:
        return 0


def qr_data_uri(tekst: str) -> str:
    """QR-code als data-URI (SVG), voor de authenticator-app. Zonder segno: lege tekst; de sleutel staat er ook als tekst."""
    try:
        import segno
    except ImportError:
        return ""
    return segno.make(tekst, error="m").svg_data_uri(scale=5, dark="#1d2430")


def _cli(argv=None) -> int:
    """Noodgreep als niemand meer kan inloggen: python -m app.auth tweestaps-uit <gebruikersnaam>"""
    import argparse
    from . import db
    a = argparse.ArgumentParser(prog="python -m app.auth", description="Tweestapsverificatie van een gebruiker uitzetten")
    a.add_argument("opdracht", choices=["tweestaps-uit"])
    a.add_argument("gebruikersnaam")
    args = a.parse_args(argv)
    con = db.connect()
    db.init(con)
    g = con.execute("SELECT id FROM gebruiker WHERE gebruikersnaam=?", (args.gebruikersnaam.lower(),)).fetchone()
    if g is None:
        print("Onbekende gebruikersnaam.")
        return 1
    con.execute("UPDATE gebruiker SET totp_geheim='', totp_stap=0, herstelcodes='' WHERE id=?", (g["id"],))
    db.log(con, None, None, "tweestapsverificatie uitgezet via de opdrachtregel", {"gebruiker": g["id"]})
    print(f"Tweestapsverificatie van {args.gebruikersnaam} staat uit. Bij de volgende inlog richt hij die opnieuw in "
          "als dat verplicht is.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
