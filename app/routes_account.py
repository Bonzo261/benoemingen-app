"""Routes: installeren, inloggen en uitloggen, wachtwoord, dashboard en versie."""
from __future__ import annotations

import asyncio
import os
import time
from datetime import date
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse
from . import auth, db, logboek as logmod, meldingen, register
from .web import csrf_token, formulier, get_con, HIER, met_login, render, templates, terug, u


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
                    naar = str(f.get("naar") or "/")
                    naar = naar if naar.startswith("/") and not naar.startswith("//") else "/"
                    request.session.clear()
                    if g["totp_geheim"] or tweestaps_verplicht(con):
                        # het wachtwoord klopt; ingelogd is de gebruiker pas na de code (of na het inrichten)
                        request.session["stap2"] = {"uid": g["id"], "naar": naar, "t": int(time.time())}
                        return RedirectResponse(u("/inloggen/code" if g["totp_geheim"] else "/inloggen/inrichten"), status_code=303)
                    return _log_in(request, con, g, naar)
                db.log(con, g["id"] if g else None, None, "inloggen mislukt",
                       {"gebruikersnaam": naam[:80], "ip": logmod.ip(request),
                        "reden": "wachtwoord" if g else "onbekende of uitgeschakelde gebruikersnaam"})
                await asyncio.sleep(0.5)  # vertraagt raden, zonder de andere gebruikers te laten wachten
                fout = "Gebruikersnaam of wachtwoord klopt niet."
        return templates.TemplateResponse(request, "inloggen.html", {"csrf": csrf_token(request), "fout": fout,
                                          "naar": request.query_params.get("naar", "/"), "gebruiker": None, "melding": None})
    finally:
        con.close()


def tweestaps_verplicht(con) -> bool:
    return db.instelling(con, "tweestaps_verplicht", "0") == "1"


def _log_in(request, con, g, naar="/", hoe=""):
    request.session.clear()
    request.session["uid"] = g["id"]
    db.log(con, g["id"], None, "ingelogd", {"ip": logmod.ip(request), **({"met": hoe} if hoe else {})})
    return RedirectResponse(u(naar), status_code=303)


STAP2_GELDIG = 300  # seconden tussen wachtwoord en code


def _stap2(request, con):
    s = request.session.get("stap2")
    if not isinstance(s, dict) or int(time.time()) - int(s.get("t", 0)) > STAP2_GELDIG:
        request.session.pop("stap2", None)
        return None, None
    g = con.execute("SELECT * FROM gebruiker WHERE id=? AND actief=1", (s.get("uid"),)).fetchone()
    return (s, g) if g else (None, None)


async def inloggen_code(request: Request):
    """Tweede stap: de code uit de authenticator-app, of een herstelcode."""
    con = get_con()
    try:
        s, g = _stap2(request, con)
        if g is None or not g["totp_geheim"]:
            return terug("/inloggen", request, "Log opnieuw in met uw gebruikersnaam en wachtwoord.", "let_op")
        fout = None
        if request.method == "POST":
            f = await formulier(request)
            code = str(f.get("code", "")).strip()
            if logmod.mislukte_pogingen(con, g["gebruikersnaam"]) >= 5:
                request.session.pop("stap2", None)
                db.log(con, g["id"], None, "inloggen geblokkeerd", {"gebruikersnaam": g["gebruikersnaam"], "ip": logmod.ip(request)})
                return terug("/inloggen", request, "Te veel mislukte pogingen. Probeer het over een kwartier opnieuw.", "fout")
            stap = auth.controleer_totp(g["totp_geheim"], code, g["totp_stap"])
            if stap is not None:
                con.execute("UPDATE gebruiker SET totp_stap=? WHERE id=?", (stap, g["id"]))
                return _log_in(request, con, g, s["naar"], "code")
            rest = auth.gebruik_herstelcode(g["herstelcodes"], code) if len(code) >= 8 else None
            if rest is not None:
                con.execute("UPDATE gebruiker SET herstelcodes=? WHERE id=?", (rest, g["id"]))
                over = auth.aantal_herstelcodes(rest)
                r = _log_in(request, con, g, "/tweestaps", "herstelcode")
                request.session["melding"] = ["let_op", f"U bent ingelogd met een herstelcode. Er zijn er nog {over} over. "
                                              "Staat de app op een nieuwe telefoon? Richt hem hieronder opnieuw in."]
                return r
            db.log(con, g["id"], None, "inloggen mislukt", {"gebruikersnaam": g["gebruikersnaam"], "ip": logmod.ip(request),
                                                           "reden": "code"})
            await asyncio.sleep(0.5)
            fout = "Deze code klopt niet. Gebruik de nieuwste code uit de app, of een herstelcode."
        return templates.TemplateResponse(request, "inloggen_code.html", {"csrf": csrf_token(request), "fout": fout,
                                          "gebruiker": None, "melding": request.session.pop("melding", None)})
    finally:
        con.close()


async def inloggen_inrichten(request: Request):
    """Tweestapsverificatie is verplicht en nog niet ingericht: na het wachtwoord eerst de app koppelen."""
    con = get_con()
    try:
        s, g = _stap2(request, con)
        if g is None:
            return terug("/inloggen", request, "Log opnieuw in met uw gebruikersnaam en wachtwoord.", "let_op")
        if g["totp_geheim"]:
            return RedirectResponse(u("/inloggen/code"), status_code=303)
        fout, codes = None, None
        geheim = request.session.get("totp_nieuw") or auth.nieuw_totp_geheim()
        request.session["totp_nieuw"] = geheim
        if request.method == "POST":
            f = await formulier(request)
            stap = auth.controleer_totp(geheim, str(f.get("code", "")))
            if stap is None:
                fout = "Deze code klopt niet. Controleer of de tijd op de telefoon goed staat en probeer de nieuwste code."
            else:
                codes, opgeslagen = auth.nieuwe_herstelcodes()
                con.execute("UPDATE gebruiker SET totp_geheim=?, totp_stap=?, herstelcodes=? WHERE id=?",
                            (geheim, stap, opgeslagen, g["id"]))
                db.log(con, g["id"], None, "tweestapsverificatie aangezet")
                naar = s["naar"]
                _log_in(request, con, g, naar, "code")
                g = con.execute("SELECT * FROM gebruiker WHERE id=?", (g["id"],)).fetchone()
                return render(request, "tweestaps.html", con, codes=codes, naar=naar, aan=True)
        return templates.TemplateResponse(request, "tweestaps_inrichten.html", {
            "csrf": csrf_token(request), "fout": fout, "gebruiker": None, "melding": None, "geheim": geheim,
            "qr": auth.qr_data_uri(auth.totp_uri(geheim, g["gebruikersnaam"])), "verplicht": True})
    finally:
        con.close()


@met_login
async def tweestaps(request: Request):
    """Eigen tweestapsverificatie: aanzetten, nieuwe herstelcodes, uitzetten."""
    con, g = request.state.con, request.state.g
    verplicht = tweestaps_verplicht(con)
    fout, codes = None, None
    if request.method == "POST":
        f = await formulier(request)
        actie = f.get("actie")
        if actie == "aanzetten":
            geheim = request.session.get("totp_nieuw", "")
            stap = auth.controleer_totp(geheim, str(f.get("code", "")))
            if not geheim or stap is None:
                fout = "Deze code klopt niet. Controleer of de tijd op de telefoon goed staat en probeer de nieuwste code."
            else:
                codes, opgeslagen = auth.nieuwe_herstelcodes()
                con.execute("UPDATE gebruiker SET totp_geheim=?, totp_stap=?, herstelcodes=? WHERE id=?",
                            (geheim, stap, opgeslagen, g["id"]))
                request.session.pop("totp_nieuw", None)
                db.log(con, g["id"], None, "tweestapsverificatie aangezet")
        elif actie in ("uitzetten", "herstelcodes", "opnieuw"):
            if not auth.controleer_wachtwoord(str(f.get("wachtwoord", "")), g["wachtwoord"]):
                fout = "Het wachtwoord klopt niet."
            elif actie == "uitzetten" and verplicht:
                fout = "Tweestapsverificatie is verplicht gesteld door de applicatiebeheerder en kan niet uit."
            elif actie == "uitzetten":
                con.execute("UPDATE gebruiker SET totp_geheim='', totp_stap=0, herstelcodes='' WHERE id=?", (g["id"],))
                db.log(con, g["id"], None, "tweestapsverificatie uitgezet")
                return terug("/tweestaps", request, "Tweestapsverificatie staat uit.")
            elif actie == "herstelcodes":
                codes, opgeslagen = auth.nieuwe_herstelcodes()
                con.execute("UPDATE gebruiker SET herstelcodes=? WHERE id=?", (opgeslagen, g["id"]))
                db.log(con, g["id"], None, "nieuwe herstelcodes gemaakt")
            else:  # opnieuw koppelen, bijvoorbeeld op een nieuwe telefoon: eerst uit, dan meteen weer aanzetten
                con.execute("UPDATE gebruiker SET totp_geheim='', totp_stap=0 WHERE id=?", (g["id"],))
                request.session.pop("totp_nieuw", None)
                db.log(con, g["id"], None, "tweestapsverificatie opnieuw koppelen")
        else:
            raise HTTPException(400)
        g = con.execute("SELECT * FROM gebruiker WHERE id=?", (g["id"],)).fetchone()
    ctx = {}
    if not g["totp_geheim"]:
        geheim = request.session.get("totp_nieuw") or auth.nieuw_totp_geheim()
        request.session["totp_nieuw"] = geheim
        ctx = {"geheim": geheim, "qr": auth.qr_data_uri(auth.totp_uri(geheim, g["gebruikersnaam"]))}
    return render(request, "tweestaps.html", con, fout=fout, codes=codes, verplicht=verplicht, aan=bool(g["totp_geheim"]),
                  over=auth.aantal_herstelcodes(g["herstelcodes"]), naar="/", **ctx)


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
