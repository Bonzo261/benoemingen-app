"""Routes: installeren, inloggen en uitloggen, wachtwoord, dashboard en versie."""
from __future__ import annotations

import asyncio
import os
from datetime import date
from starlette.requests import Request
from starlette.responses import RedirectResponse
from . import auth, db, logboek as logmod, meldingen, register
from .web import csrf_token, formulier, fout, get_con, HIER, met_login, render, templates, terug, u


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
