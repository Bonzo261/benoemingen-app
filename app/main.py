"""Zetelwacht: webapp voor benoemingen en opvolging bij centrale stembureaus (Starlette)."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import time
import zipfile
from datetime import date
from functools import wraps
from urllib.parse import quote

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from . import logboek as logmod
from . import aanduidingen, auth, backup, brieven, db, deelname, documenten, eml, extern, handtekening, opmaak, register, sjablonen, meldingen, overzicht, termijnen, versie, voorbeeld, wordbrief

HIER = os.path.dirname(__file__)


def _prefix(waarde: str) -> str:
    """Submap waaronder de app draait, bijv. '/benoemingen'. Leeg = hoofdmap van het domein."""
    w = (waarde or "").strip().strip("/")
    return "/" + w if w else ""


PREFIX = _prefix(os.environ.get("BENOEMINGEN_PREFIX", ""))


def u(pad: str) -> str:
    """Pad binnen de app -> URL voor de browser (met de submap ervoor)."""
    return PREFIX + pad if pad.startswith("/") else pad


HTTPS_AAN = os.environ.get("BENOEMINGEN_HTTPS", "0") == "1"
HTTPS_UITLEG = ("De app staat ingesteld op HTTPS (BENOEMINGEN_HTTPS=1), maar u opent haar via http://. De browser bewaart "
                "het beveiligde sessiecookie dan niet, waardoor inloggen en formulieren niet werken. Open de app via https://, "
                "of zet BENOEMINGEN_HTTPS=0 als u alleen tijdelijk test zonder HTTPS.")


def http_terwijl_https(request: Request) -> bool:
    """Waar als de app HTTPS verwacht, maar het verzoek over http binnenkomt (ook via een proxy: X-Forwarded-Proto)."""
    return HTTPS_AAN and request.url.scheme == "http"


templates = Jinja2Templates(directory=os.path.join(HIER, "templates"))
VERSIE = versie.volledig()
templates.env.globals["P"] = PREFIX
templates.env.globals["VERSIE"] = VERSIE
templates.env.globals["http_terwijl_https"] = http_terwijl_https
templates.env.globals["HTTPS_UITLEG"] = HTTPS_UITLEG
templates.env.filters["datum"] = documenten.lange_datum
templates.env.filters["kort"] = lambda s: (f"{s[8:10]}-{s[5:7]}-{s[0:4]}" if s and len(s) >= 10 else (s or ""))
templates.env.globals["REDENEN"] = register.REDENEN_VACATURE
templates.env.globals["ONVERENIGBAAR"] = register.ONVERENIGBAAR
templates.env.globals["onverenigbaar"] = register.onverenigbaar
templates.env.globals["onverenigbaar_melding"] = register.onverenigbaar_melding
templates.env.globals["orgaanwet"] = register.orgaanwet
templates.env.globals["llabel"] = lambda l, p=None: register.lijst_label(l, register.kieskring_namen(p) if p else {})


def _statische_versies() -> dict:
    """Korte hash per statisch bestand, voor ?v= in de links: na een update haalt de browser het nieuwe bestand op
    in plaats van een oude versie uit de cache."""
    import hashlib
    map_ = os.path.join(HIER, "static")
    return {n: hashlib.sha256(open(os.path.join(map_, n), "rb").read()).hexdigest()[:10]
            for n in os.listdir(map_) if os.path.isfile(os.path.join(map_, n))}


_SV = _statische_versies()
templates.env.globals["sv"] = lambda naam: _SV.get(naam, "")
templates.env.globals["SJABLONEN"] = documenten.SJABLONEN
templates.env.globals["vandaag"] = lambda: date.today().isoformat()

STATUS = {"kandidaat": "kandidaat", "benoemd": "benoemd", "lid": "lid", "niet_aangenomen": "niet aangenomen",
          "niet_toegelaten": "niet toegelaten", "vertrokken": "vertrokken", "open": "open", "aangenomen": "aangenomen",
          "toegelaten": "toegelaten", "vervuld": "vervuld", "geen_opvolger": "geen opvolger",
          "tijdelijk_ontslag": "tijdelijk ontslag", "vervallen": "vervallen", "lopend": "lopend", "afgelopen": "afgelopen"}
templates.env.globals["REDENEN_TIJDELIJK"] = register.REDENEN_TIJDELIJK
templates.env.globals["MAX_TIJDELIJK"] = register.MAX_TIJDELIJK_PER_PERIODE
templates.env.globals["STATUS"] = STATUS


def get_con():
    con = db.connect()
    return con


def secret_key() -> str:
    """De sleutel voor de sessiecookies: uit BENOEMINGEN_SESSIESLEUTEL(_FILE), of anders een bestand in de datamap."""
    if os.environ.get("BENOEMINGEN_SESSIESLEUTEL", "").strip():
        return os.environ["BENOEMINGEN_SESSIESLEUTEL"].strip()
    if os.environ.get("BENOEMINGEN_SESSIESLEUTEL_FILE"):  # bijvoorbeeld een Docker secret
        with open(os.environ["BENOEMINGEN_SESSIESLEUTEL_FILE"]) as f:
            return f.read().strip()
    pad = os.path.join(db.DATA_DIR, "sessiesleutel")
    os.makedirs(db.DATA_DIR, exist_ok=True)
    if not os.path.exists(pad):
        with open(pad, "w") as f:
            f.write(secrets.token_urlsafe(48))
        os.chmod(pad, 0o600)
    with open(pad) as f:
        return f.read().strip()


# ------------------------------------------------------------------ hulpfuncties

def huidige_gebruiker(request: Request, con):
    uid = request.session.get("uid")
    if not uid:
        return None
    return con.execute("SELECT * FROM gebruiker WHERE id=? AND actief=1", (uid,)).fetchone()


def csrf_token(request: Request) -> str:
    t = request.session.get("csrf")
    if not t:
        t = auth.nieuw_token()
        request.session["csrf"] = t
    return t


async def formulier(request: Request):
    f = await request.form()
    if not secrets.compare_digest(str(f.get("csrf", "")), request.session.get("csrf", "")):
        if http_terwijl_https(request):
            raise HTTPException(400, HTTPS_UITLEG)
        raise HTTPException(400, "Het formulier is verlopen. Ga terug, vernieuw de pagina en probeer het opnieuw.")
    return f


def render(request, naam, con, **ctx):
    ctx.setdefault("melding", request.session.pop("melding", None))
    ctx["gebruiker"] = huidige_gebruiker(request, con)
    ctx["csrf"] = csrf_token(request)
    ctx.setdefault("termijn_uitleg", lambda start, dagen: termijnen.uitleg(start, dagen, con))
    return templates.TemplateResponse(request, naam, ctx)


def terug(url, request=None, melding=None, soort="ok"):
    if request is not None and melding:
        request.session["melding"] = [soort, melding]
    return RedirectResponse(u(url), status_code=303)


def met_login(func):
    @wraps(func)
    async def wrapper(request: Request):
        con = get_con()
        try:
            if con.execute("SELECT COUNT(*) FROM gebruiker").fetchone()[0] == 0:
                return RedirectResponse(u("/installeren"), status_code=303)
            g = huidige_gebruiker(request, con)
            if g is None:
                return RedirectResponse(u("/inloggen?naar=" + quote(str(request.url.path))), status_code=303)
            request.state.con, request.state.g = con, g
            return await func(request)
        except (register.RegisterFout, brieven.GeenAdres, sjablonen.SjabloonFout, wordbrief.BriefFout, aanduidingen.RegisterFout, backup.BackupFout, deelname.DeelnameFout,
                ValueError) as e:
            ref = request.headers.get("referer") or "/"
            return terug(ref, request, str(e), "fout")
        finally:
            con.close()
    return wrapper


def vereis_orgaan(request, orgaan_id: int, minimaal: str):
    rol = auth.rol_voor_orgaan(request.state.con, request.state.g, orgaan_id)
    if not auth.mag(rol, minimaal):
        raise HTTPException(403, "U hebt geen rechten voor dit orgaan.")
    return rol


def periode_en_orgaan(request, pid: int, minimaal="lezer"):
    con = request.state.con
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    if p is None:
        raise HTTPException(404, "Zittingsperiode niet gevonden.")
    rol = vereis_orgaan(request, p["orgaan_id"], minimaal)
    o = con.execute("SELECT o.*, c.korte_naam AS csb_naam FROM orgaan o JOIN csb c ON c.id=o.csb_id WHERE o.id=?",
                    (p["orgaan_id"],)).fetchone()
    return p, o, rol


def vereis_wijzigbaar(p):
    if p["status"] != "actief":
        raise register.RegisterFout("Deze zittingsperiode is gearchiveerd en kan alleen worden bekeken. "
                                    "Maak haar eerst weer actief als u iets wilt wijzigen.")


def mag_fn(rol, p):
    """Rechten voor de knoppen: in een gearchiveerde periode alleen bekijken."""
    return lambda m: auth.mag(rol, m) and (p["status"] == "actief" or m == "lezer")


def vereis_appbeheerder(request):
    if not request.state.g["is_appbeheerder"]:
        raise HTTPException(403, "Alleen de applicatiebeheerder kan dit.")


def datum_veld(f, naam) -> str:
    v = str(f.get(naam, "")).strip()
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError:
        raise register.RegisterFout("Vul een geldige datum in.") from None


def kandidaat_naam(k):
    return " ".join(x for x in (k["voorletters"], k["tussenvoegsel"], k["achternaam"]) if x)


templates.env.globals["knaam"] = kandidaat_naam


# ------------------------------------------------------------------ installeren / inloggen

async def installeren(request: Request):
    con = get_con()
    try:
        if con.execute("SELECT COUNT(*) FROM gebruiker").fetchone()[0]:
            return RedirectResponse(u("/"), status_code=303)
        fout = None
        if request.method == "POST":
            f = await formulier(request)
            fout = auth.wachtwoord_eisen(str(f.get("wachtwoord", "")))
            if not fout and f.get("wachtwoord") != f.get("wachtwoord2"):
                fout = "De wachtwoorden zijn niet gelijk."
            if not fout and not str(f.get("gebruikersnaam", "")).strip():
                fout = "Vul een gebruikersnaam in."
            if not fout:
                with db.transactie(con):
                    uid = con.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt)"
                                      " VALUES (?,?,?,1,?)", (str(f["gebruikersnaam"]).strip(), str(f.get("naam") or f["gebruikersnaam"]).strip(),
                                                             auth.hash_wachtwoord(str(f["wachtwoord"])), db.nu())).lastrowid
                    db.log(con, uid, None, "applicatiebeheerder aangemaakt")
                request.session.clear()
                request.session["uid"] = uid
                return terug("/beheer", request, "De applicatiebeheerder is aangemaakt. Maak nu een centraal stembureau aan.")
        return templates.TemplateResponse(request, "installeren.html", {"csrf": csrf_token(request), "fout": fout, "gebruiker": None, "melding": None})
    finally:
        con.close()


async def favicon(request: Request):
    from starlette.responses import FileResponse
    return FileResponse(os.path.join(HIER, "static", "favicon.ico"), media_type="image/x-icon",
                        headers={"Cache-Control": "public, max-age=604800"})


async def inloggen(request: Request):
    con = get_con()
    try:
        if con.execute("SELECT COUNT(*) FROM gebruiker").fetchone()[0] == 0:
            return RedirectResponse(u("/installeren"), status_code=303)
        fout = None
        if request.method == "POST":
            f = await formulier(request)
            naam = str(f.get("gebruikersnaam", "")).strip().lower()
            if logmod.mislukte_pogingen(con, naam) >= 5:
                fout = "Te veel mislukte pogingen. Probeer het over een kwartier opnieuw."
                db.log(con, None, None, "inloggen geblokkeerd", {"gebruikersnaam": naam[:80], "ip": logmod.ip(request)})
            else:
                g = con.execute("SELECT * FROM gebruiker WHERE gebruikersnaam=? AND actief=1", (naam,)).fetchone()
                if g and auth.controleer_wachtwoord(str(f.get("wachtwoord", "")), g["wachtwoord"]):
                    request.session.clear()
                    request.session["uid"] = g["id"]
                    db.log(con, g["id"], None, "ingelogd", {"ip": logmod.ip(request)})
                    naar = str(f.get("naar") or "/")
                    return RedirectResponse(u(naar if naar.startswith("/") and not naar.startswith("//") else "/"), status_code=303)
                db.log(con, g["id"] if g else None, None, "inloggen mislukt",
                       {"gebruikersnaam": naam[:80], "ip": logmod.ip(request),
                        "reden": "wachtwoord" if g else "onbekende of uitgeschakelde gebruikersnaam"})
                await asyncio.sleep(0.5)  # vertraagt raden, zonder de andere gebruikers te laten wachten
                fout = "Gebruikersnaam of wachtwoord klopt niet."
        return templates.TemplateResponse(request, "inloggen.html", {"csrf": csrf_token(request), "fout": fout,
                                          "naar": request.query_params.get("naar", "/"), "gebruiker": None, "melding": None})
    finally:
        con.close()


async def uitloggen(request: Request):
    await formulier(request)
    uid = request.session.get("uid")
    if uid:
        con = get_con()
        try:
            db.log(con, uid, None, "uitgelogd", {"ip": logmod.ip(request)})
        finally:
            con.close()
    request.session.clear()
    return RedirectResponse(u("/inloggen"), status_code=303)


@met_login
async def wachtwoord(request: Request):
    con, g = request.state.con, request.state.g
    fout = None
    if request.method == "POST":
        f = await formulier(request)
        if not auth.controleer_wachtwoord(str(f.get("huidig", "")), g["wachtwoord"]):
            fout = "Het huidige wachtwoord klopt niet."
        else:
            fout = auth.wachtwoord_eisen(str(f.get("nieuw", "")))
            if not fout and f.get("nieuw") != f.get("nieuw2"):
                fout = "De nieuwe wachtwoorden zijn niet gelijk."
        if not fout:
            con.execute("UPDATE gebruiker SET wachtwoord=? WHERE id=?", (auth.hash_wachtwoord(str(f["nieuw"])), g["id"]))
            db.log(con, g["id"], None, "wachtwoord gewijzigd")
            return terug("/", request, "Uw wachtwoord is gewijzigd.")
    return render(request, "wachtwoord.html", con, fout=fout)


# ------------------------------------------------------------------ dashboard

@met_login
async def dashboard(request: Request):
    con, g = request.state.con, request.state.g
    organen = auth.zichtbare_organen(con, g)
    kaarten = []
    for o in organen:
        p = con.execute("SELECT * FROM periode WHERE orgaan_id=? AND status='actief' ORDER BY verkiezingsdatum DESC LIMIT 1",
                        (o["id"],)).fetchone()
        kaart = {"o": o, "p": p}
        if p:
            kaart["van_rechtswege"] = register.verwerk_einde_vervangingen(con, p["id"], date.today().isoformat(), g["id"])
            kaart["vervangingen"] = register.lopende_vervangingen(con, p["id"])
            kaart["leden"] = con.execute("SELECT COUNT(*) FROM kandidaat WHERE periode_id=? AND status='lid'", (p["id"],)).fetchone()[0]
            kaart["benoemingen"] = con.execute(
                "SELECT b.*, k.voorletters, k.tussenvoegsel, k.achternaam FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id "
                "WHERE b.periode_id=? AND b.status IN ('open','aangenomen') ORDER BY b.uiterste_datum", (p["id"],)).fetchall()
            kaart["vacatures"] = con.execute(
                "SELECT v.*, k.voorletters, k.tussenvoegsel, k.achternaam, l.nr FROM vacature v JOIN kandidaat k ON k.id=v.kandidaat_id "
                "JOIN lijst l ON l.id=v.lijst_id WHERE v.periode_id=? AND v.status='open' ORDER BY v.datum", (p["id"],)).fetchall()
            kaart["zonder_adres"] = con.execute(
                "SELECT k.* FROM kandidaat k WHERE k.periode_id=? AND k.status IN ('benoemd','lid') AND NOT EXISTS "
                "(SELECT 1 FROM adres a WHERE a.kandidaat_id=k.id)", (p["id"],)).fetchall()
        kaarten.append(kaart)
    lijst = meldingen.meldingen(con, g, organen)
    return render(request, "dashboard.html", con, kaarten=kaarten, meldingen=meldingen.gegroepeerd(lijst),
                  aantal_meldingen=len(lijst), csb_einde=lambda v: register.termijn_csb(con, v)[0],
                  binnen=lambda datum, dagen: datum <= register.plus_dagen(date.today().isoformat(), dagen))


# ------------------------------------------------------------------ beheer

@met_login
async def beheer(request: Request):
    con, g = request.state.con, request.state.g
    vereis_appbeheerder(request)
    if request.method == "POST":
        f = await formulier(request)
        actie = f.get("actie")
        if actie == "voorbeeld":
            pid = voorbeeld.laad(con, g["id"], f.get("met_benoemingen") == "1", f.get("met_register") == "1")
            return terug(f"/periode/{pid}", request, "Het voorbeeld Juinen is geladen. Alle personen en adressen zijn verzonnen.")
        with db.transactie(con):
            if actie == "csb":
                kn = str(f.get("korte_naam", "")).strip()
                nm = str(f.get("naam", "")).strip()
                if not kn or not nm:
                    raise register.RegisterFout("Vul de naam en de korte naam van het CSB in.")
                con.execute("INSERT INTO csb (naam, korte_naam, voorzitter, plaatsvervanger, adres, plaats, aangemaakt) VALUES (?,?,?,?,?,?,?)",
                            (nm, kn, str(f.get("voorzitter", "")), str(f.get("plaatsvervanger", "")), str(f.get("adres", "")),
                             str(f.get("plaats", "")), db.nu()))
                db.log(con, g["id"], None, "CSB aangemaakt", kn)
            elif actie == "orgaan":
                cid = int(f["csb_id"])
                nm = str(f.get("naam", "")).strip()
                if not nm:
                    raise register.RegisterFout("Vul de naam van het orgaan in.")
                con.execute("INSERT INTO orgaan (csb_id, naam, soort, domein_id, voorzitter_aanhef, adres, aangemaakt) VALUES (?,?,?,?,?,?,?)",
                            (cid, nm, str(f.get("soort", "GR")), str(f.get("domein_id", "")), str(f.get("voorzitter_aanhef", "")),
                             str(f.get("adres", "")), db.nu()))
                db.log(con, g["id"], None, "orgaan aangemaakt", nm)
            elif actie == "gebruiker":
                naam = str(f.get("gebruikersnaam", "")).strip().lower()
                fout = auth.wachtwoord_eisen(str(f.get("wachtwoord", "")))
                if not naam:
                    fout = "Vul een gebruikersnaam in."
                if fout:
                    raise register.RegisterFout(f"Gebruiker {naam or ''} is niet toegevoegd. {fout}".replace("  ", " "))
                if con.execute("SELECT 1 FROM gebruiker WHERE gebruikersnaam=?", (naam,)).fetchone():
                    raise register.RegisterFout(f"Gebruiker {naam} is niet toegevoegd: deze gebruikersnaam bestaat al.")
                con.execute("INSERT INTO gebruiker (gebruikersnaam, naam, wachtwoord, is_appbeheerder, aangemaakt) VALUES (?,?,?,?,?)",
                            (naam, str(f.get("naam") or naam), auth.hash_wachtwoord(str(f["wachtwoord"])),
                             1 if f.get("is_appbeheerder") else 0, db.nu()))
                db.log(con, g["id"], None, "gebruiker aangemaakt", naam)
            elif actie == "recht":
                doel = str(f.get("doel", ""))
                soort, _, did = doel.partition(":")
                rol = str(f.get("rol"))
                if rol not in auth.ROLLEN or soort not in ("csb", "orgaan"):
                    raise register.RegisterFout("Kies een CSB of orgaan en een rol.")
                con.execute("INSERT INTO recht (gebruiker_id, csb_id, orgaan_id, rol) VALUES (?,?,?,?)",
                            (int(f["gebruiker_id"]), int(did) if soort == "csb" else None, int(did) if soort == "orgaan" else None, rol))
                db.log(con, g["id"], None, "recht toegekend", dict(f))
            elif actie == "recht_weg":
                con.execute("DELETE FROM recht WHERE id=?", (int(f["recht_id"]),))
                db.log(con, g["id"], None, "recht ingetrokken", f.get("recht_id"))
            elif actie == "actief":
                uid = int(f["gebruiker_id"])
                if uid == g["id"]:
                    raise register.RegisterFout("U kunt uw eigen account niet uitzetten.")
                con.execute("UPDATE gebruiker SET actief=1-actief WHERE id=?", (uid,))
                db.log(con, g["id"], None, "gebruiker aan/uit", uid)
            elif actie == "reset":
                fout = auth.wachtwoord_eisen(str(f.get("wachtwoord", "")))
                if fout:
                    raise register.RegisterFout(fout)
                con.execute("UPDATE gebruiker SET wachtwoord=? WHERE id=?", (auth.hash_wachtwoord(str(f["wachtwoord"])), int(f["gebruiker_id"])))
                db.log(con, g["id"], None, "wachtwoord opnieuw ingesteld", f.get("gebruiker_id"))
        return terug("/beheer", request, "Opgeslagen.")
    csbs = con.execute("SELECT * FROM csb ORDER BY korte_naam").fetchall()
    organen = con.execute("SELECT o.*, c.korte_naam AS csb_naam FROM orgaan o JOIN csb c ON c.id=o.csb_id ORDER BY c.korte_naam, o.naam").fetchall()
    gebruikers = con.execute("SELECT * FROM gebruiker ORDER BY gebruikersnaam").fetchall()
    rechten = con.execute(
        "SELECT r.*, g.gebruikersnaam, c.korte_naam AS csb, o.naam AS orgaan, oc.korte_naam AS orgaan_csb FROM recht r "
        "JOIN gebruiker g ON g.id=r.gebruiker_id LEFT JOIN csb c ON c.id=r.csb_id LEFT JOIN orgaan o ON o.id=r.orgaan_id "
        "LEFT JOIN csb oc ON oc.id=o.csb_id ORDER BY g.gebruikersnaam").fetchall()
    return render(request, "beheer.html", con, csbs=csbs, organen=organen, gebruikers=gebruikers, rechten=rechten)


@met_login
async def csb_instellingen(request: Request):
    con, g = request.state.con, request.state.g
    cid = int(request.path_params["id"])
    c = con.execute("SELECT * FROM csb WHERE id=?", (cid,)).fetchone()
    if c is None:
        raise HTTPException(404)
    if not auth.mag(auth.rol_voor_csb(con, g, cid), "beheerder"):
        raise HTTPException(403, "Alleen een beheerder van dit CSB kan de instellingen wijzigen.")
    if request.method == "POST":
        f = await formulier(request)
        actie = str(f.get("actie", ""))
        if actie == "handtekening":
            up = f.get("handtekening")
            data = await up.read(handtekening.MAX_UPLOAD + 1) if hasattr(up, "read") else b""
            try:
                with db.transactie(con):
                    handtekening.opslaan(con, cid, data)
                    db.log(con, g["id"], None, "handtekening voorzitter opgeslagen",
                           {"csb": c["korte_naam"], "sha256": hashlib.sha256(data).hexdigest()})
            except handtekening.HandtekeningFout as e:
                return terug(f"/csb/{cid}#handtekening", request, str(e), "fout")
            return terug(f"/csb/{cid}#handtekening", request,
                         "De handtekening is opgeslagen en staat aan. Ze komt in nieuwe besluiten en brieven van dit CSB.")
        if actie in ("handtekening_aan", "handtekening_uit"):
            if handtekening.png(con, cid) is None:
                return terug(f"/csb/{cid}#handtekening", request, "Er is nog geen handtekening opgeslagen.", "fout")
            aan = actie == "handtekening_aan"
            handtekening.zet_aan(con, cid, aan)
            db.log(con, g["id"], None, "handtekening voorzitter " + ("aangezet" if aan else "uitgezet"), c["korte_naam"])
            return terug(f"/csb/{cid}#handtekening", request,
                         "De handtekening staat aan." if aan else "De handtekening staat uit; nieuwe documenten krijgen een lege regel.")
        if actie == "handtekening_weg":
            handtekening.verwijderen(con, cid)
            db.log(con, g["id"], None, "handtekening voorzitter verwijderd", c["korte_naam"])
            return terug(f"/csb/{cid}#handtekening", request,
                         "De handtekening is verwijderd. Documenten die al gemaakt zijn, houden hem.")
        con.execute("UPDATE csb SET naam=?, korte_naam=?, voorzitter=?, plaatsvervanger=?, adres=?, plaats=? WHERE id=?",
                    tuple(str(f.get(x, "")).strip() for x in ("naam", "korte_naam", "voorzitter", "plaatsvervanger", "adres", "plaats")) + (cid,))
        db.log(con, g["id"], None, "CSB gewijzigd", c["korte_naam"])
        return terug(f"/csb/{cid}", request, "Opgeslagen.")
    organen = con.execute("SELECT * FROM orgaan WHERE csb_id=? ORDER BY naam", (cid,)).fetchall()
    return render(request, "csb.html", con, c=c, organen=organen, handtekening_er=handtekening.png(con, cid) is not None,
                  handtekening_aan=handtekening.is_aan(con, cid))


@met_login
async def csb_handtekening(request: Request):
    con, g = request.state.con, request.state.g
    cid = int(request.path_params["id"])
    if not auth.mag(auth.rol_voor_csb(con, g, cid), "beheerder"):
        raise HTTPException(403)
    data = handtekening.png(con, cid)
    if data is None:
        raise HTTPException(404)
    return Response(data, media_type="image/png", headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


# ------------------------------------------------------------------ orgaan

@met_login
async def orgaan(request: Request):
    con, g = request.state.con, request.state.g
    oid = int(request.path_params["id"])
    rol = vereis_orgaan(request, oid, "lezer")
    o = con.execute("SELECT o.*, c.korte_naam AS csb_naam FROM orgaan o JOIN csb c ON c.id=o.csb_id WHERE o.id=?", (oid,)).fetchone()
    if request.method == "POST":
        vereis_orgaan(request, oid, "beheerder")
        f = await formulier(request)
        con.execute("UPDATE orgaan SET naam=?, voorzitter_aanhef=?, adres=?, domein_id=? WHERE id=?",
                    tuple(str(f.get(x, "")).strip() for x in ("naam", "voorzitter_aanhef", "adres", "domein_id")) + (oid,))
        db.log(con, g["id"], None, "orgaan gewijzigd", o["naam"])
        return terug(f"/orgaan/{oid}", request, "Opgeslagen.")
    periodes = con.execute("SELECT * FROM periode WHERE orgaan_id=? ORDER BY verkiezingsdatum DESC", (oid,)).fetchall()
    return render(request, "orgaan.html", con, o=o, periodes=periodes, rol=rol)


def _uploadmap(token: str) -> str:
    if not token.replace("-", "").replace("_", "").isalnum():
        raise HTTPException(400)
    return os.path.join(db.DATA_DIR, "upload", token)


@met_login
async def inlezen(request: Request):
    con, g = request.state.con, request.state.g
    oid = int(request.path_params["id"])
    vereis_orgaan(request, oid, "medewerker")
    o = con.execute("SELECT * FROM orgaan WHERE id=?", (oid,)).fetchone()
    if request.method == "GET":
        return render(request, "inlezen.html", con, o=o, stap=1)
    f = await formulier(request)
    if f.get("stap") == "bevestig":
        token = str(f.get("token", ""))
        map_ = _uploadmap(token)
        if not os.path.isdir(map_):
            raise register.RegisterFout("De geüploade bestanden zijn niet meer beschikbaar. Upload ze opnieuw.")
        bestanden = [(n.split("__", 1)[1], open(os.path.join(map_, n), "rb").read()) for n in sorted(os.listdir(map_))]
        inv, meld, gelezen = register.lees_bestanden(bestanden)
        zetels = None
        if inv.u520 is None:
            zetels = {k[6:]: v for k, v in f.items() if k.startswith("zetels") and str(v).strip().isdigit()}
        pid, m2 = register.importeer(con, oid, inv, gelezen, g["id"], zetels)
        shutil.rmtree(map_, ignore_errors=True)
        let = [x[1] for x in m2 if x[0] == "let_op"]
        ctl = aanduidingen.controle(con, pid)
        if ctl["aantal_schrappen"] or ctl["aantal_controleren"]:
            let.append(f"Register van aanduidingen: {ctl['aantal_schrappen']} geregistreerde partij(en) deden niet mee"
                       + (f" en {ctl['aantal_controleren']} moet(en) worden nagekeken" if ctl["aantal_controleren"] else "")
                       + ". Bekijk het advies over schrappen op de pagina van de periode.")
        return terug(f"/periode/{pid}", request, "De uitslag is ingelezen." + (" Let op: " + " ".join(let) if let else ""),
                     "let_op" if let else "ok")
    if f.get("stap") == "verwijder":
        token = str(f.get("token", ""))
        map_ = _uploadmap(token)
        naam = os.path.basename(str(f.get("bestand", "")))
        if os.path.isfile(os.path.join(map_, naam)):
            os.remove(os.path.join(map_, naam))
        return _toon_verzameling(request, con, o, token)
    # bestanden toevoegen (eerste keer, of erbij bij een bestaande verzameling)
    token = str(f.get("token", "")) or auth.nieuw_token()
    map_ = _uploadmap(token)
    os.makedirs(map_, exist_ok=True)
    nieuw = []
    for up in f.getlist("bestanden"):
        if hasattr(up, "read"):
            data = await up.read()
            if data:
                if len(data) > MAX_UPLOAD:
                    raise register.RegisterFout(f"{up.filename} is groter dan {MAX_UPLOAD // (1024 * 1024)} MB.")
                nieuw += _uit_upload(os.path.basename(up.filename or "bestand.xml"), data)
    if not nieuw and not os.listdir(map_):
        raise register.RegisterFout("Kies de EML-bestanden.")
    afgewezen = []
    for naam, data in nieuw:
        try:
            s = eml.soort(data)
        except eml.EMLFout as e:
            afgewezen.append(("fout", f"{naam}: {e}"))
            continue
        if s not in GEBRUIKTE_SOORTEN:
            afgewezen.append(("fout", f"{naam}: EML {s or '?'} wordt niet gebruikt in deze app en is niet toegevoegd."))
            continue
        # één bestand per soort: een nieuw bestand van dezelfde soort vervangt het vorige. Kandidatenlijsten en
        # tellingen per kieskring kunnen er meer zijn (OSV2020 publiceert bijv. een 230b per kieskring).
        meer = s in ("230b", "230c", "510b", "510c")
        for oud in os.listdir(map_):
            if oud.split("__", 1)[0] == s and (not meer or oud.split("__", 1)[1] == naam):
                os.remove(os.path.join(map_, oud))
                if oud.split("__", 1)[1] != naam:
                    afgewezen.append(("info", f"{oud.split('__', 1)[1]} ({s}) is vervangen door {naam}."))
        with open(os.path.join(map_, f"{s}__{naam}"), "wb") as fh:
            fh.write(data)
    return _toon_verzameling(request, con, o, token, afgewezen)


GEBRUIKTE_SOORTEN = ("110a", "230b", "230c", "510b", "510c", "510d", "520")
MAX_UPLOAD = 50 * 1024 * 1024
MAX_ZIP_BESTANDEN = 500


def _uit_upload(naam: str, data: bytes, diepte: int = 0) -> list[tuple[str, bytes]]:
    """Een los EML-bestand, of de EML-bestanden uit een zip. Een zip in de zip (zoals de Abacus-pakketjes met
    .eml.xml en .signature) wordt ook geopend, één niveau diep."""
    if not zipfile.is_zipfile(io.BytesIO(data)):
        return [(naam, data)]
    out, totaal = [], 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist()) > MAX_ZIP_BESTANDEN:
            raise register.RegisterFout(f"{naam}: in deze zip staan meer dan {MAX_ZIP_BESTANDEN} bestanden.")
        for info in z.infolist():
            n = os.path.basename(info.filename)
            if info.is_dir() or not n or n.startswith("."):
                continue
            binnen = n.lower().endswith(".zip") and diepte == 0
            if not binnen and not n.lower().endswith((".xml", ".eml")):
                continue
            totaal += info.file_size
            if totaal > 4 * MAX_UPLOAD:
                raise register.RegisterFout(f"{naam}: de bestanden in de zip zijn samen te groot.")
            if binnen:
                try:
                    out += _uit_upload(n, z.read(info), diepte + 1)
                except register.RegisterFout:
                    pass  # een zip zonder EML-bestanden erin
                continue
            out.append((n, z.read(info)))
    if not out:
        raise register.RegisterFout(f"{naam}: in deze zip staan geen EML-bestanden (.xml of .eml).")
    return out


def _toon_verzameling(request, con, o, token, extra_meldingen=()):
    map_ = _uploadmap(token)
    bestanden = [(n.split("__", 1)[1], open(os.path.join(map_, n), "rb").read()) for n in sorted(os.listdir(map_))] \
        if os.path.isdir(map_) else []
    inv, meld, gelezen = register.lees_bestanden(bestanden)
    meld = list(extra_meldingen) + meld
    ontbreekt = [m for m in register.controleer_invoer(inv) if m[0] == "fout" and "ontbreekt" in m[1]]
    overig = [m for m in register.controleer_invoer(inv) if m not in ontbreekt]
    meld += overig
    overzicht = [{"soort": s, "naam": n, "hash": eml.hash_groepen(eml.sha256(data)), "bestand": f"{s}__{n}"}
                 for s, n, data in gelezen]
    aanwezig = {s for s, _, _ in gelezen}
    checklist = [
        ("110a", "Verkiezingsdefinitie", "110a" in aanwezig, True),
        ("230c", "Totaallijsten met adressen (of anders 230b)", "230c" in aanwezig or "230b" in aanwezig, True),
        ("510d", "Totaaltelling", any(s.startswith("510") for s in aanwezig), True),
        ("520", "Uitslag (anders vult u de zetels zelf in)", "520" in aanwezig, False),
    ]
    k = inv.k230
    kandidaten = sum(len(l.kandidaten) for l in k.lijsten) if k else 0
    met_adres = sum(1 for l in k.lijsten for x in l.kandidaten if x.correspondentieadres) if k else 0
    met_gem = sum(1 for l in k.lijsten for x in l.kandidaten if x.gemachtigde_adres and not x.correspondentieadres) if k else 0
    return render(request, "inlezen.html", con, o=o, stap=2, inv=inv, meldingen=meld, overzicht=overzicht, token=token,
                  checklist=checklist, kandidaten=kandidaten, met_adres=met_adres, met_gem=met_gem,
                  kan=not ontbreekt and not [m for m in meld if m[0] == "fout"])


# ------------------------------------------------------------------ periode

@met_login
async def zetels(request: Request):
    """Samenstelling per lijst, de volgende kandidaten en de tijdlijn per zetel."""
    con = request.state.con
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid)
    return render(request, "zetels.html", con, p=p, o=o, rol=rol, samenstelling=overzicht.samenstelling(con, pid),
                  tijdlijnen=overzicht.tijdlijnen(con, pid))


@met_login
async def periode(request: Request):
    con, g = request.state.con, request.state.g
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid)
    if request.method == "POST":
        vereis_orgaan(request, o["id"], "medewerker")
        f = await formulier(request)
        actie = f.get("actie")
        if actie == "archief":
            vereis_orgaan(request, o["id"], "beheerder")
            naar_archief = p["status"] == "actief"
            register.archiveer(con, pid, naar_archief, g["id"])
            return terug(f"/periode/{pid}", request, "De zittingsperiode is gearchiveerd. Ze kan nu alleen nog worden bekeken, "
                         "en worden vernietigd." if naar_archief else "De zittingsperiode is weer actief.")
        vereis_wijzigbaar(p)
        if actie == "data":
            ev = str(f.get("eerste_vergadering", "")).strip()
            if ev:
                ev = datum_veld(f, "eerste_vergadering")
            con.execute("UPDATE periode SET eerste_vergadering=? WHERE id=?", (ev, pid))
            # vacatures die nog open zijn opnieuw beoordelen
            if ev:
                con.execute("UPDATE vacature SET na_eerste_vergadering=CASE WHEN datum>? THEN 1 ELSE 0 END WHERE periode_id=? AND status='open'", (ev, pid))
            db.log(con, g["id"], pid, "eerste vergadering", ev)
            return terug(f"/periode/{pid}", request, "Opgeslagen.")
        if actie == "zetels":
            vereis_orgaan(request, o["id"], "beheerder")
            z = str(f.get("zetels", "")).strip()
            mm = register.pas_zetels_aan(con, pid, int(z) if z.isdigit() else 0, str(f.get("toelichting", "")), g["id"])
            extra = [x[1] for x in mm if x[0] in ("fout", "let_op")]
            return terug(f"/periode/{pid}", request, f"Het aantal te verdelen zetels is {z}. Kiesdeler, voorkeurdrempel en "
                         "rangschikking zijn opnieuw berekend." + (" Let op: " + " ".join(extra) if extra else ""))
        if actie == "benoem_uitslag":
            ids = register.benoem_na_uitslag(con, pid, datum_veld(f, "datum"), g["id"])
            return terug(f"/periode/{pid}", request, f"{len(ids)} benoemingen vastgelegd. Maak nu de kennisgevingen.")
        raise HTTPException(400)
    van_rechtswege = []
    if p["status"] == "actief":
        van_rechtswege = register.verwerk_einde_vervangingen(con, pid, date.today().isoformat(), g["id"])
    vervangingen = register.lopende_vervangingen(con, pid)
    lijsten = con.execute("SELECT * FROM lijst WHERE periode_id=? ORDER BY nr", (pid,)).fetchall()
    per_lijst = {l["id"]: con.execute("SELECT * FROM kandidaat WHERE lijst_id=? ORDER BY rang", (l["id"],)).fetchall() for l in lijsten}
    benoemingen = con.execute(
        "SELECT b.*, k.voorletters, k.tussenvoegsel, k.achternaam, k.id AS kid, l.nr FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id "
        "JOIN lijst l ON l.id=k.lijst_id WHERE b.periode_id=? ORDER BY b.id DESC", (pid,)).fetchall()
    vacatures = con.execute(
        "SELECT v.*, k.voorletters, k.tussenvoegsel, k.achternaam, l.nr FROM vacature v JOIN kandidaat k ON k.id=v.kandidaat_id "
        "JOIN lijst l ON l.id=v.lijst_id WHERE v.periode_id=? ORDER BY v.id DESC", (pid,)).fetchall()
    bestanden = con.execute("SELECT id, soort, naam, sha256, op FROM bestand WHERE periode_id=?", (pid,)).fetchall()
    adres_ids = {r[0] for r in con.execute("SELECT DISTINCT a.kandidaat_id FROM adres a JOIN kandidaat k ON k.id=a.kandidaat_id WHERE k.periode_id=?", (pid,))}
    docs = con.execute("SELECT id, titel, op, pdf IS NOT NULL AS heeft_pdf FROM document WHERE periode_id=? ORDER BY id DESC", (pid,)).fetchall()
    heeft_uitslag_benoemingen = con.execute("SELECT 1 FROM benoeming WHERE periode_id=? AND soort='uitslag'", (pid,)).fetchone() is not None
    return render(request, "periode.html", con, controle520=register.controleer_opgeslagen_520(con, pid),
                  getoetst_lijstengroepen=register.GETOETST_LIJSTENGROEPEN, p=p, o=o, rol=rol, lijsten=lijsten, per_lijst=per_lijst, benoemingen=benoemingen,
                  van_rechtswege=van_rechtswege, vervangingen=vervangingen,
                  laatste=set(request.session.pop("laatste_documenten", [])), BULK_SJABLONEN=brieven.BULK_SJABLONEN,
                  eigen=sjablonen.eigen_sjablonen(con, o["csb_id"], o["id"]), ctl=aanduidingen.controle(con, pid), vacatures=vacatures, bestanden=bestanden, adres_ids=adres_ids, documenten=docs, heeft_uitslag=heeft_uitslag_benoemingen,
                  mag=mag_fn(rol, p), is_beheerder=auth.mag(rol, "beheerder"), hash_groepen=eml.hash_groepen)


def _ids(f, naam):
    return [int(x) for x in f.getlist(naam) if str(x).isdigit()]


@met_login
async def bulk(request: Request):
    """Dezelfde stap of hetzelfde document voor meerdere benoemingen tegelijk."""
    con, g = request.state.con, request.state.g
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid, "medewerker")
    vereis_wijzigbaar(p)
    f = await formulier(request)
    ids = _ids(f, "benoeming")
    if ids:
        eigen = {r[0] for r in con.execute(f"SELECT id FROM benoeming WHERE periode_id=? AND id IN ({','.join('?' * len(ids))})",
                                           [pid, *ids])}
        ids = [i for i in ids if i in eigen]
    if not ids:
        raise register.RegisterFout("Selecteer eerst een of meer benoemingen.")
    if f.get("bulk") == "status":
        uitkomst = str(f.get("uitkomst", ""))
        if uitkomst not in ("aangenomen", "toegelaten", "niet_aangenomen", "geacht_niet_aangenomen", "niet_toegelaten"):
            raise register.RegisterFout("Kies de nieuwe status.")
        gelukt, fouten = register.registreer_besluit_bulk(con, ids, uitkomst, datum_veld(f, "datum"), g["id"])
        tekst = f"{gelukt} van {len(ids)} benoemingen bijgewerkt naar '{STATUS.get(uitkomst, 'niet aangenomen')}'."
        if fouten:
            tekst += " Niet bijgewerkt: " + "; ".join(fouten)
        if uitkomst in ("niet_aangenomen", "geacht_niet_aangenomen", "niet_toegelaten") and gelukt:
            tekst += " Er zijn plaatsen open; zie 'Open plaatsen'."
        return terug(f"/periode/{pid}", request, tekst, "let_op" if fouten else "ok")
    if f.get("bulk") == "documenten":
        gemaakt, overgeslagen = brieven.maak_bulk(con, ids, str(f.get("sjabloon", "")), g["id"])
        request.session["laatste_documenten"] = gemaakt
        tekst = f"{len(gemaakt)} documenten gemaakt; ze staan hieronder geselecteerd om te downloaden."
        if overgeslagen:
            tekst += " Niet gemaakt: " + "; ".join(overgeslagen)
        return terug(f"/periode/{pid}#documenten", request, tekst, "let_op" if overgeslagen else "ok")
    raise HTTPException(400)


@met_login
async def download_documenten(request: Request):
    """Geselecteerde documenten als zip (Word en PDF) of als één PDF om af te drukken."""
    con = request.state.con
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid)
    ids = [int(x) for x in request.query_params.getlist("d") if x.isdigit()]
    if not ids:
        raise register.RegisterFout("Selecteer eerst een of meer documenten.")
    docs = con.execute(f"SELECT * FROM document WHERE periode_id=? AND id IN ({','.join('?' * len(ids))}) ORDER BY id",
                       [pid, *ids]).fetchall()
    if not docs:
        raise HTTPException(404)
    naam = f"{p['verkiezing_id']}_documenten"
    if request.query_params.get("vorm") == "pdf":
        pdfs = [d["pdf"] for d in docs if d["pdf"]]
        if not pdfs:
            raise register.RegisterFout("Van deze documenten is geen PDF (LibreOffice ontbreekt).")
        data = documenten.voeg_pdfs_samen(pdfs)
        db.log(con, request.state.g["id"], pid, "documenten gedownload als één PDF", {"aantal": len(pdfs)})
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{naam}.pdf"'})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for d in docs:
            z.writestr(f"word/{d['bestandsnaam']}.docx", d["docx"])
            if d["pdf"]:
                z.writestr(f"pdf/{d['bestandsnaam']}.pdf", d["pdf"])
    db.log(con, request.state.g["id"], pid, "documenten gedownload als zip", {"aantal": len(docs)})
    return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{naam}.zip"'})


@met_login
async def vernietigen(request: Request):
    con, g = request.state.con, request.state.g
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid, "beheerder")
    f = await formulier(request)
    register.vernietig_periode(con, pid, str(f.get("bevestiging", "")), g["id"])
    return terug(f"/orgaan/{o['id']}", request, f"De zittingsperiode {p['verkiezing_id']} is vernietigd, met alle kandidaten, "
                 "adressen, benoemingen, documenten, bestanden en logregels.")


@met_login
async def kandidaat(request: Request):
    con, g = request.state.con, request.state.g
    kid = int(request.path_params["id"])
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kid,)).fetchone()
    if k is None:
        raise HTTPException(404)
    p, o, rol = periode_en_orgaan(request, k["periode_id"])
    if request.method == "POST":
        vereis_orgaan(request, o["id"], "medewerker")
        vereis_wijzigbaar(p)
        f = await formulier(request)
        actie = f.get("actie")
        if actie == "adres":
            soort = "gemachtigde" if f.get("soort") == "gemachtigde" else "correspondentie"
            regels = [r.strip() for r in str(f.get("regels", "")).splitlines() if r.strip()]
            land = str(f.get("land", "")).strip().upper()
            adr = eml.Adres(regels=regels, postcode=eml.normaliseer_postcode(str(f.get("postcode", "")), land),
                            plaats=str(f.get("plaats", "")).strip(), land=land)
            if not regels or not adr.plaats:
                raise register.RegisterFout("Vul ten minste een adresregel en de plaats in.")
            bron = str(f.get("bron", "")).strip()
            if not bron:
                raise register.RegisterFout("Vul de bron van het adres in (bijvoorbeeld: brief van de kandidaat van 1 april).")
            with db.transactie(con):
                register._adres_toevoegen(con, kid, soort, str(f.get("t_a_v", "")).strip(), adr, datum_veld(f, "ingangsdatum"),
                                          bron, g["id"])
                db.log(con, g["id"], k["periode_id"], "adres vastgelegd", {"kandidaat": kandidaat_naam(k), "soort": soort, "bron": bron})
            return terug(f"/kandidaat/{kid}", request, "Het adres is vastgelegd.")
        if actie == "naam":
            n = register.corrigeer_naam(con, kid, {v: f.get(v, "") for v in register.NAAMVELDEN}, str(f.get("bron", "")),
                                        g["id"])
            return terug(f"/kandidaat/{kid}", request, "De naam is gecorrigeerd." + (
                f" Dat geldt ook voor dezelfde persoon op {n - 1} andere lijst(en) van de groep." if n > 1 else ""))
        if actie in ("wil_niet", "niet_benoembaar", "overleden"):
            register.zet_vlag(con, kid, actie, f.get("waarde") == "1", g["id"], str(f.get("toelichting", "")))
            return terug(f"/kandidaat/{kid}", request, "Opgeslagen.")
        if actie == "onverenigbaar":
            register.zet_onverenigbaar(con, kid, str(f.get("functie", "")), str(f.get("toelichting", "")), g["id"])
            return terug(f"/kandidaat/{kid}", request, "Opgeslagen.")
        if actie == "vertrek":
            vid = register.registreer_vertrek(con, kid, str(f.get("reden")), datum_veld(f, "datum"), g["id"], str(f.get("toelichting", "")))
            if vid is None:
                return terug(f"/kandidaat/{kid}", request, "Vastgelegd. De tijdelijke vervanging was al afgelopen; er is geen "
                             "plaats te vervullen.")
            return terug(f"/vacature/{vid}", request, "De vacature is vastgelegd. Hieronder staat wie in aanmerking komt.")
        if actie == "w2_maken":
            vac = str(f.get("vacature_id", "")).strip()
            brieven.maak_voor_kandidaat(con, kid, "verklaring_w2", g["id"], int(vac) if vac.isdigit() else None)
            return terug(f"/kandidaat/{kid}", request, "Het formulier verklaring W 2 is gemaakt. U vindt het onder Documenten.")
        if actie == "w2_upload":
            up = f.get("bestand")
            data = await up.read() if hasattr(up, "read") else b""
            vac = str(f.get("vacature_id", "")).strip()
            register.registreer_verklaring(con, kid, str(f.get("reikwijdte", "")), int(vac) if vac.isdigit() else None,
                                           datum_veld(f, "datum"), getattr(up, "filename", "") or "", data, g["id"],
                                           str(f.get("toelichting", "")).strip())
            return terug(f"/kandidaat/{kid}", request, "De ondertekende verklaring W 2 is vastgelegd. Bij de opvolging blijft "
                         "deze kandidaat nu buiten beschouwing waar de verklaring voor geldt.")
        if actie == "w2_intrekken":
            r = con.execute("SELECT * FROM verklaring WHERE id=? AND kandidaat_id=?", (int(f.get("verklaring_id", 0)), kid)).fetchone()
            if r is None:
                raise HTTPException(404)
            register.trek_verklaring_in(con, r["id"], datum_veld(f, "datum"), g["id"], str(f.get("toelichting", "")).strip())
            return terug(f"/kandidaat/{kid}", request, "De verklaring W 2 is ingetrokken. De kandidaat komt weer in aanmerking.")
        if actie == "tijdelijk_ontslag":
            bev = str(f.get("bevallingsdatum", "")).strip()
            vid = register.verleen_tijdelijk_ontslag(
                con, kid, str(f.get("reden", "")), datum_veld(f, "besluit_datum"), datum_veld(f, "ingangsdatum"), g["id"],
                bevallingsdatum=datum_veld(f, "bevallingsdatum") if bev else "", toelichting=str(f.get("toelichting", "")))
            return terug(f"/vacature/{vid}", request, "Het tijdelijk ontslag is vastgelegd. Hieronder staat wie als vervanger "
                         "in aanmerking komt.")
        raise HTTPException(400)
    l = con.execute("SELECT * FROM lijst WHERE id=?", (k["lijst_id"],)).fetchone()
    adressen = con.execute("SELECT * FROM adres WHERE kandidaat_id=? ORDER BY ingangsdatum DESC, id DESC", (kid,)).fetchall()
    benoemingen = con.execute("SELECT * FROM benoeming WHERE kandidaat_id=? ORDER BY id DESC", (kid,)).fetchall()
    docs = con.execute("SELECT d.id, d.titel, d.op, d.pdf IS NOT NULL AS heeft_pdf, d.benoeming_id FROM document d "
                       "LEFT JOIN benoeming b ON b.id=d.benoeming_id WHERE b.kandidaat_id=? OR d.kandidaat_id=? ORDER BY d.id DESC",
                       (kid, kid)).fetchall()
    kdocs = [d for d in docs if d["benoeming_id"] is None]
    verklaringen = con.execute(
        "SELECT r.id, r.reikwijdte, r.datum, r.bestandsnaam, r.toelichting, r.ingetrokken_op, r.op, g.gebruikersnaam, "
        "w.voorletters, w.tussenvoegsel, w.achternaam FROM verklaring r LEFT JOIN gebruiker g ON g.id=r.door "
        "LEFT JOIN vacature v ON v.id=r.vacature_id LEFT JOIN kandidaat w ON w.id=v.kandidaat_id "
        "WHERE r.kandidaat_id=? ORDER BY r.id DESC", (kid,)).fetchall()
    plaatsen = con.execute(
        "SELECT v.id, v.status, v.datum, v.soort, w.voorletters, w.tussenvoegsel, w.achternaam FROM vacature v "
        "JOIN kandidaat w ON w.id=v.kandidaat_id WHERE v.periode_id=? AND v.lijst_id=? ORDER BY v.status='open' DESC, v.id DESC",
        (k["periode_id"], k["lijst_id"])).fetchall()
    tijdelijk = con.execute("SELECT * FROM tijdelijk_ontslag WHERE kandidaat_id=? ORDER BY id DESC", (kid,)).fetchall()
    vervangt = None
    if k["vervanger_van"]:
        t = con.execute("SELECT * FROM tijdelijk_ontslag WHERE id=?", (k["vervanger_van"],)).fetchone()
        vervangt = {"t": t, "lid": con.execute("SELECT * FROM kandidaat WHERE id=?", (t["kandidaat_id"],)).fetchone()}
    lopend = next((t for t in tijdelijk if t["status"] == "lopend"), None)
    lopend_vac = con.execute("SELECT * FROM vacature WHERE tijdelijk_id=? AND status='open' ORDER BY id DESC LIMIT 1",
                             (lopend["id"],)).fetchone() if lopend else None
    lopend_vervanger = con.execute("SELECT * FROM kandidaat WHERE vervanger_van=?", (lopend["id"],)).fetchone() if lopend else None
    tijdelijke_benoeming = {r["id"] for r in con.execute(
        "SELECT b.id FROM benoeming b JOIN vacature v ON v.id=b.vacature_id WHERE b.kandidaat_id=? AND v.soort='tijdelijk'", (kid,))}
    zelfde = [con.execute("SELECT k.id, k.positie, k.status, k.gekozen, l.nr, l.naam, l.kieskringen, l.groep FROM kandidaat k "
                          "JOIN lijst l ON l.id=k.lijst_id WHERE k.id=?", (z["id"],)).fetchone()
              for z in register.zelfde_persoon(con, k)]
    return render(request, "kandidaat.html", con, naamcorrecties=register.naamcorrecties(con, k["id"]), andere=overzicht.andere_organen(con, k, request.state.g), zelfde=zelfde, eigen=sjablonen.eigen_sjablonen(con, o["csb_id"], o["id"]), k=k, l=l, p=p, o=o, rol=rol, adressen=adressen, benoemingen=benoemingen,
                  tijdelijk=tijdelijk, vervangt=vervangt, lopend=lopend, lopend_vac=lopend_vac, lopend_vervanger=lopend_vervanger,
                  tijdelijke_benoeming=tijdelijke_benoeming,
                  docs=docs, kdocs=kdocs, verklaringen=verklaringen, plaatsen=plaatsen,
                  mag=mag_fn(rol, p), regels=lambda a: register.adres_regels(a),
                  besluit=lambda bid: brieven.besluitsjabloon(con, bid), LANDEN=register.LANDEN)


@met_login
async def benoeming(request: Request):
    con, g = request.state.con, request.state.g
    bid = int(request.path_params["id"])
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (bid,)).fetchone()
    if b is None:
        raise HTTPException(404)
    if request.method == "GET":
        # bijv. de pagina vernieuwen na een formulier: terug naar de kandidaat in plaats van "405 Method Not Allowed"
        periode_en_orgaan(request, b["periode_id"], "lezer")
        return RedirectResponse(u(f"/kandidaat/{b['kandidaat_id']}"), status_code=303)
    p, o, rol = periode_en_orgaan(request, b["periode_id"], "medewerker")
    vereis_wijzigbaar(p)
    f = await formulier(request)
    actie = str(f.get("actie"))
    if actie in ("aangenomen", "niet_aangenomen", "geacht_niet_aangenomen", "toegelaten", "niet_toegelaten"):
        register.registreer_besluit_benoemde(con, bid, actie, datum_veld(f, "datum"), g["id"], str(f.get("toelichting", "")))
        if actie in ("niet_aangenomen", "geacht_niet_aangenomen", "niet_toegelaten"):
            v = con.execute("SELECT id FROM vacature WHERE kandidaat_id=? ORDER BY id DESC LIMIT 1", (b["kandidaat_id"],)).fetchone()
            return terug(f"/vacature/{v['id']}", request, "Vastgelegd. Er is een plaats open; hieronder staat de opvolger.")
        return terug(f"/kandidaat/{b['kandidaat_id']}", request, "Vastgelegd.")
    if actie == "mededeling":
        register.leg_mededeling_vast(con, bid, str(f.get("mededeling_datum", "") or ""), str(f.get("vindplaats", "")),
                                     str(f.get("afschrift_datum", "") or ""), g["id"])
        return terug(f"/kandidaat/{b['kandidaat_id']}", request, "Mededeling en afschrift (W 7) vastgelegd.")
    if actie == "document":
        sj = str(f.get("sjabloon"))
        if sj not in documenten.SJABLONEN and sj not in sjablonen.eigen_sjablonen(con, o["csb_id"], o["id"]):
            raise HTTPException(400)
        did = brieven.maak(con, bid, sj, g["id"])
        heeft_pdf = con.execute("SELECT pdf IS NOT NULL FROM document WHERE id=?", (did,)).fetchone()[0]
        return terug(f"/kandidaat/{b['kandidaat_id']}", request,
                     "Het document is gemaakt." + ("" if heeft_pdf else " (Alleen Word; LibreOffice voor PDF is niet beschikbaar.)"))
    raise HTTPException(400)


@met_login
async def alle_kennisgevingen(request: Request):
    """Maakt voor alle open benoemingen na de uitslag de kennisgeving aan de benoemde en aan het orgaan."""
    con, g = request.state.con, request.state.g
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid, "medewerker")
    vereis_wijzigbaar(p)
    await formulier(request)
    gemaakt, overgeslagen = [], []
    for sj in ("kennisgeving_benoemde", "kennisgeving_orgaan"):
        ids = [r[0] for r in con.execute(
            "SELECT b.id FROM benoeming b WHERE b.periode_id=? AND b.soort='uitslag' AND NOT EXISTS "
            "(SELECT 1 FROM document d WHERE d.benoeming_id=b.id AND d.sjabloon=?) ORDER BY b.id", (pid, sj))]
        g_, o_ = brieven.maak_bulk(con, ids, sj, g["id"])
        gemaakt += g_
        overgeslagen += o_
    request.session["laatste_documenten"] = gemaakt
    gemaakt = len(gemaakt)
    tekst = f"{gemaakt} documenten gemaakt."
    if overgeslagen:
        tekst += " Niet gemaakt: " + " ".join(sorted(set(overgeslagen)))
    return terug(f"/periode/{pid}#documenten", request, tekst, "let_op" if overgeslagen else "ok")


@met_login
async def vacature(request: Request):
    con, g = request.state.con, request.state.g
    vid = int(request.path_params["id"])
    v = con.execute("SELECT * FROM vacature WHERE id=?", (vid,)).fetchone()
    if v is None:
        raise HTTPException(404)
    p, o, rol = periode_en_orgaan(request, v["periode_id"])
    if request.method == "POST":
        vereis_orgaan(request, o["id"], "medewerker")
        vereis_wijzigbaar(p)
        f = await formulier(request)
        actie = f.get("actie", "benoemen")
        if actie == "loting":
            register.leg_loting_vast(con, vid, int(f.get("naar_lijst_id", 0) or 0), datum_veld(f, "datum"),
                                     str(f.get("tijd", "")).strip(), str(f.get("aanwezig", "")).strip(),
                                     str(f.get("toelichting", "")).strip(), g["id"])
            return terug(f"/vacature/{vid}", request, "De uitkomst van de loting is vastgelegd. Maak het proces-verbaal en benoem "
                         "daarna de opvolger.")
        if actie == "geen_opvolger":
            register.geen_opvolger(con, vid, datum_veld(f, "datum"), g["id"], str(f.get("toelichting", "")).strip())
            return terug(f"/vacature/{vid}", request, "Het besluit dat geen opvolger kan worden benoemd, is vastgelegd. "
                         "Maak het besluit (model W 4).")
        if actie == "document":
            brieven.maak_voor_vacature(con, vid, str(f.get("sjabloon", "")), g["id"])
            return terug(f"/vacature/{vid}", request, "Het document is gemaakt.")
        lijst_keuze = str(f.get("lijst_id", "")).strip()
        bid = register.benoem_opvolger(con, vid, datum_veld(f, "datum"), g["id"],
                                       int(lijst_keuze) if lijst_keuze.isdigit() else None,
                                       str(f.get("toelichting_keuze", "")).strip())
        b = con.execute("SELECT kandidaat_id FROM benoeming WHERE id=?", (bid,)).fetchone()
        return terug(f"/kandidaat/{b['kandidaat_id']}", request, "De opvolger is benoemd. Maak nu het besluit en de kennisgevingen.")
    weg = con.execute("SELECT * FROM kandidaat WHERE id=?", (v["kandidaat_id"],)).fetchone()
    l = con.execute("SELECT * FROM lijst WHERE id=?", (v["lijst_id"],)).fetchone()
    opv, uit, melding = register.zoek_opvolger(con, vid) if v["status"] == "open" else (None, [], None)
    lu = register.lijstuitputting(con, vid) if (v["status"] == "open" and opv is None) or \
        con.execute("SELECT 1 FROM zetel_overgang WHERE vacature_id=?", (vid,)).fetchone() else None
    vdocs = con.execute("SELECT id, titel, op, pdf IS NOT NULL AS heeft_pdf FROM document WHERE vacature_id=? ORDER BY id DESC",
                        (vid,)).fetchall()
    benoemd = con.execute("SELECT b.*, k.voorletters, k.tussenvoegsel, k.achternaam FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id "
                          "WHERE b.vacature_id=?", (vid,)).fetchone()
    termijn_csb, termijn_csb_uitleg = register.termijn_csb(con, v)
    tijdelijk_info = None
    if v["soort"] == "tijdelijk":
        t = con.execute("SELECT * FROM tijdelijk_ontslag WHERE id=?", (v["tijdelijk_id"],)).fetchone()
        tijdelijk_info = {"t": t, "lid": con.execute("SELECT * FROM kandidaat WHERE id=?", (t["kandidaat_id"],)).fetchone(),
                          "reden": register.REDENEN_TIJDELIJK.get(t["reden"], (t["reden"],))[0]}
    return render(request, "vacature.html", con, experimenteel_lijstengroepen=register.EXPERIMENTEEL_LIJSTENGROEPEN,
                  v=v, p=p, o=o, rol=rol, weg=weg, l=l, opv=opv, uit=uit,
                  benoemd=benoemd, termijn_csb=termijn_csb, termijn_csb_uitleg=termijn_csb_uitleg,
                  termijn=register.termijn_voor(bool(v["na_eerste_vergadering"]), v["soort"] == "tijdelijk"),
                  tijdelijk=tijdelijk_info, lu=lu, vdocs=vdocs, W4_GRENS=register.W4_GRENS, opv_melding=melding,
                  opv_lijst=con.execute("SELECT * FROM lijst WHERE id=?", (opv["lijst_id"],)).fetchone() if opv else None,
                  mag=mag_fn(rol, p))


@met_login
async def document_download(request: Request):
    con = request.state.con
    did = int(request.path_params["id"])
    fmt = request.path_params["fmt"]
    d = con.execute("SELECT * FROM document WHERE id=?", (did,)).fetchone()
    if d is None:
        raise HTTPException(404)
    periode_en_orgaan(request, d["periode_id"])
    if fmt == "pdf" and d["pdf"] is None:
        raise HTTPException(404, "Van dit document is geen PDF.")
    data = d["pdf"] if fmt == "pdf" else d["docx"]
    mime = "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    naam = f"{d['bestandsnaam']}.{fmt}"
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{naam}"'})


@met_login
async def bestand_download(request: Request):
    con = request.state.con
    b = con.execute("SELECT * FROM bestand WHERE id=?", (int(request.path_params["id"]),)).fetchone()
    if b is None:
        raise HTTPException(404)
    periode_en_orgaan(request, b["periode_id"])
    return Response(b["inhoud"], media_type="application/xml", headers={"Content-Disposition": f'attachment; filename="{b["naam"]}"'})


@met_login
async def verklaring_download(request: Request):
    con = request.state.con
    r = con.execute("SELECT * FROM verklaring WHERE id=?", (int(request.path_params["id"]),)).fetchone()
    if r is None:
        raise HTTPException(404)
    periode_en_orgaan(request, r["periode_id"])
    naam = r["bestandsnaam"].replace('"', "")
    return Response(r["inhoud"], media_type=r["mime"],
                    headers={"Content-Disposition": f'attachment; filename="{naam}"', "X-Content-Type-Options": "nosniff"})




# ------------------------------------------------------------------ back-up en herstel

@met_login
async def feestdagen_pagina(request: Request):
    """Beheer → Feestdagen: de dagen waarmee de app termijnen verlengt, extra dagen en de online controle."""
    con = request.state.con
    vereis_appbeheerder(request)
    g = request.state.g
    if request.method == "POST":
        f = await formulier(request)
        actie = f.get("actie")
        if actie == "toevoegen":
            try:
                termijnen.voeg_extra_toe(con, str(f.get("datum", "")), str(f.get("naam", "")), g["id"])
            except ValueError as e:
                raise register.RegisterFout(str(e)) from None
            return terug("/beheer/feestdagen", request, "De dag is toegevoegd. Termijnen die nog moeten beginnen, houden er "
                         "rekening mee; bestaande uiterste datums blijven staan.")
        if actie == "verwijderen":
            termijnen.verwijder_extra(con, str(f.get("datum", "")), g["id"])
            return terug("/beheer/feestdagen", request, "De dag is verwijderd.")
        if actie == "controleren":
            u = termijnen.controleer_online(con)
            return terug("/beheer/feestdagen", request, u["tekst"], {"gelijk": "ok", "afwijkend": "let_op"}.get(u["status"], "fout"))
        raise HTTPException(400)
    jaar = date.today().year
    jaren = [(j, termijnen.feestdagen(j, con)) for j in (jaar, jaar + 1)]
    extra = sorted(termijnen.extra_dagen(con).items())
    return render(request, "feestdagen.html", con, jaren=jaren, extra=extra, controle=termijnen.laatste_controle(con),
                  online=termijnen.online_aan(), bron=termijnen.BRON_URL, wettelijk=termijnen.wettelijke_feestdagen,
                  lang=termijnen.lang)


@met_login
async def backup_pagina(request: Request):
    con, g = request.state.con, request.state.g
    vereis_appbeheerder(request)
    if request.method == "POST":
        f = await formulier(request)
        actie = f.get("actie")
        if actie == "maken":
            ww = str(f.get("wachtwoord", ""))
            if ww and len(ww) < 12:
                raise backup.BackupFout("Kies een wachtwoord van minstens 12 tekens, of laat het leeg.")
            pad = backup.maak(con, "handmatig", ww, gebruiker_id=g["id"])
            return terug("/beheer/backup", request, f"De back-up {os.path.basename(pad)} is gemaakt. Download hem hieronder.")
        if actie == "instellingen":
            backup.bewaar_instellingen(con, f.get("aan") == "1", str(f.get("tijd", "")), str(f.get("bewaren", "")), g["id"])
            return terug("/beheer/backup", request, "De instellingen voor de automatische back-up zijn opgeslagen.")
        if actie == "verwijderen":
            backup.verwijder(str(f.get("naam", "")), con, g["id"])
            return terug("/beheer/backup", request, "De back-up is verwijderd.")
        if actie == "extern_bewaren":
            soort = str(f.get("soort", ""))
            velden = {k: f.get(f"{soort}__{k}", "") for k in ("stack_naam", "url", "vendor", "gebruiker", "wachtwoord", "provider", "endpoint",
                                                  "regio", "access_key", "secret_key", "bucket", "host", "poort", "token", "config")}
            oms = extern.bewaar(con, soort, velden, str(f.get("map", "")), f.get("aan") == "1", g["id"])
            try:
                tekst = extern.test(con)
                return terug("/beheer/backup", request, f"Externe opslag ingesteld ({oms}). {tekst}")
            except extern.ExternFout as e:
                return terug("/beheer/backup", request, f"Externe opslag opgeslagen ({oms}), maar de test mislukte: {e}", "let_op")
        if actie == "extern_test":
            return terug("/beheer/backup", request, extern.test(con))
        if actie in ("extern_aan", "extern_uit"):
            extern.zet_aan(con, actie == "extern_aan", g["id"])
            return terug("/beheer/backup", request, "Automatisch kopiëren naar externe opslag staat " +
                         ("aan." if actie == "extern_aan" else "uit."))
        if actie == "extern_verwijderen":
            extern.verwijder_instellingen(con, g["id"])
            return terug("/beheer/backup", request, "De instellingen voor externe opslag zijn verwijderd. Back-ups die daar al "
                         "staan, blijven staan.")
        if actie == "extern_upload":
            extern.upload(con, backup.pad_van(str(f.get("naam", ""))), g["id"])
            return terug("/beheer/backup", request, "De back-up is naar de externe opslag gekopieerd.")
        if actie == "extern_ophalen":
            pad = extern.haal_op(con, str(f.get("naam", "")), g["id"])
            return terug("/beheer/backup", request, f"{os.path.basename(pad)} is opgehaald en staat nu in de lijst. U kunt hem "
                         "terugzetten.")
        if actie == "terugzetten":
            if str(f.get("bevestiging", "")).strip().upper() != "TERUGZETTEN":
                raise backup.BackupFout("Typ TERUGZETTEN om te bevestigen dat de huidige gegevens worden vervangen.")
            up = f.get("bestand")
            if hasattr(up, "read") and getattr(up, "filename", ""):
                data = await up.read()
            else:
                data = open(backup.pad_van(str(f.get("naam", ""))), "rb").read()
            m = backup.herstel(con, data, str(f.get("wachtwoord", "")), g["id"])
            request.session.clear()
            return render(request, "backup_teruggezet.html", con, m=m)
        raise HTTPException(400)
    ext, ext_lijst, ext_fout = extern.instellingen(con), None, None
    if request.query_params.get("extern") == "1" and ext["ingesteld"]:
        try:
            ext_lijst = extern.lijst(con)
        except extern.ExternFout as e:
            ext_fout = str(e)
    return render(request, "backup.html", con, lijst=backup.lijst(), inst=backup.instellingen(con), SOORTEN=backup.SOORTEN,
                  ext=ext, ext_lijst=ext_lijst, ext_fout=ext_fout, EXT_SOORTEN=extern.SOORTEN,
                  log=con.execute("SELECT l.*, g.gebruikersnaam FROM logboek l LEFT JOIN gebruiker g ON g.id=l.gebruiker_id "
                                  "WHERE l.actie LIKE '%back-up%' ORDER BY l.id DESC LIMIT 15").fetchall())


@met_login
async def backup_download(request: Request):
    con, g = request.state.con, request.state.g
    vereis_appbeheerder(request)
    naam = request.path_params["naam"]
    pad = backup.pad_van(naam)
    db.log(con, g["id"], None, "back-up gedownload", {"bestand": naam})
    return Response(open(pad, "rb").read(), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{naam}"', "Cache-Control": "no-store"})


@met_login
async def versie_pagina(request: Request):
    return render(request, "versie.html", request.state.con, versies=versie.wijzigingen(), huidig=versie.VERSIE)


# ------------------------------------------------------------------ register van aanduidingen

def _register_orgaan(request, oid, minimaal="lezer"):
    rol = vereis_orgaan(request, oid, minimaal)
    o = request.state.con.execute("SELECT o.*, c.korte_naam AS csb_naam FROM orgaan o JOIN csb c ON c.id=o.csb_id WHERE o.id=?",
                                  (oid,)).fetchone()
    if o is None:
        raise HTTPException(404)
    return o, rol


def _aanduiding(request, aid, minimaal="lezer"):
    a = request.state.con.execute("SELECT * FROM aanduiding WHERE id=?", (aid,)).fetchone()
    if a is None:
        raise HTTPException(404)
    o, rol = _register_orgaan(request, a["orgaan_id"], minimaal)
    return a, o, rol


@met_login
async def register_overzicht(request: Request):
    con, g = request.state.con, request.state.g
    oid = int(request.path_params["id"])
    o, rol = _register_orgaan(request, oid)
    if request.method == "POST":
        vereis_orgaan(request, oid, "beheerder")
        f = await formulier(request)
        aanduidingen.bewaar_logo_eisen(con, oid, f, g["id"])
        return terug(f"/orgaan/{oid}/register", request, "De eisen aan het logo zijn opgeslagen.")
    toon = request.query_params.get("toon", "geregistreerd")
    rijen = con.execute("SELECT id, nr, aanduiding, statutaire_naam, gemachtigde, pv_gemachtigde, besluit_datum, verzoek_datum, "
                        "status, geschrapt_op, schrap_grond, logo IS NOT NULL AS heeft_logo, waarborgsom_betaald, waarborgsom_terug "
                        "FROM aanduiding WHERE orgaan_id=? " + ("" if toon == "alle" else "AND status=? ") + "ORDER BY nr",
                        (oid,) if toon == "alle" else (oid, "geschrapt" if toon == "geschrapt" else "geregistreerd")).fetchall()
    periodes = con.execute("SELECT * FROM periode WHERE orgaan_id=? ORDER BY verkiezingsdatum DESC", (oid,)).fetchall()
    pid = request.query_params.get("periode")
    ctl = None
    if periodes:
        kies = next((p for p in periodes if str(p["id"]) == pid), periodes[0])
        ctl = aanduidingen.controle(con, kies["id"])
    log_ = con.execute("SELECT l.*, g.gebruikersnaam FROM aanduiding_log l LEFT JOIN gebruiker g ON g.id=l.gebruiker_id "
                       "WHERE l.orgaan_id=? ORDER BY l.id DESC LIMIT 30", (oid,)).fetchall()
    return render(request, "register.html", con, o=o, rol=rol, rijen=rijen,
                  waarschuwingen=request.session.pop("register_waarschuwingen", None), toon=toon, periodes=periodes, ctl=ctl,
                  eisen=aanduidingen.logo_eisen(con, oid), log=log_, json=json, ARTIKEL=aanduidingen.ARTIKEL,
                  WAARBORGSOM=aanduidingen.WAARBORGSOM, SCHRAPGRONDEN=aanduidingen.SCHRAPGRONDEN,
                  standaard_eisen=aanduidingen.LOGO_STANDAARD, is_voorbeeld=voorbeeld.is_voorbeeld_orgaan(con, oid))


@met_login
async def aanduiding_bewerk(request: Request):
    """Nieuwe registratie (pad /orgaan/{id}/register/nieuw) of bestaande (pad /aanduiding/{id})."""
    con, g = request.state.con, request.state.g
    if "oid" in request.path_params:
        oid = int(request.path_params["oid"])
        o, rol = _register_orgaan(request, oid)
        a = None
    else:
        a, o, rol = _aanduiding(request, int(request.path_params["id"]))
        oid = o["id"]
    if request.method == "POST":
        vereis_orgaan(request, oid, "medewerker")
        f = await formulier(request)
        actie = f.get("actie", "opslaan")
        if actie == "opslaan":
            velden = {k: str(f.get(k, "")) for k, _ in aanduidingen.VELDEN if k in f}
            aid, w = aanduidingen.opslaan(con, oid, velden, g["id"], a["id"] if a else None)
            up = f.get("logo")
            lw = []
            if hasattr(up, "read"):
                data = await up.read()
                if data:
                    lw = aanduidingen.zet_logo(con, aid, data, os.path.basename(up.filename or ""), str(f.get("logo_besluit_datum", "")),
                                               g["id"])
            w += [f"Logo: {x}" for x in lw]
            tekst = "De registratie is opgeslagen." if a else "De aanduiding is in het register opgenomen."
            if w:
                return terug(f"/aanduiding/{aid}", request, tekst + " Let op: " + " ".join(w), "let_op")
            return terug(f"/aanduiding/{aid}", request, tekst)
        if a is None:
            raise HTTPException(400)
        if actie == "logo":
            up = f.get("logo")
            data = await up.read() if hasattr(up, "read") else b""
            w = aanduidingen.zet_logo(con, a["id"], data, os.path.basename(getattr(up, "filename", "") or ""),
                                      str(f.get("logo_besluit_datum", "")), g["id"])
            if w:
                return terug(f"/aanduiding/{a['id']}", request, "Het logo is opgeslagen. Het voldoet niet aan alle ingestelde eisen: "
                             + " ".join(w), "let_op")
            return terug(f"/aanduiding/{a['id']}", request, "Het logo is opgeslagen en voldoet aan de ingestelde eisen.")
        if actie == "logo_weg":
            aanduidingen.verwijder_logo(con, a["id"], g["id"])
            return terug(f"/aanduiding/{a['id']}", request, "Het logo is verwijderd.")
        if actie == "schrappen":
            aanduidingen.schrap(con, a["id"], str(f.get("grond", "")), str(f.get("datum", "")), str(f.get("toelichting", "")).strip(),
                                g["id"])
            return terug(f"/aanduiding/{a['id']}", request, "De aanduiding is geschrapt. Maak het besluit en laat het bekendmaken.")
        if actie == "herstellen":
            aanduidingen.herstel(con, a["id"], g["id"], str(f.get("toelichting", "")).strip())
            return terug(f"/aanduiding/{a['id']}", request, "De schrapping is ongedaan gemaakt.")
        if actie == "vernietigen":
            vereis_orgaan(request, oid, "beheerder")
            aanduidingen.vernietig(con, a["id"], str(f.get("bevestiging", "")), g["id"])
            return terug(f"/orgaan/{oid}/register?toon=geschrapt", request, "Het verzoek en de stukken van deze registratie zijn vernietigd.")
        raise HTTPException(400)
    w = aanduidingen.waarschuwingen_aanduiding(con, oid, a["aanduiding"], a["id"]) if a else []
    logo_w, logo_eig = [], None
    if a is not None and a["logo"] is not None:
        try:
            logo_w, logo_eig = aanduidingen.controleer_logo(a["logo"], aanduidingen.logo_eisen(con, oid))
        except aanduidingen.RegisterFout as e:
            logo_w = [str(e)]
    log_ = con.execute("SELECT l.*, g.gebruikersnaam FROM aanduiding_log l LEFT JOIN gebruiker g ON g.id=l.gebruiker_id "
                       "WHERE l.aanduiding_id=? ORDER BY l.id DESC", (a["id"],)).fetchall() if a else []
    return render(request, "aanduiding.html", con, o=o, a=a, rol=rol, velden=aanduidingen.VELDEN, waarschuwingen=w,
                  logo_w=logo_w, logo_eig=logo_eig, eisen=aanduidingen.logo_eisen(con, oid), log=log_,
                  SCHRAPGRONDEN=aanduidingen.SCHRAPGRONDEN, ARTIKEL=aanduidingen.ARTIKEL, MAX_TEKENS=aanduidingen.MAX_TEKENS,
                  volgend=aanduidingen.volgend_nr(con, oid), WAARBORGSOM=aanduidingen.WAARBORGSOM)


@met_login
async def aanduiding_logo(request: Request):
    a, o, rol = _aanduiding(request, int(request.path_params["id"]))
    if a["logo"] is None:
        raise HTTPException(404)
    disp = "attachment" if request.query_params.get("download") else "inline"
    naam = (a["logo_naam"] or "logo").replace('"', "")
    return Response(a["logo"], media_type=a["logo_mime"] or "application/octet-stream",
                    headers={"Content-Disposition": f'{disp}; filename="{naam}"', "X-Content-Type-Options": "nosniff",
                             "Cache-Control": "private, no-store"})


@met_login
async def aanduiding_besluit(request: Request):
    con, g = request.state.con, request.state.g
    a, o, rol = _aanduiding(request, int(request.path_params["id"]), "medewerker")
    soort = request.query_params.get("soort", "registratie")
    code = {"registratie": "besluit_registratie_aanduiding", "schrapping": "besluit_schrapping_aanduiding"}.get(soort)
    if code is None:
        raise HTTPException(400)
    if soort == "schrapping" and a["status"] != "geschrapt":
        raise aanduidingen.RegisterFout("Leg eerst de schrapping vast; daarna kunt u het besluit maken.")
    ctx = aanduidingen.context(con, a["id"])
    e = sjablonen.effectief(con, code, o["csb_id"], o["id"])
    docx, _ = documenten.vul(e["docx"], {k: v for k, v in ctx.items() if not k.startswith("_")})
    naam = f"{ctx['kenmerk']}_{code}"
    with db.transactie(con):
        aanduidingen.log(con, o["id"], g["id"], f"besluit {soort} gemaakt", a["id"], {"aanduiding": a["aanduiding"]})
    if request.query_params.get("vorm") == "pdf":
        pdf = documenten.naar_pdf(docx)
        if pdf:
            return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{naam}.pdf"'})
    return Response(docx, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{naam}.docx"'})


@met_login
async def register_publicatie(request: Request):
    con, g = request.state.con, request.state.g
    oid = int(request.path_params["id"])
    o, rol = _register_orgaan(request, oid)
    q = request.query_params
    vd = aanduidingen.lees_datum(q.get("verkiezingsdatum", ""))
    pub = aanduidingen.publicatie(con, oid, vd, q.get("gemachtigden", "1") == "1")
    vorm = q.get("vorm", "docx")
    naam = f"register_aanduidingen_{o['domein_id'] or oid}_{date.today().isoformat()}"
    with db.transactie(con):
        aanduidingen.log(con, oid, g["id"], "publicatie register gemaakt", details={"vorm": vorm, "verkiezingsdatum": vd,
                                                                                     "aantal": len(pub["rijen"])})
    if vorm == "logos":
        return Response(aanduidingen.logos_zip(con, oid, pub), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="logos_{naam}.zip"'})
    if vorm == "csv":
        return Response(aanduidingen.publicatie_csv(pub), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{naam}.csv"'})
    docx = aanduidingen.publicatie_docx(con, oid, pub)
    if vorm == "pdf":
        pdf = documenten.naar_pdf(docx)
        if pdf:
            return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{naam}.pdf"'})
    return Response(docx, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{naam}.docx"'})



@met_login
async def aankomende_verkiezing(request: Request):
    con, g = request.state.con, request.state.g
    oid = int(request.path_params["id"])
    o, rol = _register_orgaan(request, oid)
    if request.method == "POST":
        vereis_orgaan(request, oid, "medewerker")
        f = await formulier(request)
        actie = f.get("actie")
        if actie == "nieuw":
            pid = deelname.nieuw_plan(con, oid, str(f.get("naam", "")), str(f.get("datum", "")), g["id"])
            return terug(f"/orgaan/{oid}/register/verkiezing?plan={pid}", request,
                         "De verkiezing is aangemaakt. Vink aan welke partijen meedoen en vul de lijstnummers in.")
        p = deelname.plan(con, int(f.get("plan", 0) or 0), oid)
        url = f"/orgaan/{oid}/register/verkiezing?plan={p['id']}"
        if actie == "bewaren":
            keuzes = {}
            for a in con.execute("SELECT id FROM aanduiding WHERE orgaan_id=? AND status='geregistreerd'", (oid,)):
                keuzes[a["id"]] = (f.get(f"mee_{a['id']}") == "1", f.get(f"nr_{a['id']}", ""))
            for d in con.execute("SELECT id FROM deelname WHERE plan_id=? AND aanduiding_id IS NULL", (p["id"],)):
                keuzes[("extra", d["id"])] = f.get(f"extra_nr_{d['id']}", "")
            deelname.bewaar(con, p, keuzes, g["id"])
            return terug(url, request, "De deelnemende partijen en lijstnummers zijn opgeslagen.")
        if actie == "extra":
            up = f.get("logo")
            data = await up.read() if hasattr(up, "read") else b""
            w = deelname.extra(con, p, str(f.get("naam", "")), str(f.get("lijstnummer", "")), data,
                               os.path.basename(getattr(up, "filename", "") or ""), g["id"])
            return terug(url, request, "De lijst is toegevoegd." + (" Let op, het logo: " + " ".join(w) if w else ""),
                         "let_op" if w else "ok")
        if actie == "extra_weg":
            deelname.verwijder_extra(con, p, int(f.get("deelname_id", 0) or 0), g["id"])
            return terug(url, request, "De lijst is verwijderd.")
        if actie == "plan_weg":
            deelname.verwijder_plan(con, p, g["id"])
            return terug(f"/orgaan/{oid}/register/verkiezing", request, "De verkiezing is verwijderd.")
        raise HTTPException(400)
    lijst = deelname.plannen(con, oid)
    kies = request.query_params.get("plan")
    p = next((x for x in lijst if str(x["id"]) == kies), lijst[0] if lijst else None)
    gegevens = deelname.regels(con, p) if p else None
    return render(request, "aankomende_verkiezing.html", con, o=o, rol=rol, plannen=lijst, p=None, plan=p, g_=gegevens)


@met_login
async def drukker_download(request: Request):
    con, g = request.state.con, request.state.g
    oid = int(request.path_params["id"])
    _register_orgaan(request, oid)
    p = deelname.plan(con, int(request.path_params["plan"]), oid)
    slug = re.sub(r"[^a-z0-9]+", "_", p["naam"].lower()).strip("_") or "verkiezing"
    if request.path_params["vorm"] == "zip":
        return Response(deelname.drukker_zip(con, p, g["id"]), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="logos_drukker_{slug}.zip"'})
    docx = deelname.overzicht_docx(con, p)
    pdf = documenten.naar_pdf(docx)
    if pdf:
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="logos_{slug}.pdf"'})
    return Response(docx, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="logos_{slug}.docx"'})


@met_login
async def register_voorbeeldbestand(request: Request):
    _register_orgaan(request, int(request.path_params["id"]))
    return Response(aanduidingen.voorbeeld_csv(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="voorbeeld_register_aanduidingen.csv"'})


@met_login
async def register_testbestand(request: Request):
    _register_orgaan(request, int(request.path_params["id"]))
    vorm = request.path_params["vorm"]
    if vorm not in ("csv", "xlsx"):
        raise HTTPException(404)
    mime = "text/csv; charset=utf-8" if vorm == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(voorbeeld.register_bestand(vorm), media_type=mime,
                    headers={"Content-Disposition": f'attachment; filename="testregister_aanduidingen_juinen.{vorm}"'})


@met_login
async def register_testgegevens(request: Request):
    con, g = request.state.con, request.state.g
    oid = int(request.path_params["id"])
    _register_orgaan(request, oid, "medewerker")
    await formulier(request)
    if not voorbeeld.is_voorbeeld_orgaan(con, oid):
        raise register.RegisterFout("Testgegevens kunnen alleen in het voorbeeld Juinen worden ingeladen.")
    uit = voorbeeld.laad_register(con, oid, g["id"])
    tekst = f"Het testregister van Juinen is ingeladen: {uit['toegevoegd']} registraties"
    if uit["overgeslagen"]:
        tekst += f", {len(uit['overgeslagen'])} stonden er al"
    return terug(f"/orgaan/{oid}/register", request, tekst + ".")


@met_login
async def register_inlezen(request: Request):
    con, g = request.state.con, request.state.g
    oid = int(request.path_params["id"])
    o, rol = _register_orgaan(request, oid, "medewerker")
    if request.method == "GET":
        return render(request, "register_inlezen.html", con, o=o, stap=1)
    f = await formulier(request)
    if f.get("stap") == "toewijzen":
        token = str(f.get("token", ""))
        map_ = _uploadmap(token)
        namen = os.listdir(map_) if os.path.isdir(map_) else []
        if not namen:
            raise register.RegisterFout("Het bestand is niet meer beschikbaar. Upload het opnieuw.")
        kop, rijen = aanduidingen.lees_tabel(open(os.path.join(map_, namen[0]), "rb").read(), namen[0])
        toewijzing = {}
        for i in range(len(kop)):
            v = str(f.get(f"kolom{i}", ""))
            if v:
                if v in toewijzing.values():
                    raise register.RegisterFout("Elk veld mag maar aan één kolom worden toegewezen.")
                toewijzing[i] = v
        uit = aanduidingen.importeer(con, oid, kop, rijen, toewijzing, str(f.get("bestaand", "overslaan")), g["id"])
        shutil.rmtree(map_, ignore_errors=True)
        delen = [f"{uit['toegevoegd']} registraties toegevoegd"]
        if uit["bijgewerkt"]:
            delen.append(f"{uit['bijgewerkt']} bestaande aangevuld")
        if uit["overgeslagen"]:
            delen.append(f"{len(uit['overgeslagen'])} al in het register en overgeslagen ({', '.join(uit['overgeslagen'][:5])}"
                         + (", …" if len(uit["overgeslagen"]) > 5 else "") + ")")
        tekst = "Het register is ingelezen: " + "; ".join(delen) + "."
        if uit["waarschuwingen"]:
            request.session["register_waarschuwingen"] = uit["waarschuwingen"][:50]
            return terug(f"/orgaan/{oid}/register", request, tekst + " Er zijn waarschuwingen; zie hieronder.", "let_op")
        return terug(f"/orgaan/{oid}/register", request, tekst)
    up = f.get("bestand")
    data = await up.read() if hasattr(up, "read") else b""
    if not data:
        raise register.RegisterFout("Kies een CSV- of Excel-bestand.")
    if len(data) > MAX_UPLOAD:
        raise register.RegisterFout("Het bestand is te groot.")
    naam = os.path.basename(up.filename or "register.csv")
    kop, rijen = aanduidingen.lees_tabel(data, naam)
    token = auth.nieuw_token()
    map_ = _uploadmap(token)
    os.makedirs(map_, exist_ok=True)
    with open(os.path.join(map_, naam), "wb") as fh:
        fh.write(data)
    return render(request, "register_inlezen.html", con, o=o, stap=2, token=token, bestandsnaam=naam, kop=kop, rijen=rijen[:8],
                  aantal=len(rijen), toewijzing=aanduidingen.raad_toewijzing(kop), velden=aanduidingen.VELDEN)


# ------------------------------------------------------------------ sjablonen

def _scopes(con, g):
    """Niveaus die deze gebruiker kan bekijken: (sleutel, omschrijving, niveau, csb_id, orgaan_id, mag_beheren)."""
    out = [("installatie", "Hele installatie (alle CSB's)", "installatie", None, None, bool(g["is_appbeheerder"]))]
    csbs = con.execute("SELECT * FROM csb ORDER BY korte_naam").fetchall()
    for c in csbs:
        if g["is_appbeheerder"] or auth.rol_voor_csb(con, g, c["id"]):
            out.append((f"csb:{c['id']}", f"{c['korte_naam']} – alle organen", "csb", c["id"], None,
                        sjablonen.mag_beheren(con, g, "csb", c["id"], None)))
    for o in auth.zichtbare_organen(con, g):
        out.append((f"orgaan:{o['id']}", f"{o['csb_naam']} – {o['naam']}", "orgaan", o["csb_id"], o["id"],
                    sjablonen.mag_beheren(con, g, "orgaan", o["csb_id"], o["id"])))
    return out


def _scope(con, g, sleutel):
    for x in _scopes(con, g):
        if x[0] == sleutel:
            return x
    raise HTTPException(403, "U hebt geen toegang tot dit niveau.")


def _vereis_beheer(sc):
    if not sc[5]:
        raise HTTPException(403, "Alleen een beheerder van dit niveau kan sjablonen wijzigen.")


@met_login
async def sjablonen_overzicht(request: Request):
    con, g = request.state.con, request.state.g
    scopes = _scopes(con, g)
    sleutel = request.query_params.get("niveau") or next((x[0] for x in scopes if x[5]), scopes[0][0])
    sc = _scope(con, g, sleutel)
    _, _, niveau, csb_id, orgaan_id, beheer = sc
    rijen = []
    for code in sjablonen.codes(con, csb_id, orgaan_id):
        e = sjablonen.effectief(con, code, csb_id, orgaan_id)
        eigen_hier = e["niveau"] == niveau and e["rij"] is not None
        rijen.append({"code": code, "e": e, "eigen_hier": eigen_hier,
                      "versies": sjablonen.versies(con, code, niveau, csb_id, orgaan_id) if beheer else []})
    return render(request, "sjablonen.html", con, scopes=scopes, sc=sc, rijen=rijen, velden=documenten.veldenlijst(),
                  ONTVANGERS=opmaak.ONTVANGERS)


@met_login
async def sjabloon_editor(request: Request):
    con, g = request.state.con, request.state.g
    if request.method == "POST":
        f = await formulier(request)
        q = f
    else:
        f, q = None, request.query_params
    sc = _scope(con, g, str(q.get("niveau", "")))
    _, _, niveau, csb_id, orgaan_id, beheer = sc
    code = str(q.get("code", "") or "")
    nieuw = not code
    melding_editor = None
    if f is None:
        if nieuw:
            titel, ontvanger = "", "benoemde"
            tekst = ("[briefhoofd]\n{{aanhef}},\n{{gemachtigde_zin}}\nTyp hier de tekst van de brief. Kies rechts een veld om "
                     "het in te voegen, bijvoorbeeld {{kandidaat_naam}}.\nMet vriendelijke groet,\n[ondertekening]")
        else:
            e = sjablonen.effectief(con, code, csb_id, orgaan_id)
            titel, ontvanger, tekst = e["titel"], e["ontvanger"], e["tekst"]
            if tekst is None:
                tekst = wordbrief.naar_opmaak(e["docx"])
                melding_editor = ("Het sjabloon dat nu geldt, is als Word-bestand geüpload. De editor toont de tekst daarvan; "
                                  "afbeeldingen, lettertypen en kop- en voetteksten vallen weg als u hier opslaat. Wilt u de "
                                  "Word-opmaak houden, gebruik dan 'Word aanpassen' op de lijst met sjablonen.")
        voorbeeld = opmaak.naar_html(tekst)
        return render(request, "sjabloon_editor.html", con, sc=sc, code=code, nieuw=nieuw, titel=titel, ontvanger=ontvanger,
                      tekst=tekst, voorbeeld=voorbeeld, melding_editor=melding_editor, groepen=dict(documenten.VELDGROEPEN),
                      velden=documenten.veldenlijst(), ONTVANGERS=opmaak.ONTVANGERS, onbekend=[])
    tekst = str(f.get("tekst", ""))
    titel = str(f.get("titel", "")).strip()
    ontvanger = str(f.get("ontvanger", "benoemde"))
    if code in opmaak.STANDAARD:
        titel, ontvanger = opmaak.STANDAARD[code]["titel"], opmaak.STANDAARD[code]["ontvanger"]
    bekend = set(documenten.veldenlijst())
    onbekend = sorted(v for v in opmaak.VELD.findall(tekst) if v not in bekend)
    actie = f.get("actie")
    if actie == "testdocument":
        docx, _ = documenten.vul(opmaak.naar_docx(tekst), opmaak.VOORBEELDWAARDEN)
        return Response(docx, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": 'attachment; filename="testdocument.docx"'})
    if actie == "opslaan":
        _vereis_beheer(sc)
        if onbekend:
            melding_editor = "Niet opgeslagen: onbekende velden " + ", ".join("{{%s}}" % v for v in onbekend) + "."
        else:
            if nieuw:
                code = sjablonen.nieuwe_code(titel)
                if code in opmaak.STANDAARD or con.execute("SELECT 1 FROM sjabloon WHERE code=?", (code,)).fetchone():
                    raise register.RegisterFout("Er is al een sjabloon met deze naam. Kies een andere naam.")
            sjablonen.opslaan(con, code, niveau, csb_id, orgaan_id, titel=titel, ontvanger=ontvanger, bron="editor",
                              tekst=tekst, gebruiker_id=g["id"])
            return terug(f"/sjablonen?niveau={quote(sc[0])}", request, f"Sjabloon '{titel}' is opgeslagen voor {sc[1]}.")
    return render(request, "sjabloon_editor.html", con, sc=sc, code="" if nieuw else code, nieuw=nieuw, titel=titel,
                  ontvanger=ontvanger, tekst=tekst, voorbeeld=opmaak.naar_html(tekst), melding_editor=melding_editor,
                  groepen=dict(documenten.VELDGROEPEN), velden=documenten.veldenlijst(), ONTVANGERS=opmaak.ONTVANGERS, onbekend=onbekend)


@met_login
async def sjabloon_actie(request: Request):
    con, g = request.state.con, request.state.g
    f = await formulier(request)
    sc = _scope(con, g, str(f.get("niveau", "")))
    _vereis_beheer(sc)
    _, _, niveau, csb_id, orgaan_id, _ = sc
    code = str(f.get("code", ""))
    actie = f.get("actie")
    terugurl = f"/sjablonen?niveau={quote(sc[0])}"
    if actie == "upload":
        up = f.get("bestand")
        data = await up.read() if hasattr(up, "read") else b""
        if not data:
            raise register.RegisterFout("Kies een Word-bestand (.docx).")
        onbekend = sjablonen.controleer_docx(data)
        e = sjablonen.effectief(con, code, csb_id, orgaan_id)
        sjablonen.opslaan(con, code, niveau, csb_id, orgaan_id, titel=e["titel"], ontvanger=e["ontvanger"], bron="upload",
                          docx=data, gebruiker_id=g["id"])
        tekst = f"Het Word-bestand is opgeslagen als nieuwe versie van '{e['titel']}' voor {sc[1]}."
        if onbekend:
            return terug(terugurl, request, tekst + " Let op, deze velden kent de app niet en blijven onveranderd in het "
                         "document staan: " + ", ".join("{{%s}}" % v for v in onbekend) + ".", "let_op")
        return terug(terugurl, request, tekst)
    if actie == "aanpassen":
        if code not in sjablonen.codes(con, csb_id, orgaan_id):
            raise HTTPException(404)
        e = sjablonen.effectief(con, code, csb_id, orgaan_id)
        cid = _nieuw_concept(con, g, sc, code, e["titel"], e["ontvanger"], f"{code}.docx", e["docx"])
        return terug(f"/sjablonen/brief/{cid}", request, "Het Word-bestand van dit sjabloon is geopend om aan te passen.")
    if actie == "uitzetten":
        sjablonen.uitzetten(con, code, niveau, csb_id, orgaan_id, g["id"])
        return terug(terugurl, request, "De eigen versie op dit niveau is uitgezet. Nu geldt weer het niveau erboven of de standaard.")
    if actie == "activeer":
        r = con.execute("SELECT * FROM sjabloon WHERE id=?", (int(f.get("versie_id", 0)),)).fetchone()
        if r is None or r["niveau"] != niveau or (niveau == "csb" and r["csb_id"] != csb_id) or (niveau == "orgaan" and r["orgaan_id"] != orgaan_id):
            raise HTTPException(404)
        sjablonen.activeer(con, r["id"], g["id"])
        return terug(terugurl, request, f"Versie {r['versie']} geldt nu.")
    raise HTTPException(400)


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _nieuw_concept(con, g, sc, code, titel, ontvanger, bestandsnaam, docx) -> int:
    con.execute("DELETE FROM sjabloon_concept WHERE op < ?", (_dagen_terug(30),))
    return con.execute(
        "INSERT INTO sjabloon_concept (scope, code, titel, ontvanger, bestandsnaam, docx, door, op) VALUES (?,?,?,?,?,?,?,?)",
        (sc[0], code, titel, ontvanger, bestandsnaam, docx, g["id"], db.nu())).lastrowid


def _dagen_terug(n: int) -> str:
    from datetime import datetime, timedelta
    return (datetime.now() - timedelta(days=n)).strftime("%Y-%m-%d")


@met_login
async def sjabloon_brief_upload(request: Request):
    """Een bestaande brief uploaden als begin van een (eigen) sjabloon."""
    con, g = request.state.con, request.state.g
    f = await formulier(request)
    sc = _scope(con, g, str(f.get("niveau", "")))
    _vereis_beheer(sc)
    up = f.get("bestand")
    data = await up.read() if hasattr(up, "read") else b""
    naam = getattr(up, "filename", "") or ""
    docx, omgezet = wordbrief.inlezen(data, naam)
    doel = str(f.get("doel", "") or "")
    if doel and doel not in sjablonen.codes(con, sc[3], sc[4]):
        raise HTTPException(400)
    if doel:
        e = sjablonen.effectief(con, doel, sc[3], sc[4])
        titel, ontvanger = e["titel"], e["ontvanger"]
    else:
        titel = str(f.get("titel", "")).strip() or os.path.splitext(naam)[0] or "Eigen brief"
        ontvanger = str(f.get("ontvanger", "benoemde"))
        if ontvanger not in opmaak.ONTVANGERS:
            ontvanger = "benoemde"
    cid = _nieuw_concept(con, g, sc, doel, titel, ontvanger, naam, docx)
    return terug(f"/sjablonen/brief/{cid}", request, (omgezet + " " if omgezet else "") +
                 "De brief is ingelezen. Vervang de gegevens die per brief verschillen door velden en sla daarna op.")


@met_login
async def sjabloon_brief(request: Request):
    """Een ingelezen brief klaarmaken: tekst door velden vervangen, testen, eventueel naar de editor, opslaan."""
    con, g = request.state.con, request.state.g
    cid = int(request.path_params["id"])
    c = con.execute("SELECT * FROM sjabloon_concept WHERE id=?", (cid,)).fetchone()
    if c is None:
        raise HTTPException(404, "Deze brief is niet (meer) gevonden. Concepten worden na 30 dagen opgeruimd.")
    sc = _scope(con, g, c["scope"])
    _vereis_beheer(sc)
    _, _, niveau, csb_id, orgaan_id, _ = sc
    hier = f"/sjablonen/brief/{cid}"
    if request.method == "POST":
        f = await formulier(request)
        actie = str(f.get("actie", ""))

        def bewaar(docx, tekst, soort="ok"):
            con.execute("UPDATE sjabloon_concept SET vorige=docx, docx=?, op=? WHERE id=?", (docx, db.nu(), cid))
            return terug(hier, request, tekst, soort)

        if actie == "vervang":
            docx, n = wordbrief.vervang(c["docx"], str(f.get("zoek", "")), str(f.get("veld", "")), f.get("alle") == "1")
            return bewaar(docx, f"{n} keer vervangen door {{{{{f.get('veld')}}}}}.")
        if actie == "voorstellen":
            docx, gedaan, niet, paren = c["docx"], 0, [], []
            i = 0
            while f"tekst_{i}" in f:
                if f.get(f"mee_{i}") == "1" and f.get(f"veld_{i}"):
                    paren.append((str(f.get(f"tekst_{i}")), str(f.get(f"veld_{i}"))))
                i += 1
            for tekst, veld in sorted(paren, key=lambda x: -len(x[0])):  # langste eerst
                try:
                    docx, n = wordbrief.vervang(docx, tekst, veld)
                    gedaan += n
                except wordbrief.BriefFout:
                    niet.append(tekst)
            if not gedaan:
                raise wordbrief.BriefFout("Vink ten minste één voorstel aan en kies een veld.")
            return bewaar(docx, f"{gedaan} vervangingen gedaan." + (" Niet gevonden: " + ", ".join(niet) if niet else ""),
                          "let_op" if niet else "ok")
        if actie == "ongedaan":
            if c["vorige"] is None:
                raise wordbrief.BriefFout("Er is niets om ongedaan te maken.")
            con.execute("UPDATE sjabloon_concept SET docx=vorige, vorige=NULL WHERE id=?", (cid,))
            return terug(hier, request, "De laatste wijziging is ongedaan gemaakt.")
        if actie == "nieuw_bestand":
            up = f.get("bestand")
            data = await up.read() if hasattr(up, "read") else b""
            docx, omgezet = wordbrief.inlezen(data, getattr(up, "filename", "") or "")
            return bewaar(docx, (omgezet + " " if omgezet else "") + "Het aangepaste bestand is ingelezen.")
        if actie == "gegevens":
            titel = str(f.get("titel", "")).strip() or c["titel"]
            ontvanger = str(f.get("ontvanger", c["ontvanger"]))
            if c["code"] or ontvanger not in opmaak.ONTVANGERS:
                ontvanger = c["ontvanger"]
            con.execute("UPDATE sjabloon_concept SET titel=?, ontvanger=? WHERE id=?", (titel if not c["code"] else c["titel"], ontvanger, cid))
            return terug(hier, request, "Opgeslagen.")
        if actie == "download":
            return Response(c["docx"], media_type=DOCX_MIME, headers={
                "Content-Disposition": f'attachment; filename="{sjablonen.nieuwe_code(c["titel"])[6:]}.docx"'})
        if actie == "test":
            docx, _ = documenten.vul(c["docx"], opmaak.VOORBEELDWAARDEN)
            return Response(docx, media_type=DOCX_MIME, headers={"Content-Disposition": 'attachment; filename="testdocument.docx"'})
        if actie == "naar_editor":
            tekst = wordbrief.naar_opmaak(c["docx"])
            nieuw = not c["code"]
            return render(request, "sjabloon_editor.html", con, sc=sc, code=c["code"], nieuw=nieuw, titel=c["titel"],
                          ontvanger=c["ontvanger"], tekst=tekst, voorbeeld=opmaak.naar_html(tekst),
                          melding_editor="De brief is omgezet naar de editor. Afbeeldingen, lettertypen, kop- en voetteksten "
                          "zijn weggevallen; de app zet zelf een briefhoofd en ondertekening als u die toevoegt. Controleer de "
                          "tekst en sla op.", groepen=dict(documenten.VELDGROEPEN), velden=documenten.veldenlijst(),
                          ONTVANGERS=opmaak.ONTVANGERS, onbekend=sorted(v for v in opmaak.VELD.findall(tekst)
                                                                        if v not in documenten.veldenlijst()))
        if actie == "weggooien":
            con.execute("DELETE FROM sjabloon_concept WHERE id=?", (cid,))
            return terug(f"/sjablonen?niveau={quote(sc[0])}", request, "De ingelezen brief is weggegooid.")
        if actie == "opslaan":
            _, onbekend = wordbrief.velden(c["docx"])
            if onbekend and f.get("toch") != "1":
                raise wordbrief.BriefFout("De brief bevat velden die de app niet kent: " + ", ".join("{{%s}}" % v for v in onbekend)
                                          + ". Vervang ze, of vink aan dat u toch wilt opslaan.")
            code = c["code"]
            if not code:
                code = sjablonen.nieuwe_code(c["titel"])
                if code in opmaak.STANDAARD or con.execute("SELECT 1 FROM sjabloon WHERE code=?", (code,)).fetchone():
                    raise register.RegisterFout("Er is al een sjabloon met deze naam. Geef de brief een andere naam.")
            sjablonen.opslaan(con, code, niveau, csb_id, orgaan_id, titel=c["titel"], ontvanger=c["ontvanger"], bron="upload",
                              docx=c["docx"], gebruiker_id=g["id"])
            con.execute("DELETE FROM sjabloon_concept WHERE id=?", (cid,))
            return terug(f"/sjablonen?niveau={quote(sc[0])}", request, f"Sjabloon '{c['titel']}' is opgeslagen voor {sc[1]}.")
        raise HTTPException(400)
    bekend, onbekend = wordbrief.velden(c["docx"])
    return render(request, "sjabloon_brief.html", con, c=c, sc=sc, voorbeeld=wordbrief.naar_html(c["docx"]),
                  voorstellen=wordbrief.suggesties(c["docx"]), bekend=bekend, onbekend=onbekend,
                  groepen=documenten.VELDGROEPEN, velden=documenten.veldenlijst(), ONTVANGERS=opmaak.ONTVANGERS,
                  bestaand=sjablonen.effectief(con, c["code"], csb_id, orgaan_id) if c["code"] else None)


@met_login
async def sjabloon_download(request: Request):
    """Het sjabloon dat op een niveau geldt (met de velden nog leeg), of een bepaalde versie."""
    con, g = request.state.con, request.state.g
    vid = request.query_params.get("versie")
    if vid:
        r = con.execute("SELECT * FROM sjabloon WHERE id=?", (int(vid),)).fetchone()
        if r is None:
            raise HTTPException(404)
        sleutel = "installatie" if r["niveau"] == "installatie" else f"{r['niveau']}:{r['csb_id'] if r['niveau'] == 'csb' else r['orgaan_id']}"
        _scope(con, g, sleutel)
        data, naam = r["docx"], f"{r['code']}_v{r['versie']}.docx"
    else:
        naam_param = request.path_params.get("naam") or request.query_params.get("code", "")
        sc = _scope(con, g, request.query_params.get("niveau", "installatie"))
        e = sjablonen.effectief(con, naam_param, sc[3], sc[4])
        data, naam = e["docx"], f"{naam_param}.docx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{naam}"'})


@met_login
async def logboek_beheer(request: Request):
    """Algemeen logboek van de hele installatie, alleen voor de applicatiebeheerder."""
    con, g = request.state.con, request.state.g
    vereis_appbeheerder(request)
    if request.method == "POST":
        f = await formulier(request)
        if f.get("actie") == "bewaren":
            try:
                inlog, alg = int(f.get("inlog") or 0), int(f.get("algemeen") or 0)
            except ValueError:
                raise register.RegisterFout("Vul de bewaartermijn in hele maanden in (0 = altijd bewaren).")
            if inlog < 0 or alg < 0 or inlog > 240 or alg > 240:
                raise register.RegisterFout("Kies een bewaartermijn tussen 0 en 240 maanden (0 = altijd bewaren).")
            with db.transactie(con):
                db.zet_instelling(con, "log_inlog_maanden", inlog)
                db.zet_instelling(con, "log_algemeen_maanden", alg)
                db.log(con, g["id"], None, "bewaartermijn logboek gewijzigd", {"inlog_maanden": inlog, "overig_maanden": alg})
            return terug("/beheer/logboek", request, "Bewaartermijn opgeslagen.")
        if f.get("actie") == "opruimen":
            weg = logmod.opruimen(con)
            return terug("/beheer/logboek", request,
                         f"Opgeruimd: {weg['inlog']} regels over inloggen en {weg['algemeen']} overige regels.")
        raise HTTPException(400)
    q = request.query_params
    filt = {k: q.get(k, "").strip() for k in ("soort", "periode_id", "gebruiker_id", "q", "van", "tot")}
    for k in ("van", "tot"):
        try:
            if filt[k]:
                date.fromisoformat(filt[k])
        except ValueError:
            filt[k] = ""
    for k in ("periode_id", "gebruiker_id"):
        if not filt[k].isdigit():
            filt[k] = ""
    if filt["soort"] not in logmod.SOORTEN:
        filt["soort"] = ""
    if q.get("vorm") == "csv":
        db.log(con, g["id"], None, "logboek gedownload", {k: v for k, v in filt.items() if v})
        return Response(logmod.csv_export(con, filt), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="logboek_{date.today():%Y%m%d}.csv"'})
    try:
        pagina = max(int(q.get("pagina", "1")), 1)
    except ValueError:
        pagina = 1
    regels, totaal = logmod.zoek(con, filt, pagina)
    from urllib.parse import urlencode
    return render(request, "logboek_beheer.html", con, regels=regels, totaal=totaal, pagina=pagina,
                  paginas=max((totaal + logmod.PER_PAGINA - 1) // logmod.PER_PAGINA, 1), filt=filt,
                  qs=urlencode({k: v for k, v in filt.items() if v}), SOORTEN=logmod.SOORTEN,
                  gebruikers=con.execute("SELECT id, gebruikersnaam FROM gebruiker ORDER BY gebruikersnaam").fetchall(),
                  perioden=con.execute("SELECT id, verkiezing_id FROM periode ORDER BY id DESC").fetchall(),
                  bewaar=logmod.bewaartermijnen(con), mislukt=logmod.mislukt_recent(con))


@met_login
async def logboek(request: Request):
    con = request.state.con
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid)
    regels = con.execute("SELECT l.*, g.gebruikersnaam FROM logboek l LEFT JOIN gebruiker g ON g.id=l.gebruiker_id "
                         "WHERE l.periode_id=? ORDER BY l.id DESC", (pid,)).fetchall()
    return render(request, "logboek.html", con, p=p, o=o, regels=regels)


async def onverwachte_fout(request: Request, exc: Exception):
    """Onverwachte fout: volledige traceback in de technische log, met een kenmerk dat ook op het scherm staat."""
    kenmerk = secrets.token_hex(4)
    try:
        uid = request.session.get("uid")
    except Exception:  # noqa: BLE001
        uid = None
    logmod.log.error("onverwachte fout %s bij %s %s (gebruiker %s)", kenmerk, request.method, request.url.path,
                     uid if uid else "-", exc_info=exc)
    try:
        con = get_con()
        try:
            db.log(con, uid, None, "onverwachte fout", {"kenmerk": kenmerk, "pad": request.url.path, "fout": type(exc).__name__})
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        pass
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>Fout · Zetelwacht</title>"
        "<p style='font-family:sans-serif;max-width:40em;margin:3em auto'>Er ging iets mis in Zetelwacht. "
        f"De fout is vastgelegd met kenmerk <b>{kenmerk}</b>; geef dat door aan de beheerder. "
        f"<a href='{u('/')}'>Terug naar het overzicht</a></p>", status_code=500)


async def fout(request: Request, exc: HTTPException):
    con = get_con()
    try:
        return templates.TemplateResponse(request, "fout.html", {"code": exc.status_code, "tekst": exc.detail, "gebruiker": huidige_gebruiker(request, con),
                                          "csrf": csrf_token(request), "melding": None}, status_code=exc.status_code)
    finally:
        con.close()


class Submap:
    """Laat de app werken onder een submap (BENOEMINGEN_PREFIX), ook achter een proxy.

    Werkt in beide gevallen: de proxy stuurt het pad mét de submap door (/benoemingen/inloggen),
    of hij haalt de submap er zelf af (/inloggen).
    """

    def __init__(self, app, prefix: str):
        self.app, self.prefix = app, prefix

    async def __call__(self, scope, receive, send):
        if self.prefix and scope["type"] in ("http", "websocket"):
            pad = scope.get("path", "")
            if pad == self.prefix or pad.startswith(self.prefix + "/"):
                rest = pad[len(self.prefix):] or "/"
                scope = dict(scope, path=rest, raw_path=rest.encode())
        return await self.app(scope, receive, send)


class Beveiligingskoppen:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def s(msg):
            if msg["type"] == "http.response.start":
                h = msg.setdefault("headers", [])
                h += [(b"x-frame-options", b"DENY"), (b"x-content-type-options", b"nosniff"),
                      (b"referrer-policy", b"same-origin"),
                      (b"content-security-policy", b"default-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'")]
            await send(msg)
        return await self.app(scope, receive, s)


def ruim_uploads_op(max_uur=24):
    map_ = os.path.join(db.DATA_DIR, "upload")
    if not os.path.isdir(map_):
        return
    grens = time.time() - max_uur * 3600
    for n in os.listdir(map_):
        p = os.path.join(map_, n)
        if os.path.getmtime(p) < grens:
            shutil.rmtree(p, ignore_errors=True)


def maak_app():
    logmod.stel_in()
    con = db.connect()
    db.init(con)
    con.close()
    ruim_uploads_op()
    routes = [
        Route("/", dashboard),
        Route("/installeren", installeren, methods=["GET", "POST"]),
        Route("/favicon.ico", favicon),
        Route("/inloggen", inloggen, methods=["GET", "POST"]),
        Route("/uitloggen", uitloggen, methods=["POST"]),
        Route("/wachtwoord", wachtwoord, methods=["GET", "POST"]),
        Route("/beheer", beheer, methods=["GET", "POST"]),
        Route("/beheer/backup", backup_pagina, methods=["GET", "POST"]),
        Route("/beheer/backup/{naam:str}", backup_download),
        Route("/versie", versie_pagina),
        Route("/csb/{id:int}", csb_instellingen, methods=["GET", "POST"]),
        Route("/csb/{id:int}/handtekening.png", csb_handtekening),
        Route("/orgaan/{id:int}", orgaan, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/inlezen", inlezen, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/register", register_overzicht, methods=["GET", "POST"]),
        Route("/orgaan/{oid:int}/register/nieuw", aanduiding_bewerk, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/register/inlezen", register_inlezen, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/register/publicatie", register_publicatie),
        Route("/orgaan/{id:int}/register/verkiezing", aankomende_verkiezing, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/register/verkiezing/{plan:int}/drukker.{vorm:str}", drukker_download),
        Route("/orgaan/{id:int}/register/voorbeeld.csv", register_voorbeeldbestand),
        Route("/orgaan/{id:int}/register/testbestand.{vorm:str}", register_testbestand),
        Route("/orgaan/{id:int}/register/testgegevens", register_testgegevens, methods=["POST"]),
        Route("/aanduiding/{id:int}", aanduiding_bewerk, methods=["GET", "POST"]),
        Route("/aanduiding/{id:int}/logo", aanduiding_logo),
        Route("/aanduiding/{id:int}/besluit", aanduiding_besluit),
        Route("/periode/{id:int}", periode, methods=["GET", "POST"]),
        Route("/periode/{id:int}/kennisgevingen", alle_kennisgevingen, methods=["POST"]),
        Route("/periode/{id:int}/logboek", logboek),
        Route("/periode/{id:int}/zetels", zetels),
        Route("/periode/{id:int}/vernietigen", vernietigen, methods=["POST"]),
        Route("/periode/{id:int}/bulk", bulk, methods=["POST"]),
        Route("/periode/{id:int}/download", download_documenten),
        Route("/kandidaat/{id:int}", kandidaat, methods=["GET", "POST"]),
        Route("/benoeming/{id:int}", benoeming, methods=["GET", "POST"]),
        Route("/vacature/{id:int}", vacature, methods=["GET", "POST"]),
        Route("/document/{id:int}.{fmt:str}", document_download),
        Route("/bestand/{id:int}", bestand_download),
        Route("/verklaring/{id:int}", verklaring_download),
        Route("/sjablonen", sjablonen_overzicht),
        Route("/sjablonen/bewerk", sjabloon_editor, methods=["GET", "POST"]),
        Route("/sjablonen/actie", sjabloon_actie, methods=["POST"]),
        Route("/sjablonen/download", sjabloon_download),
        Route("/sjablonen/brief", sjabloon_brief_upload, methods=["POST"]),
        Route("/beheer/feestdagen", feestdagen_pagina, methods=["GET", "POST"]),
        Route("/beheer/logboek", logboek_beheer, methods=["GET", "POST"]),
        Route("/sjablonen/brief/{id:int}", sjabloon_brief, methods=["GET", "POST"]),
        Route("/sjablonen/{naam:str}.docx", sjabloon_download),
        Mount("/static", StaticFiles(directory=os.path.join(HIER, "static")), name="static"),
    ]
    secure = HTTPS_AAN
    @contextlib.asynccontextmanager
    async def levensloop(app):
        taken = []
        if os.environ.get("BENOEMINGEN_BACKUP_PLANNER", "1") != "0":
            taken.append(asyncio.create_task(backup.planner()))
        if termijnen.online_aan():
            taken.append(asyncio.create_task(termijnen.planner()))
        taken.append(asyncio.create_task(logmod.planner()))
        logmod.log.info("Zetelwacht %s gestart (data %s, submap %s, https %s, back-upplanner %s, feestdagen online %s)",
                        versie.VERSIE, os.path.dirname(db.DB_PATH), PREFIX or "-", "aan" if HTTPS_AAN else "uit",
                        "aan" if os.environ.get("BENOEMINGEN_BACKUP_PLANNER", "1") != "0" else "uit",
                        "aan" if termijnen.online_aan() else "uit")
        try:
            yield
        finally:
            for t in taken:
                t.cancel()

    return Starlette(routes=routes, exception_handlers={HTTPException: fout, Exception: onverwachte_fout}, lifespan=levensloop,
                     middleware=[Middleware(Submap, prefix=PREFIX), Middleware(Beveiligingskoppen),
                                 Middleware(SessionMiddleware, secret_key=secret_key(), session_cookie="benoemingen",
                                            path=PREFIX or "/", max_age=8 * 3600, same_site="strict", https_only=secure)])


app = maak_app()
