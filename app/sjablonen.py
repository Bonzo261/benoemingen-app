"""Sjablonen beheren: per installatie, per CSB of per orgaan, met versies.

Opzoekvolgorde voor een document (het meest specifieke wint):
  orgaan (database, dan de map data/sjablonen/orgaan_<id>/)
  CSB (database, dan data/sjablonen/csb_<id>/)
  installatie (database, dan data/sjablonen/)
  standaard van de app (opmaak.STANDAARD)

Eigen sjablonen (code "eigen_...") maakt een beheerder zelf, op een van de drie niveaus. Ze gelden voor
alle organen onder dat niveau. Bij elk eigen sjabloon hoort een ontvanger: de benoemde, het orgaan of geen.
"""
from __future__ import annotations

import io
import os
import re
import unicodedata
import zipfile
from functools import lru_cache

from docx import Document

from . import auth, db, documenten, opmaak

NIVEAUS = ("installatie", "csb", "orgaan")
class SjabloonFout(ValueError):
    pass


def alle_velden() -> dict:
    return documenten.veldenlijst()


@lru_cache(maxsize=32)
def _standaard_docx(code: str) -> bytes:
    return opmaak.naar_docx(opmaak.STANDAARD[code]["tekst"])


def _scope_waar(niveau, csb_id, orgaan_id):
    if niveau == "orgaan":
        return "niveau='orgaan' AND orgaan_id=?", [orgaan_id]
    if niveau == "csb":
        return "niveau='csb' AND csb_id=?", [csb_id]
    return "niveau='installatie'", []


def _map(niveau, csb_id, orgaan_id):
    basis = os.path.join(db.DATA_DIR, "sjablonen")
    return {"orgaan": os.path.join(basis, f"orgaan_{orgaan_id}"), "csb": os.path.join(basis, f"csb_{csb_id}"),
            "installatie": basis}[niveau]


def effectief(con, code: str, csb_id: int | None = None, orgaan_id: int | None = None) -> dict:
    """Het sjabloon dat geldt voor dit CSB/orgaan, met waar het vandaan komt."""
    for niveau in ("orgaan", "csb", "installatie"):
        if (niveau == "orgaan" and not orgaan_id) or (niveau == "csb" and not csb_id):
            continue
        waar, args = _scope_waar(niveau, csb_id, orgaan_id)
        r = con.execute(f"SELECT * FROM sjabloon WHERE code=? AND actief=1 AND {waar} ORDER BY versie DESC LIMIT 1",
                        [code, *args]).fetchone()
        if r is not None:
            return {"niveau": niveau, "rij": r, "docx": r["docx"], "tekst": r["tekst"], "titel": r["titel"],
                    "ontvanger": r["ontvanger"], "bron": r["bron"], "versie": r["versie"]}
        pad = os.path.join(_map(niveau, csb_id, orgaan_id), code + ".docx")
        if os.path.exists(pad):
            st = opmaak.STANDAARD.get(code, {})
            with open(pad, "rb") as f:
                return {"niveau": niveau, "rij": None, "docx": f.read(), "tekst": None, "titel": st.get("titel", code),
                        "ontvanger": st.get("ontvanger", "geen"), "bron": "bestand", "versie": None}
    if code in opmaak.STANDAARD:
        st = opmaak.STANDAARD[code]
        return {"niveau": "standaard", "rij": None, "docx": _standaard_docx(code), "tekst": st["tekst"],
                "titel": st["titel"], "ontvanger": st["ontvanger"], "bron": "standaard", "versie": None}
    raise SjabloonFout(f"Sjabloon {code} bestaat niet (meer) voor dit orgaan.")


def codes(con, csb_id: int | None = None, orgaan_id: int | None = None) -> list[str]:
    """Alle sjablonen die voor dit CSB/orgaan bestaan: de standaard, plus eigen sjablonen op dit niveau of erboven."""
    eigen = [r[0] for r in con.execute(
        "SELECT DISTINCT code FROM sjabloon WHERE code LIKE 'eigen\\_%' ESCAPE '\\' AND actief=1 AND ("
        "niveau='installatie' OR (niveau='csb' AND csb_id=?) OR (niveau='orgaan' AND orgaan_id=?)) ORDER BY code",
        (csb_id, orgaan_id))]
    return list(opmaak.STANDAARD) + eigen


def eigen_sjablonen(con, csb_id, orgaan_id) -> dict:
    """{code: (titel, ontvanger)} van de eigen sjablonen die voor dit orgaan gelden."""
    out = {}
    for c in codes(con, csb_id, orgaan_id):
        if c.startswith("eigen_"):
            e = effectief(con, c, csb_id, orgaan_id)
            out[c] = (e["titel"], e["ontvanger"])
    return out


def nieuwe_code(titel: str) -> str:
    kaal = unicodedata.normalize("NFKD", titel).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "_", kaal).strip("_")[:40] or "sjabloon"
    return "eigen_" + s


def controleer_docx(data: bytes) -> list[str]:
    """Controleert een geüpload Word-bestand. Geeft de onbekende velden terug; fout als het geen .docx is."""
    if len(data) > 10 * 1024 * 1024:
        raise SjabloonFout("Het bestand is groter dan 10 MB.")
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise SjabloonFout("Dit is geen Word-bestand (.docx). Sla het in Word op als .docx (geen .doc of .dotx).")
    try:
        Document(io.BytesIO(data))
    except Exception:
        raise SjabloonFout("Dit Word-bestand kan niet worden gelezen.") from None
    bekend = set(alle_velden())
    return [v for v in documenten.velden_in_docx(data) if v not in bekend]


def opslaan(con, code: str, niveau: str, csb_id, orgaan_id, *, titel: str, ontvanger: str, bron: str,
            docx: bytes | None = None, tekst: str | None = None, gebruiker_id: int) -> int:
    if niveau not in NIVEAUS:
        raise SjabloonFout("Onbekend niveau.")
    if ontvanger not in opmaak.ONTVANGERS:
        raise SjabloonFout("Kies voor wie het document is.")
    if not code.startswith("eigen_") and code not in opmaak.STANDAARD:
        raise SjabloonFout("Onbekend sjabloon.")
    if code in opmaak.STANDAARD:  # titel en ontvanger van een standaardsjabloon liggen vast
        titel, ontvanger = opmaak.STANDAARD[code]["titel"], opmaak.STANDAARD[code]["ontvanger"]
    if not (titel or "").strip():
        raise SjabloonFout("Geef het sjabloon een naam.")
    if bron == "editor":
        if not (tekst or "").strip():
            raise SjabloonFout("Het sjabloon is leeg.")
        docx = opmaak.naar_docx(tekst)
    elif docx is None:
        raise SjabloonFout("Kies een Word-bestand.")
    if niveau == "installatie":
        csb_id = orgaan_id = None
    elif niveau == "csb":
        orgaan_id = None
    waar, args = _scope_waar(niveau, csb_id, orgaan_id)
    with db.transactie(con):
        versie = (con.execute(f"SELECT MAX(versie) FROM sjabloon WHERE code=? AND {waar}", [code, *args]).fetchone()[0] or 0) + 1
        con.execute(f"UPDATE sjabloon SET actief=0 WHERE code=? AND {waar}", [code, *args])
        sid = con.execute(
            "INSERT INTO sjabloon (code, titel, ontvanger, niveau, csb_id, orgaan_id, versie, bron, tekst, docx, actief, door, op)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,1,?,?)",
            (code, titel.strip(), ontvanger, niveau, csb_id, orgaan_id, versie, bron, tekst, docx, gebruiker_id, db.nu())).lastrowid
        db.log(con, gebruiker_id, None, "sjabloon opgeslagen",
               {"code": code, "titel": titel, "niveau": niveau, "csb_id": csb_id, "orgaan_id": orgaan_id, "versie": versie, "bron": bron})
    return sid


def versies(con, code, niveau, csb_id, orgaan_id):
    waar, args = _scope_waar(niveau, csb_id, orgaan_id)
    return con.execute(f"SELECT s.id, s.versie, s.bron, s.actief, s.titel, s.op, g.gebruikersnaam FROM sjabloon s "
                       f"LEFT JOIN gebruiker g ON g.id=s.door WHERE code=? AND {waar} ORDER BY versie DESC", [code, *args]).fetchall()


def activeer(con, sjabloon_id: int, gebruiker_id: int):
    r = con.execute("SELECT * FROM sjabloon WHERE id=?", (sjabloon_id,)).fetchone()
    if r is None:
        raise SjabloonFout("Versie niet gevonden.")
    waar, args = _scope_waar(r["niveau"], r["csb_id"], r["orgaan_id"])
    with db.transactie(con):
        con.execute(f"UPDATE sjabloon SET actief=0 WHERE code=? AND {waar}", [r["code"], *args])
        con.execute("UPDATE sjabloon SET actief=1 WHERE id=?", (sjabloon_id,))
        db.log(con, gebruiker_id, None, "sjabloonversie teruggezet", {"code": r["code"], "niveau": r["niveau"], "versie": r["versie"]})


def uitzetten(con, code, niveau, csb_id, orgaan_id, gebruiker_id):
    """Eigen versie op dit niveau uitzetten: dan geldt weer het niveau erboven (of de standaard)."""
    waar, args = _scope_waar(niveau, csb_id, orgaan_id)
    with db.transactie(con):
        n = con.execute(f"UPDATE sjabloon SET actief=0 WHERE code=? AND {waar}", [code, *args]).rowcount
        db.log(con, gebruiker_id, None, "sjabloon uitgezet", {"code": code, "niveau": niveau, "csb_id": csb_id, "orgaan_id": orgaan_id})
    return n


def mag_beheren(con, gebruiker, niveau, csb_id, orgaan_id) -> bool:
    if gebruiker["is_appbeheerder"]:
        return True
    if niveau == "csb":
        return auth.mag(auth.rol_voor_csb(con, gebruiker, csb_id), "beheerder")
    if niveau == "orgaan":
        return auth.mag(auth.rol_voor_orgaan(con, gebruiker, orgaan_id), "beheerder")
    return False

