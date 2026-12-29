"""Gedeelde onderdelen van de webapp: instellingen, templates, sessie, rechten en hulpfuncties voor de routes."""
from __future__ import annotations

import json
import os
import secrets
from datetime import date
from functools import wraps
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse
from starlette.templating import Jinja2Templates
from urllib.parse import quote
from . import (
    aanduidingen,
    auth,
    backup,
    brieven,
    db,
    deelname,
    documenten,
    logboek as logmod,
    nakijken,
    register,
    sjablonen,
    termijnen,
    versie,
    wordbrief,
)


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
templates.env.globals["kieskring_namen"] = register.kieskring_namen
templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else {}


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
    ctx.setdefault("nakijkstand", lambda did: (nakijken.standen(con, [did]) or {}).get(did, ""))
    ctx.setdefault("STAND", nakijken.STAND)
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
            if (not g["totp_geheim"] and not request.url.path.endswith("/tweestaps")
                    and db.instelling(con, "tweestaps_verplicht", "0") == "1"):
                return terug("/tweestaps", request, "Tweestapsverificatie is verplicht. Richt die eerst in.", "let_op")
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
