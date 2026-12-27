"""Routes voor sjablonen: overzicht, editor, Word-sjablonen en bestaande brieven."""
from __future__ import annotations

import os
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from urllib.parse import quote
from . import auth, db, documenten, opmaak, register, sjablonen, voorbeeld, wordbrief
from .routes_beheer import beheer
from .web import formulier, met_login, render, terug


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
