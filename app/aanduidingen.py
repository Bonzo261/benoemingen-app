"""Register van aanduidingen (partijnamen) en logo's, per orgaan.

Het centraal stembureau houdt een register bij van aanduidingen van politieke groeperingen:
artikel G 3 van de Kieswet voor de gemeenteraad, G 2 voor provinciale staten, G 2a voor het
algemeen bestuur van een waterschap en G 1 voor de Tweede Kamer. Besluiten tot registratie en
schrapping worden bekendgemaakt in het gemeenteblad (of provinciaal blad, waterschapsblad,
Staatscourant). Een aanduiding wordt onder meer geschrapt als bij de laatste verkiezing geen
geldige kandidatenlijst met die aanduiding is ingeleverd (zevende lid, onder d).

Controles (lengte, gelijkenis, logo-eisen) geven alleen waarschuwingen; ze blokkeren niets.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import io
import json
import re
import unicodedata
from datetime import date, datetime, timedelta

from . import db, handtekening

# ------------------------------------------------------------------ wettelijke kaders per soort verkiezing

ARTIKEL = {"GR": "artikel G 3", "PS": "artikel G 2", "AB": "artikel G 2a", "TK": "artikel G 1", "EP": "artikel G 1"}
BLAD = {"GR": "het gemeenteblad", "PS": "het provinciaal blad", "AB": "het waterschapsblad", "TK": "de Staatscourant",
        "EP": "de Staatscourant"}
WAARBORGSOM = {"GR": "112,50", "PS": "225,00", "AB": "225,00"}  # euro; nagaan bij elke verkiezing
MAX_TEKENS = 35  # vierde lid, onder d

SCHRAPGRONDEN = {
    "a": "de politieke groepering heeft opgehouden te bestaan",
    "b": "de politieke groepering heeft verzocht om schrapping",
    "c": "de politieke groepering is bij onherroepelijke rechterlijke uitspraak verboden verklaard en ontbonden",
    "d": "bij de laatst gehouden verkiezing is geen geldige kandidatenlijst ingeleverd waarboven deze aanduiding is geplaatst",
}

# Dagen tussen de uiterste dag voor een registratieverzoek en de dag van stemming:
# kandidaatstelling is de 44e dag voor de stemming, het verzoek moet uiterlijk de 42e dag
# voor de kandidaatstelling binnen zijn (GR 2026: 22 december 2025 voor 18 maart 2026).
DAGEN_VOOR_STEMMING = 44 + 42

# Eisen aan het logo: standaard die van de regeling van 2022 (JPEG, 300 dpi, breedte 220-443 px,
# hoogte hoogstens 112 px). Per orgaan aan te passen, want de regels verschillen per verkiezing.
LOGO_STANDAARD = {"formaten": "jpeg", "dpi": 300, "min_breedte": 220, "max_breedte": 443, "max_hoogte": 112}
LOGO_MAX_BYTES = 10 * 1024 * 1024

VELDEN = [  # (kolom, omschrijving) voor invoer en import
    ("nr", "Nummer in het register"),
    ("aanduiding", "Aanduiding (partijnaam)"),
    ("statutaire_naam", "Statutaire naam van de vereniging"),
    ("vestigingsplaats", "Statutaire vestigingsplaats"),
    ("adres", "Adres van de vereniging"),
    ("kvk", "KvK-nummer"),
    ("gemachtigde", "Gemachtigde"),
    ("gemachtigde_adres", "Adres gemachtigde"),
    ("gemachtigde_contact", "E-mail of telefoon gemachtigde"),
    ("pv_gemachtigde", "Plaatsvervangend gemachtigde"),
    ("pv_gemachtigde_adres", "Adres plaatsvervangend gemachtigde"),
    ("verzoek_datum", "Datum ontvangst verzoek"),
    ("besluit_datum", "Datum besluit tot registratie"),
    ("publicatie", "Vindplaats bekendmaking (bijv. Gemeenteblad 2025, 12345)"),
    ("waarborgsom_betaald", "Waarborgsom betaald op"),
    ("waarborgsom_terug", "Waarborgsom terugbetaald op"),
    ("logo_besluit_datum", "Datum registratie logo"),
    ("status", "Status (geregistreerd of geschrapt)"),
    ("geschrapt_op", "Geschrapt op"),
    ("schrap_grond", "Grond schrapping (a, b, c of d)"),
    ("toelichting", "Toelichting"),
]
DATUMVELDEN = {"verzoek_datum", "besluit_datum", "waarborgsom_betaald", "waarborgsom_terug", "logo_besluit_datum", "geschrapt_op"}

SYNONIEMEN = {
    "nr": ["nr", "nummer", "volgnummer", "registratienummer", "reg nr", "regnr"],
    "aanduiding": ["aanduiding", "partijnaam", "naam partij", "partij", "naam", "geregistreerde aanduiding"],
    "statutaire_naam": ["statutaire naam", "vereniging", "naam vereniging", "politieke groepering"],
    "vestigingsplaats": ["vestigingsplaats", "gevestigd te", "statutaire zetel", "zetel"],
    "adres": ["adres", "adres vereniging", "postadres"],
    "kvk": ["kvk", "kvk nummer", "kvk-nummer", "kamer van koophandel"],
    "gemachtigde": ["gemachtigde", "naam gemachtigde"],
    "gemachtigde_adres": ["adres gemachtigde"],
    "gemachtigde_contact": ["email gemachtigde", "e-mail gemachtigde", "telefoon gemachtigde", "contact gemachtigde", "e-mail", "email"],
    "pv_gemachtigde": ["plaatsvervangend gemachtigde", "plv gemachtigde", "plv. gemachtigde", "pv gemachtigde", "vervanger gemachtigde"],
    "pv_gemachtigde_adres": ["adres plaatsvervangend gemachtigde", "adres plv gemachtigde"],
    "verzoek_datum": ["datum verzoek", "verzoek ontvangen", "ontvangen op", "datum ontvangst"],
    "besluit_datum": ["datum besluit", "datum registratie", "geregistreerd op", "besluit"],
    "publicatie": ["publicatie", "gemeenteblad", "vindplaats", "bekendmaking"],
    "waarborgsom_betaald": ["waarborgsom betaald", "waarborgsom", "datum betaling"],
    "waarborgsom_terug": ["waarborgsom terug", "waarborgsom terugbetaald", "terugbetaald"],
    "logo_besluit_datum": ["logo", "datum logo", "logo geregistreerd"],
    "status": ["status"],
    "geschrapt_op": ["geschrapt op", "datum schrapping", "doorgehaald op"],
    "schrap_grond": ["grond schrapping", "reden schrapping", "schrapgrond"],
    "toelichting": ["toelichting", "opmerking", "opmerkingen"],
}


class RegisterFout(ValueError):
    pass


# ------------------------------------------------------------------ hulpfuncties

def normaliseer(naam: str) -> str:
    """Voor vergelijken: zonder accenten, hoofdletters, leestekens en dubbele spaties."""
    s = unicodedata.normalize("NFKD", naam or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def lees_datum(waarde) -> str:
    """Datum uit een formulier of importbestand naar JJJJ-MM-DD; leeg als het niet lukt."""
    if waarde is None or waarde == "":
        return ""
    if isinstance(waarde, datetime):
        return waarde.date().isoformat()
    if isinstance(waarde, date):
        return waarde.isoformat()
    s = str(waarde).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return ""


def uiterste_verzoekdatum(verkiezingsdatum: str) -> str:
    if not verkiezingsdatum:
        return ""
    return (date.fromisoformat(verkiezingsdatum) - timedelta(days=DAGEN_VOOR_STEMMING)).isoformat()


def log(con, orgaan_id, gebruiker_id, wat, aanduiding_id=None, details=None):
    con.execute("INSERT INTO aanduiding_log (orgaan_id, aanduiding_id, gebruiker_id, op, wat, details) VALUES (?,?,?,?,?,?)",
                (orgaan_id, aanduiding_id, gebruiker_id, db.nu(), wat, json.dumps(details or {}, ensure_ascii=False)))


def volgend_nr(con, orgaan_id) -> int:
    return (con.execute("SELECT MAX(nr) FROM aanduiding WHERE orgaan_id=?", (orgaan_id,)).fetchone()[0] or 0) + 1


# ------------------------------------------------------------------ waarschuwingen (blokkeren niet)

def waarschuwingen_aanduiding(con, orgaan_id, naam: str, eigen_id=None) -> list[str]:
    uit = []
    if len(naam) > MAX_TEKENS:
        uit.append(f"De aanduiding telt {len(naam)} tekens. De Kieswet staat er hoogstens {MAX_TEKENS} toe "
                   "(vierde lid, onder d); een langere aanduiding wordt geweigerd.")
    n = normaliseer(naam)
    for r in con.execute("SELECT id, nr, aanduiding FROM aanduiding WHERE orgaan_id=? AND status='geregistreerd'", (orgaan_id,)):
        if r["id"] == eigen_id:
            continue
        m = normaliseer(r["aanduiding"])
        if m == n:
            uit.append(f"Staat al in het register als nr. {r['nr']} ({r['aanduiding']}).")
        elif difflib.SequenceMatcher(None, m, n).ratio() >= 0.85 or (len(m) > 3 and len(n) > 3 and (m in n or n in m)):
            uit.append(f"Lijkt op nr. {r['nr']} ({r['aanduiding']}). Ga na of verwarring te duchten is (vierde lid, onder b).")
    return uit


def logo_eisen(con, orgaan_id) -> dict:
    r = con.execute("SELECT * FROM register_instelling WHERE orgaan_id=?", (orgaan_id,)).fetchone()
    if r is None:
        return dict(LOGO_STANDAARD)
    return {k: r[k] for k in LOGO_STANDAARD}


def bewaar_logo_eisen(con, orgaan_id, eisen: dict, gebruiker_id):
    e = dict(LOGO_STANDAARD)
    e["formaten"] = ",".join(x.strip().lower() for x in str(eisen.get("formaten", "jpeg")).split(",") if x.strip()) or "jpeg"
    for k in ("dpi", "min_breedte", "max_breedte", "max_hoogte"):
        try:
            e[k] = max(0, int(str(eisen.get(k, "")).strip() or 0))
        except ValueError:
            raise RegisterFout("Vul bij de logo-eisen hele getallen in (0 = geen eis).") from None
    with db.transactie(con):
        con.execute("INSERT INTO register_instelling (orgaan_id, formaten, dpi, min_breedte, max_breedte, max_hoogte) "
                    "VALUES (?,?,?,?,?,?) ON CONFLICT(orgaan_id) DO UPDATE SET formaten=excluded.formaten, dpi=excluded.dpi, "
                    "min_breedte=excluded.min_breedte, max_breedte=excluded.max_breedte, max_hoogte=excluded.max_hoogte",
                    (orgaan_id, e["formaten"], e["dpi"], e["min_breedte"], e["max_breedte"], e["max_hoogte"]))
        log(con, orgaan_id, gebruiker_id, "logo-eisen gewijzigd", details=e)


def controleer_logo(data: bytes, eisen: dict) -> tuple[list[str], dict]:
    """(waarschuwingen, eigenschappen). Weigert alleen bestanden die geen afbeelding zijn."""
    from PIL import Image, UnidentifiedImageError

    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except (UnidentifiedImageError, OSError):
        raise RegisterFout("Dit bestand is geen afbeelding die de app kan lezen. Upload een JPEG of PNG.") from None
    fmt = (im.format or "").lower()
    b, h = im.size
    dpi = im.info.get("dpi")
    dpi_x = round(float(dpi[0])) if dpi else None
    eig = {"formaat": fmt.upper(), "breedte": b, "hoogte": h, "dpi": dpi_x, "kleur": im.mode, "bytes": len(data)}
    w = []
    formaten = [x for x in (eisen.get("formaten") or "").split(",") if x]
    if formaten and fmt not in formaten and not (fmt == "jpeg" and "jpg" in formaten):
        w.append(f"Het bestand is {fmt.upper() or 'onbekend'}; gevraagd is {', '.join(x.upper() for x in formaten)}.")
    if eisen.get("dpi") and dpi_x != eisen["dpi"]:
        w.append(f"De resolutie is {dpi_x or 'niet vastgelegd'} dpi; gevraagd is {eisen['dpi']} dpi.")
    if eisen.get("min_breedte") and b < eisen["min_breedte"]:
        w.append(f"Het logo is {b} pixels breed; minimaal {eisen['min_breedte']}.")
    if eisen.get("max_breedte") and b > eisen["max_breedte"]:
        w.append(f"Het logo is {b} pixels breed; hoogstens {eisen['max_breedte']}.")
    if eisen.get("max_hoogte") and h > eisen["max_hoogte"]:
        w.append(f"Het logo is {h} pixels hoog; hoogstens {eisen['max_hoogte']}.")
    return w, eig


MIME = {"jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif", "bmp": "image/bmp", "tiff": "image/tiff", "webp": "image/webp"}


# ------------------------------------------------------------------ opslaan, schrappen, vernietigen

def opslaan(con, orgaan_id, velden: dict, gebruiker_id, aanduiding_id=None) -> tuple[int, list[str]]:
    naam = (velden.get("aanduiding") or "").strip()
    if not naam:
        raise RegisterFout("Vul de aanduiding in.")
    waarden = {}
    for k, _ in VELDEN:
        if k in ("status", "geschrapt_op", "schrap_grond"):
            continue
        v = velden.get(k)
        if v is None:
            continue
        if k in DATUMVELDEN:
            v = lees_datum(v)
        elif k == "nr":
            v = int(v) if str(v).strip().isdigit() else None
        else:
            v = str(v).strip()
        waarden[k] = v
    waarden["aanduiding"] = naam
    w = waarschuwingen_aanduiding(con, orgaan_id, naam, aanduiding_id)
    with db.transactie(con):
        if aanduiding_id is None:
            if not waarden.get("nr"):
                waarden["nr"] = volgend_nr(con, orgaan_id)
            elif con.execute("SELECT 1 FROM aanduiding WHERE orgaan_id=? AND nr=?", (orgaan_id, waarden["nr"])).fetchone():
                raise RegisterFout(f"Nummer {waarden['nr']} is al in gebruik.")
            kol = ", ".join(waarden)
            aanduiding_id = con.execute(
                f"INSERT INTO aanduiding (orgaan_id, {kol}, aangemaakt, gewijzigd) VALUES (?, {', '.join('?' * len(waarden))}, ?, ?)",
                (orgaan_id, *waarden.values(), db.nu(), db.nu())).lastrowid
            log(con, orgaan_id, gebruiker_id, "aanduiding geregistreerd", aanduiding_id, {"aanduiding": naam, "nr": waarden["nr"]})
        else:
            oud = con.execute("SELECT * FROM aanduiding WHERE id=? AND orgaan_id=?", (aanduiding_id, orgaan_id)).fetchone()
            if oud is None:
                raise RegisterFout("Registratie niet gevonden.")
            if waarden.get("nr") is None:
                waarden.pop("nr", None)
            elif waarden["nr"] != oud["nr"] and con.execute(
                    "SELECT 1 FROM aanduiding WHERE orgaan_id=? AND nr=? AND id<>?", (orgaan_id, waarden["nr"], aanduiding_id)).fetchone():
                raise RegisterFout(f"Nummer {waarden['nr']} is al in gebruik.")
            gewijzigd = {k: [oud[k], v] for k, v in waarden.items() if (oud[k] or "") != (v or "")}
            if gewijzigd:
                con.execute(f"UPDATE aanduiding SET {', '.join(k + '=?' for k in waarden)}, gewijzigd=? WHERE id=?",
                            (*waarden.values(), db.nu(), aanduiding_id))
                wat = "aanduiding gewijzigd" if "aanduiding" in gewijzigd else "gegevens gewijzigd"
                log(con, orgaan_id, gebruiker_id, wat, aanduiding_id, {"aanduiding": naam, "wijzigingen": gewijzigd})
    return aanduiding_id, w


def zet_logo(con, aanduiding_id, data: bytes, bestandsnaam: str, besluit_datum: str, gebruiker_id) -> list[str]:
    a = con.execute("SELECT * FROM aanduiding WHERE id=?", (aanduiding_id,)).fetchone()
    if not data:
        raise RegisterFout("Kies een logobestand.")
    if len(data) > LOGO_MAX_BYTES:
        raise RegisterFout("Het logobestand is groter dan 10 MB.")
    w, eig = controleer_logo(data, logo_eisen(con, a["orgaan_id"]))
    fmt = eig["formaat"].lower()
    with db.transactie(con):
        con.execute("UPDATE aanduiding SET logo=?, logo_naam=?, logo_mime=?, logo_besluit_datum=?, logo_eigenschappen=?, gewijzigd=? "
                    "WHERE id=?", (data, bestandsnaam or f"logo.{fmt}", MIME.get(fmt, "application/octet-stream"),
                                   lees_datum(besluit_datum), json.dumps(eig), db.nu(), aanduiding_id))
        log(con, a["orgaan_id"], gebruiker_id, "logo vastgelegd", aanduiding_id,
            {"aanduiding": a["aanduiding"], "eigenschappen": eig, "waarschuwingen": w})
    return w


def verwijder_logo(con, aanduiding_id, gebruiker_id):
    a = con.execute("SELECT * FROM aanduiding WHERE id=?", (aanduiding_id,)).fetchone()
    with db.transactie(con):
        con.execute("UPDATE aanduiding SET logo=NULL, logo_naam='', logo_mime='', logo_besluit_datum='', logo_eigenschappen='' "
                    "WHERE id=?", (aanduiding_id,))
        log(con, a["orgaan_id"], gebruiker_id, "logo verwijderd", aanduiding_id, {"aanduiding": a["aanduiding"]})


def schrap(con, aanduiding_id, grond: str, datum: str, toelichting: str, gebruiker_id):
    if grond not in SCHRAPGRONDEN:
        raise RegisterFout("Kies de grond voor schrapping.")
    d = lees_datum(datum)
    if not d:
        raise RegisterFout("Vul de datum van schrapping in.")
    a = con.execute("SELECT * FROM aanduiding WHERE id=?", (aanduiding_id,)).fetchone()
    if a["status"] == "geschrapt":
        raise RegisterFout("Deze aanduiding is al geschrapt.")
    with db.transactie(con):
        con.execute("UPDATE aanduiding SET status='geschrapt', geschrapt_op=?, schrap_grond=?, schrap_toelichting=?, gewijzigd=? "
                    "WHERE id=?", (d, grond, toelichting, db.nu(), aanduiding_id))
        log(con, a["orgaan_id"], gebruiker_id, "aanduiding geschrapt", aanduiding_id,
            {"aanduiding": a["aanduiding"], "grond": grond, "datum": d, "toelichting": toelichting})


def herstel(con, aanduiding_id, gebruiker_id, toelichting=""):
    """Schrapping ongedaan maken (bijv. na een vergissing of een gegrond beroep)."""
    a = con.execute("SELECT * FROM aanduiding WHERE id=?", (aanduiding_id,)).fetchone()
    with db.transactie(con):
        con.execute("UPDATE aanduiding SET status='geregistreerd', geschrapt_op='', schrap_grond='', schrap_toelichting='', "
                    "gewijzigd=? WHERE id=?", (db.nu(), aanduiding_id))
        log(con, a["orgaan_id"], gebruiker_id, "schrapping ongedaan gemaakt", aanduiding_id,
            {"aanduiding": a["aanduiding"], "toelichting": toelichting})


def vernietig(con, aanduiding_id, bevestiging: str, gebruiker_id):
    """Na onherroepelijke schrapping: verzoek en stukken vernietigen (achtste lid).

    Er blijft één logregel zonder persoonsgegevens over; logregels met namen van gemachtigden gaan weg.
    """
    a = con.execute("SELECT * FROM aanduiding WHERE id=?", (aanduiding_id,)).fetchone()
    if a["status"] != "geschrapt":
        raise RegisterFout("Alleen een geschrapte registratie kan worden vernietigd.")
    if (bevestiging or "").strip() != a["aanduiding"]:
        raise RegisterFout(f"Typ ter bevestiging precies de aanduiding: {a['aanduiding']}")
    with db.transactie(con):
        con.execute("DELETE FROM aanduiding_log WHERE aanduiding_id=?", (aanduiding_id,))
        con.execute("DELETE FROM deelname WHERE aanduiding_id=?", (aanduiding_id,))
        con.execute("DELETE FROM aanduiding WHERE id=?", (aanduiding_id,))
        log(con, a["orgaan_id"], gebruiker_id, "registratie vernietigd", None,
            {"nr": a["nr"], "aanduiding": a["aanduiding"], "geschrapt_op": a["geschrapt_op"], "grond": a["schrap_grond"]})
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")


# ------------------------------------------------------------------ controle na een verkiezing

def controle(con, periode_id: int) -> dict:
    """Vergelijkt het register met de kandidatenlijsten van een ingelezen verkiezing.

    Geeft per geregistreerde aanduiding een advies. Alleen registraties waarvan het verzoek uiterlijk
    op de uiterste dag binnen was, telden mee voor deze verkiezing.
    """
    p = con.execute("SELECT * FROM periode WHERE id=?", (periode_id,)).fetchone()
    # een lijstengroep heeft meer lijsten met hetzelfde nummer en dezelfde aanduiding: één keer meetellen
    lijsten = con.execute("SELECT nr, MIN(naam) AS naam FROM lijst WHERE periode_id=? GROUP BY nr ORDER BY nr", (periode_id,)).fetchall()
    uiterste = uiterste_verzoekdatum(p["verkiezingsdatum"])
    norm_lijsten = [(l["nr"], l["naam"], normaliseer(l["naam"])) for l in lijsten]
    regels, gebruikte = [], set()
    for a in con.execute("SELECT * FROM aanduiding WHERE orgaan_id=? AND status='geregistreerd' ORDER BY nr", (p["orgaan_id"],)):
        n = normaliseer(a["aanduiding"])
        exact = [l for l in norm_lijsten if l[2] == n]
        deel = [l for l in norm_lijsten if l[2] != n and n and re.search(rf"(^| ){re.escape(n)}( |$)", l[2])]
        r = {"a": a, "lijsten": exact or deel, "soort": "", "advies": "", "waarborgsom": ""}
        datum = a["verzoek_datum"] or a["besluit_datum"]
        if exact:
            r["soort"], r["advies"] = "meegedaan", f"Heeft meegedaan als lijst {', '.join(str(l[0]) for l in exact)}. Blijft in het register."
            gebruikte.update(l[0] for l in exact)
            if a["waarborgsom_betaald"] and not a["waarborgsom_terug"]:
                r["waarborgsom"] = "De waarborgsom voor de registratie kan worden terugbetaald (tweede lid)."
        elif deel:
            r["soort"] = "controleren"
            r["advies"] = (f"Komt voor in de samengestelde aanduiding van lijst {', '.join(f'{l[0]} ({l[1]})' for l in deel)}. "
                           "Ga na of daarmee een geldige kandidatenlijst met deze aanduiding is ingeleverd.")
            gebruikte.update(l[0] for l in deel)
        elif uiterste and datum and datum > uiterste:
            r["soort"] = "te_laat"
            r["advies"] = (f"Het verzoek kwam na de uiterste dag ({uiterste[8:10]}-{uiterste[5:7]}-{uiterste[:4]}) binnen en gold daarom nog niet voor deze verkiezing. "
                           "Niet schrappen.")
        else:
            r["soort"] = "schrappen"
            r["advies"] = ("Geen kandidatenlijst met deze aanduiding in de ingelezen verkiezing. Advies: schrappen op grond van "
                           f"{ARTIKEL.get(p['categorie'], 'het register-artikel')}, zevende lid, onder d, als vaststaat dat geen "
                           "geldige kandidatenlijst met deze aanduiding is ingeleverd.")
            if not datum:
                r["advies"] += " Let op: de datum van het verzoek ontbreekt; ga na of de registratie al voor deze verkiezing gold."
        regels.append(r)
    onbekend = [{"nr": l[0], "naam": l[1]} for l in norm_lijsten if l[0] not in gebruikte and l[1]]
    return {"periode": p, "regels": regels, "onbekend": onbekend, "uiterste": uiterste,
            "aantal_schrappen": sum(1 for r in regels if r["soort"] == "schrappen"),
            "aantal_controleren": sum(1 for r in regels if r["soort"] == "controleren")}


# ------------------------------------------------------------------ inlezen van een bestaand register

def lees_tabel(data: bytes, bestandsnaam: str) -> tuple[list[str], list[list[str]]]:
    """Kolomkoppen en rijen uit CSV of Excel (.xlsx). De eerste niet-lege rij geldt als kop."""
    naam = (bestandsnaam or "").lower()
    rijen: list[list] = []
    if data[:4] == b"PK\x03\x04" or naam.endswith(".xlsx"):
        from openpyxl import load_workbook

        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise RegisterFout("Dit Excel-bestand kan niet worden gelezen. Sla het op als .xlsx of als CSV.") from None
        ws = wb.worksheets[0]
        for r in ws.iter_rows(values_only=True):
            rijen.append(["" if v is None else (v.date().isoformat() if isinstance(v, datetime) else str(v).strip()) for v in r])
    elif naam.endswith(".xls"):
        raise RegisterFout("Het oude Excel-formaat (.xls) wordt niet ondersteund. Sla het bestand op als .xlsx of als CSV.")
    else:
        for codering in ("utf-8-sig", "cp1252"):
            try:
                tekst = data.decode(codering)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(tekst[:4096], delimiters=";,\t|")
        except csv.Error:
            class dialect(csv.excel):  # noqa: N801
                delimiter = ";" if tekst.count(";") > tekst.count(",") else ","
        rijen = [[c.strip() for c in r] for r in csv.reader(io.StringIO(tekst), dialect)]
    rijen = [r for r in rijen if any(str(c).strip() for c in r)]
    if len(rijen) < 2:
        raise RegisterFout("Het bestand bevat geen kopregel met daaronder gegevens.")
    kop = [str(c).strip() or f"kolom {i + 1}" for i, c in enumerate(rijen[0])]
    breedte = len(kop)
    return kop, [list(r[:breedte]) + [""] * (breedte - len(r)) for r in rijen[1:]]


def raad_toewijzing(kop: list[str]) -> dict[int, str]:
    """Kolomnummer -> veld, op basis van de kolomkoppen."""
    uit, gebruikt = {}, set()
    for i, k in enumerate(kop):
        nk = normaliseer(k)
        beste = None
        for veld, syn in SYNONIEMEN.items():
            if veld in gebruikt:
                continue
            if nk in [normaliseer(s) for s in syn] or nk == normaliseer(veld):
                beste = veld
                break
        if beste:
            uit[i] = beste
            gebruikt.add(beste)
    return uit


def importeer(con, orgaan_id, kop, rijen, toewijzing: dict[int, str], bestaand: str, gebruiker_id) -> dict:
    """bestaand: 'overslaan' of 'bijwerken' (alleen lege velden aanvullen)."""
    if "aanduiding" not in toewijzing.values():
        raise RegisterFout("Wijs de kolom met de aanduiding (partijnaam) aan.")
    toegevoegd, bijgewerkt, overgeslagen, waarschuwingen = 0, 0, [], []
    for nr_rij, rij in enumerate(rijen, start=2):
        v = {veld: rij[i] for i, veld in toewijzing.items() if i < len(rij)}
        naam = str(v.get("aanduiding", "")).strip()
        if not naam:
            continue
        for d in DATUMVELDEN & set(v):
            if v[d] and not lees_datum(v[d]):
                waarschuwingen.append(f"Regel {nr_rij} ({naam}): datum '{v[d]}' niet herkend; leeg gelaten.")
        bestaat = next((r for r in con.execute("SELECT * FROM aanduiding WHERE orgaan_id=?", (orgaan_id,))
                        if normaliseer(r["aanduiding"]) == normaliseer(naam)), None)
        status = normaliseer(v.get("status", ""))
        geschrapt = status.startswith("geschrapt") or status.startswith("doorgehaald") or bool(lees_datum(v.get("geschrapt_op")))
        if bestaat is not None:
            if bestaand != "bijwerken":
                overgeslagen.append(naam)
                continue
            aanvul = {k: x for k, x in v.items()
                      if k in bestaat.keys() and k not in ("nr", "aanduiding", "status") and x and not bestaat[k]}
            if aanvul:
                aanvul["aanduiding"] = bestaat["aanduiding"]
                opslaan(con, orgaan_id, aanvul, gebruiker_id, bestaat["id"])
                bijgewerkt += 1
            continue
        if v.get("nr") and str(v["nr"]).strip().isdigit() and con.execute(
                "SELECT 1 FROM aanduiding WHERE orgaan_id=? AND nr=?", (orgaan_id, int(str(v["nr"]).strip()))).fetchone():
            waarschuwingen.append(f"Regel {nr_rij} ({naam}): nummer {v['nr']} is al in gebruik; een nieuw nummer gekozen.")
            v["nr"] = ""
        aid, w = opslaan(con, orgaan_id, v, gebruiker_id)
        waarschuwingen += [f"Regel {nr_rij} ({naam}): {x}" for x in w]
        if geschrapt:
            grond = str(v.get("schrap_grond", "")).strip().lower()[:1]
            with db.transactie(con):
                con.execute("UPDATE aanduiding SET status='geschrapt', geschrapt_op=?, schrap_grond=? WHERE id=?",
                            (lees_datum(v.get("geschrapt_op")) or "", grond if grond in SCHRAPGRONDEN else "", aid))
        toegevoegd += 1
    with db.transactie(con):
        log(con, orgaan_id, gebruiker_id, "register ingelezen",
            details={"toegevoegd": toegevoegd, "bijgewerkt": bijgewerkt, "overgeslagen": len(overgeslagen)})
    return {"toegevoegd": toegevoegd, "bijgewerkt": bijgewerkt, "overgeslagen": overgeslagen, "waarschuwingen": waarschuwingen}


def voorbeeld_csv() -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([o for _, o in VELDEN])
    w.writerow(["1", "Lokaal Vooruit", "Vereniging Lokaal Vooruit Juinen", "Juinen", "Dorpsstraat 1, 9100 AA Juinen", "12345678",
                "A. de Vries", "Kerkweg 2, 9100 AB Juinen", "a.devries@example.org", "B. Jansen", "Molenweg 3, 9101 AB Juinen",
                "01-12-2021", "08-12-2021", "Gemeenteblad 2021, 123456", "01-12-2021", "", "", "geregistreerd", "", "", ""])
    return ("﻿" + buf.getvalue()).encode("utf-8")


# ------------------------------------------------------------------ velden voor besluiten en publicatie

def context(con, aanduiding_id) -> dict:
    from . import documenten

    a = con.execute("SELECT * FROM aanduiding WHERE id=?", (aanduiding_id,)).fetchone()
    o = con.execute("SELECT * FROM orgaan WHERE id=?", (a["orgaan_id"],)).fetchone()
    c = con.execute("SELECT * FROM csb WHERE id=?", (o["csb_id"],)).fetchone()
    laatste = con.execute("SELECT * FROM periode WHERE orgaan_id=? ORDER BY verkiezingsdatum DESC LIMIT 1", (o["id"],)).fetchone()
    ld = documenten.lange_datum
    ctx = {x: "" for x in documenten.veldenlijst()}
    ctx.update({
        "csb_naam": c["naam"], "csb_adres": c["adres"], "csb_adres_regel": ", ".join(r.strip() for r in c["adres"].splitlines() if r.strip()),
        "csb_plaats": c["plaats"], "voorzitter": c["voorzitter"], "handtekening": handtekening.afbeelding(con, c["id"]), "orgaan_naam": o["naam"],
        "datum": ld(date.today().isoformat()), "kenmerk": f"REG-{o['domein_id'] or o['id']}-{a['nr']:03d}",
        "aanduiding": a["aanduiding"], "aanduiding_nr": str(a["nr"]), "statutaire_naam": a["statutaire_naam"] or a["aanduiding"],
        "groepering": (a["statutaire_naam"] or a["aanduiding"]) + (f", gevestigd te {a['vestigingsplaats']}" if a["vestigingsplaats"] else ""),
        "vestigingsplaats": a["vestigingsplaats"], "gemachtigde": a["gemachtigde"],
        "pv_gemachtigde_zin": f", met als plaatsvervangend gemachtigde {a['pv_gemachtigde']}" if a["pv_gemachtigde"] else "",
        "verzoek_datum": ld(a["verzoek_datum"]) if a["verzoek_datum"] else "...................",
        "besluit_datum": ld(a["besluit_datum"]) if a["besluit_datum"] else ld(date.today().isoformat()),
        "artikel_register": ARTIKEL.get(o["soort"], "het artikel over het register"),
        "publicatieblad": BLAD.get(o["soort"], "het publicatieblad"),
        "logo_zin": ("Het logo van de politieke groepering wordt eveneens in het register opgenomen."
                     if a["logo"] is not None else ""),
        "geschrapt_op": ld(a["geschrapt_op"]) if a["geschrapt_op"] else "",
        "schrap_letter": a["schrap_grond"], "schrap_grond": SCHRAPGRONDEN.get(a["schrap_grond"], ""),
        "laatste_verkiezing": (f"de verkiezing van de leden van {o['naam']} van {ld(laatste['verkiezingsdatum'])}" if laatste else ""),
        "onderwerp": f"Register van aanduidingen: {a['aanduiding']}",
    })
    if a["schrap_grond"] == "d" and ctx["laatste_verkiezing"]:
        ctx["schrap_grond"] = (f"bij {ctx['laatste_verkiezing']} geen geldige kandidatenlijst is ingeleverd waarboven de aanduiding "
                               f"{a['aanduiding']} is geplaatst")
    return {**ctx, "_a": a, "_o": o, "_c": c}


def publicatie(con, orgaan_id, verkiezingsdatum: str = "", met_gemachtigden: bool = True) -> dict:
    """Gegevens voor de publicatie van het register (stand op een peildatum of voor een verkiezing)."""
    uiterste = uiterste_verzoekdatum(verkiezingsdatum) if verkiezingsdatum else ""
    rijen = []
    for a in con.execute("SELECT * FROM aanduiding WHERE orgaan_id=? AND status='geregistreerd' ORDER BY nr", (orgaan_id,)):
        datum = a["verzoek_datum"] or a["besluit_datum"]
        if uiterste and datum and datum > uiterste:
            continue
        rijen.append(a)
    return {"rijen": rijen, "uiterste": uiterste, "verkiezingsdatum": verkiezingsdatum, "met_gemachtigden": met_gemachtigden}


def publicatie_docx(con, orgaan_id, pub: dict) -> bytes:
    from docx import Document
    from docx.shared import Cm, Pt

    from . import documenten

    o = con.execute("SELECT * FROM orgaan WHERE id=?", (orgaan_id,)).fetchone()
    c = con.execute("SELECT * FROM csb WHERE id=?", (o["csb_id"],)).fetchone()
    d = Document()
    s = d.sections[0]
    s.page_height, s.page_width = Cm(29.7), Cm(21.0)
    s.left_margin = s.right_margin = Cm(2.0)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Arial", Pt(10)
    from docx.shared import RGBColor

    kopje = d.add_paragraph()
    r = kopje.add_run(f"Register van aanduidingen – {o['naam']}")
    r.bold, r.font.size, r.font.color.rgb = True, Pt(15), RGBColor(0, 0, 0)
    p = d.add_paragraph()
    p.add_run(c["naam"]).bold = True
    if pub["verkiezingsdatum"]:
        d.add_paragraph(f"Geregistreerde aanduidingen die gelden voor de verkiezing van {documenten.lange_datum(pub['verkiezingsdatum'])}"
                        f" (verzoek uiterlijk op {documenten.lange_datum(pub['uiterste'])} ontvangen).")
    d.add_paragraph(f"Stand van het register op {documenten.lange_datum(date.today().isoformat())}. Het centraal stembureau houdt "
                    f"dit register bij op grond van {ARTIKEL.get(o['soort'], 'de Kieswet')} van de Kieswet.")
    kop = ["Nr.", "Aanduiding", "Politieke groepering", "Logo"] + (["Gemachtigde", "Plv. gemachtigde"] if pub["met_gemachtigden"] else [])
    t = d.add_table(rows=1, cols=len(kop))
    t.style = "Table Grid"
    for i, k in enumerate(kop):
        t.rows[0].cells[i].text = k
        t.rows[0].cells[i].paragraphs[0].runs[0].bold = True
    for a in pub["rijen"]:
        cel = t.add_row().cells
        groep = a["statutaire_naam"] + (f", {a['vestigingsplaats']}" if a["vestigingsplaats"] else "")
        waarden = [str(a["nr"]), a["aanduiding"], groep, ""]
        if pub["met_gemachtigden"]:
            waarden += [a["gemachtigde"], a["pv_gemachtigde"]]
        for i, w in enumerate(waarden):
            cel[i].text = w or ""
        if a["logo"] is not None:
            _plaats_logo(cel[3].paragraphs[0], a["logo"], Cm(1.3))
    breedtes = [1.1, 4.6, 3.9, 1.5, 3.0, 3.0] if pub["met_gemachtigden"] else [1.1, 7.0, 7.0, 1.9]
    t.autofit = False
    for i, kol in enumerate(t.columns):
        kol.width = Cm(breedtes[i])
    for rij in t.rows:
        for i, cel in enumerate(rij.cells):
            cel.width = Cm(breedtes[i])
    if not pub["rijen"]:
        d.add_paragraph("Er staan geen aanduidingen in het register.")
    d.add_paragraph()
    d.add_paragraph(f"{c['plaats']}, {documenten.lange_datum(date.today().isoformat())}")
    d.add_paragraph("De voorzitter van het centraal stembureau,")
    d.add_paragraph(c["voorzitter"])
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def logo_voor_document(data: bytes) -> bytes | None:
    """Logo als PNG of JPEG voor in een Word-bestand (andere formaten worden omgezet)."""
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(data))
        if (im.format or "").upper() in ("PNG", "JPEG"):
            return data
        buf = io.BytesIO()
        im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB").save(buf, "PNG")
        return buf.getvalue()
    except Exception:  # noqa: BLE001 - een onleesbaar logo komt er gewoon niet in
        return None


def _plaats_logo(paragraaf, data: bytes, breedte):
    beeld = logo_voor_document(data)
    if beeld is not None:
        paragraaf.add_run().add_picture(io.BytesIO(beeld), width=breedte)


def bestandsnaam_logo(a, nummer: str = "") -> str:
    """Bijv. 03_lokaal_vooruit.jpg. Het nummer is het registernummer of het lijstnummer."""
    ext = {"image/jpeg": "jpg", "image/png": "png"}.get(a["logo_mime"], (a["logo_naam"].rsplit(".", 1) + ["bin"])[1].lower())
    slug = re.sub(r"[^a-z0-9]+", "_", normaliseer(a["aanduiding"])).strip("_")[:50] or "logo"
    return f"{nummer}_{slug}.{ext}" if nummer else f"{slug}.{ext}"


def logos_zip(con, orgaan_id, pub: dict) -> bytes:
    """De geregistreerde logo's (originele bestanden) met een overzicht, bijvoorbeeld voor de website."""
    import zipfile

    buf = io.BytesIO()
    regels = [["nr", "aanduiding", "bestand", "datum registratie logo", "sha256"]]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for a in pub["rijen"]:
            if a["logo"] is None:
                continue
            naam = bestandsnaam_logo(a, f"{a['nr']:02d}")
            z.writestr(f"logos/{naam}", a["logo"])
            regels.append([a["nr"], a["aanduiding"], naam, a["logo_besluit_datum"], hashlib.sha256(a["logo"]).hexdigest()])
        tekst = io.StringIO()
        csv.writer(tekst, delimiter=";").writerows(regels)
        z.writestr("overzicht.csv", "\ufeff" + tekst.getvalue())
    return buf.getvalue()


def publicatie_csv(pub: dict) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    kop = ["nr", "aanduiding", "statutaire naam", "vestigingsplaats", "logo", "datum registratie"]
    if pub["met_gemachtigden"]:
        kop += ["gemachtigde", "plaatsvervangend gemachtigde"]
    w.writerow(kop)
    for a in pub["rijen"]:
        r = [a["nr"], a["aanduiding"], a["statutaire_naam"], a["vestigingsplaats"], "ja" if a["logo"] is not None else "",
             a["besluit_datum"]]
        if pub["met_gemachtigden"]:
            r += [a["gemachtigde"], a["pv_gemachtigde"]]
        w.writerow(r)
    return ("﻿" + buf.getvalue()).encode("utf-8")
