"""Routes van het register van aanduidingen en logo's, en de deelnemende partijen voor de drukker."""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import date
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from . import aanduidingen, auth, db, deelname, documenten, register, sjablonen, voorbeeld
from .routes_periode import _uit_upload, _uploadmap, MAX_UPLOAD
from .web import formulier, met_login, render, terug, vereis_orgaan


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
        if actie == "kandidatenlijsten":
            up = f.get("bestand")
            data = await up.read(MAX_UPLOAD + 1) if hasattr(up, "read") else b""
            if not data:
                return terug(url, request, "Kies een bestand met de kandidatenlijsten (230b of 230c, of een zip).", "fout")
            if len(data) > MAX_UPLOAD:
                return terug(url, request, "Het bestand is te groot.", "fout")
            try:
                bestanden = _uit_upload(os.path.basename(getattr(up, "filename", "") or "upload"), data)
                meldingen = deelname.uit_kandidatenlijsten(con, p, bestanden, g["id"])
            except (register.RegisterFout, deelname.DeelnameFout) as e:
                return terug(url, request, str(e), "fout")
            let_op = [t for s_, t in meldingen if s_ != "ok"]
            return terug(url, request, " ".join(t for s_, t in meldingen if s_ == "ok") + (" " + " ".join(let_op) if let_op else ""),
                         "let_op" if let_op else "ok")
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
