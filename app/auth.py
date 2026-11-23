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
