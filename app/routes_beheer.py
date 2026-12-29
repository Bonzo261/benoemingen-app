"""Routes voor de applicatiebeheerder en het CSB: beheer, CSB-instellingen en handtekening, feestdagen, back-up, logboek."""
from __future__ import annotations

import hashlib
import os
from datetime import date
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from . import auth, backup, db, extern, handtekening, logboek as logmod, register, termijnen, versie, voorbeeld
from .web import formulier, met_login, render, terug, vereis_appbeheerder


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
            elif actie == "tweestaps_verplicht":
                aan = f.get("verplicht") == "1"
                if aan and not g["totp_geheim"]:
                    raise register.RegisterFout("Zet eerst tweestapsverificatie voor uzelf aan (via uw naam rechtsboven); "
                                                "anders sluit u zichzelf buiten.")
                db.zet_instelling(con, "tweestaps_verplicht", "1" if aan else "0")
                db.log(con, g["id"], None, "tweestapsverificatie verplicht" if aan else "tweestapsverificatie niet meer verplicht")
            elif actie == "tweestaps_weg":
                uid = int(f["gebruiker_id"])
                if uid == g["id"]:
                    raise register.RegisterFout("Uw eigen tweestapsverificatie zet u uit via uw naam rechtsboven.")
                con.execute("UPDATE gebruiker SET totp_geheim='', totp_stap=0, herstelcodes='' WHERE id=?", (uid,))
                db.log(con, g["id"], None, "tweestapsverificatie uitgezet door beheerder", uid)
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
    return render(request, "beheer.html", con, csbs=csbs, organen=organen, gebruikers=gebruikers, rechten=rechten,
                  tweestaps_verplicht=db.instelling(con, "tweestaps_verplicht", "0") == "1")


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
