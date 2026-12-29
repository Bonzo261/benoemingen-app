"""Routes rond een orgaan en een zittingsperiode: uitslag inlezen, periode, kandidaten, benoemingen, vacatures, documenten."""
from __future__ import annotations

import io
import os
import shutil
import zipfile
from datetime import date
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from . import aanduidingen, agenda, auth, brieven, db, documenten, eml, nakijken, overzicht, register, sjablonen
from .web import (
    datum_veld,
    formulier,
    kandidaat_naam,
    mag_fn,
    met_login,
    periode_en_orgaan,
    render,
    STATUS,
    terug,
    u,
    vereis_orgaan,
    vereis_wijzigbaar,
)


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
        stemwaarden = {k[10:]: v for k, v in f.items() if k.startswith("stemwaarde")}
        pid, m2 = register.importeer(con, oid, inv, gelezen, g["id"], zetels, stemwaarden)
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
    stemmen_per_kk = {}
    if inv.def110a and inv.t510 and inv.def110a.verkiezing.categorie == "EK":
        stemmen_per_kk = {kk: sum(e["lijst"].values())
                          for kk, e in eml.eenheid_per_kieskring(inv.t510, inv.def110a.kieskringen).items()}
    return render(request, "inlezen.html", con, o=o, stap=2, inv=inv, meldingen=meld, overzicht=overzicht, token=token,
                  stemmen_per_kk=stemmen_per_kk,
                  checklist=checklist, kandidaten=kandidaten, met_adres=met_adres, met_gem=met_gem,
                  kan=not ontbreekt and not [m for m in meld if m[0] == "fout"])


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
    standen = nakijken.standen(con, [d["id"] for d in docs])
    heeft_uitslag_benoemingen = con.execute("SELECT 1 FROM benoeming WHERE periode_id=? AND soort='uitslag'", (pid,)).fetchone() is not None
    return render(request, "periode.html", con, geschiedenis=overzicht.geschiedenis(con, pid), restzetels=overzicht.restzetels(con, pid),
                  controle520=register.controleer_opgeslagen_520(con, pid),
                  getoetst_lijstengroepen=register.GETOETST_LIJSTENGROEPEN, p=p, o=o, rol=rol, lijsten=lijsten, per_lijst=per_lijst, benoemingen=benoemingen,
                  van_rechtswege=van_rechtswege, vervangingen=vervangingen,
                  laatste=set(request.session.pop("laatste_documenten", [])), BULK_SJABLONEN=brieven.BULK_SJABLONEN,
                  eigen=sjablonen.eigen_sjablonen(con, o["csb_id"], o["id"]), ctl=aanduidingen.controle(con, pid), vacatures=vacatures, bestanden=bestanden, adres_ids=adres_ids, documenten=docs, standen=standen, STAND=nakijken.STAND,
                  collega_s=nakijken.collega_s(con, o["id"], g["id"]), heeft_uitslag=heeft_uitslag_benoemingen,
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
    params = request.query_params
    if request.method == "POST":
        params = await formulier(request)
    ids = [int(x) for x in params.getlist("d") if str(x).isdigit()]
    if not ids:
        raise register.RegisterFout("Selecteer eerst een of meer documenten.")
    if request.method == "POST" and params.get("vorm") == "nakijken":
        vereis_orgaan(request, o["id"], "medewerker")
        vereis_wijzigbaar(p)
        eigen = [r[0] for r in con.execute(f"SELECT id FROM document WHERE periode_id=? AND id IN ({','.join('?' * len(ids))})",
                                           [pid, *ids])]
        c = str(params.get("controleur", ""))
        with db.transactie(con):
            n = nakijken.vraag(con, eigen, request.state.g["id"], int(c) if c.isdigit() else None, str(params.get("toelichting", "")))
        return terug(f"/periode/{pid}#documenten", request, f"{n} document(en) ter controle voorgelegd.")
    docs = con.execute(f"SELECT * FROM document WHERE periode_id=? AND id IN ({','.join('?' * len(ids))}) ORDER BY id",
                       [pid, *ids]).fetchall()
    if not docs:
        raise HTTPException(404)
    naam = f"{p['verkiezing_id']}_documenten"
    if params.get("vorm") == "pdf":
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
            k0 = con.execute("SELECT * FROM kandidaat WHERE id=?", (kid,)).fetchone()
            if register.ontslag_wacht_op_herleving(con, k0, str(f.get("reden"))) and f.get("direct") != "1":
                dag = register.plan_ontslag_bij_herleving(con, kid, str(f.get("reden")), datum_veld(f, "datum"), g["id"],
                                                          str(f.get("toelichting", "")))
                return terug(f"/kandidaat/{kid}", request, f"Vastgelegd: het ontslag gaat in op {dag[8:10]}-{dag[5:7]}-{dag[:4]}, de dag "
                             "waarop het lidmaatschap herleeft. Tot dan blijft de vervanger. Op die dag valt de plaats open en "
                             "staat de vacature klaar.")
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
async def tussentijds(request: Request):
    """Tussentijdse benoeming in stappen: lid kiezen, vast of tijdelijk, daarna de opvolger op de vacaturepagina."""
    con, g = request.state.con, request.state.g
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid, "medewerker")
    vereis_wijzigbaar(p)
    if request.method == "POST":
        f = await formulier(request)
        kid = str(f.get("kandidaat_id", "")).strip()
        k = con.execute("SELECT * FROM kandidaat WHERE id=? AND periode_id=?", (int(kid) if kid.isdigit() else 0, pid)).fetchone()
        if k is None or k["status"] not in ("lid", "tijdelijk_ontslag"):
            raise register.RegisterFout("Kies het lid van wie de plaats openvalt.")
        soort = str(f.get("soort", ""))
        if soort == "vast" and register.ontslag_wacht_op_herleving(con, k, str(f.get("reden", ""))) and f.get("direct") != "1":
            dag = register.plan_ontslag_bij_herleving(con, k["id"], str(f.get("reden", "")), datum_veld(f, "datum"), g["id"],
                                                      str(f.get("toelichting", "")))
            return terug(f"/kandidaat/{k['id']}", request, f"Vastgelegd: het ontslag gaat in op {dag[8:10]}-{dag[5:7]}-{dag[:4]}, de "
                         "dag waarop het lidmaatschap herleeft. Tot dan blijft de vervanger. Op die dag valt de plaats open.")
        if soort == "vast":
            vid = register.registreer_vertrek(con, k["id"], str(f.get("reden", "")), datum_veld(f, "datum"), g["id"],
                                              str(f.get("toelichting", "")))
            if vid is None:
                return terug(f"/kandidaat/{k['id']}", request, "Vastgelegd. De tijdelijke vervanging was al afgelopen; er is geen "
                             "plaats te vervullen.")
        elif soort == "tijdelijk":
            bev = str(f.get("bevallingsdatum", "")).strip()
            vid = register.verleen_tijdelijk_ontslag(
                con, k["id"], str(f.get("reden_tijdelijk", "")), datum_veld(f, "besluit_datum"), datum_veld(f, "ingangsdatum"),
                g["id"], bevallingsdatum=datum_veld(f, "bevallingsdatum") if bev else "",
                toelichting=str(f.get("toelichting", "")))
        else:
            raise register.RegisterFout("Kies of het om een vaste opvolging of een tijdelijke vervanging gaat.")
        return terug(f"/vacature/{vid}", request, "De opengevallen plaats is vastgelegd. Hieronder staat wie in aanmerking komt.")
    lijsten = con.execute("SELECT * FROM lijst WHERE periode_id=? ORDER BY nr", (pid,)).fetchall()
    leden = [(l, con.execute("SELECT * FROM kandidaat WHERE lijst_id=? AND status IN ('lid','tijdelijk_ontslag') ORDER BY rang",
                             (l["id"],)).fetchall()) for l in lijsten]
    leden = [(l, ks) for l, ks in leden if ks]
    lijst = str(request.query_params.get("lijst", ""))
    if lijst.isdigit() and any(l["id"] == int(lijst) for l, _ in leden):
        leden = [(l, ks) for l, ks in leden if l["id"] == int(lijst)]
    gekozen = str(request.query_params.get("lid", ""))
    return render(request, "tussentijds.html", con, p=p, o=o, rol=rol, leden=leden, een_lijst=lijst.isdigit() and len(leden) == 1,
                  gekozen=int(gekozen) if gekozen.isdigit() else None, REDENEN_TIJDELIJK=register.REDENEN_TIJDELIJK,
                  mag=mag_fn(rol, p))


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
        if actie in ("w2_maken", "w2_upload"):
            kid = str(f.get("kandidaat_id", "")).strip()
            k = con.execute("SELECT * FROM kandidaat WHERE id=? AND periode_id=?",
                            (int(kid) if kid.isdigit() else 0, v["periode_id"])).fetchone()
            if k is None:
                raise HTTPException(404)
            if actie == "w2_maken":
                brieven.maak_voor_kandidaat(con, k["id"], "verklaring_w2", g["id"], vid)
                return terug(f"/vacature/{vid}#opvolger", request, "Het formulier verklaring W 2 is gemaakt. Het staat hieronder "
                             "bij de documenten.")
            up = f.get("bestand")
            data = await up.read() if hasattr(up, "read") else b""
            register.registreer_verklaring(con, k["id"], str(f.get("reikwijdte", "")), vid, datum_veld(f, "datum"),
                                           getattr(up, "filename", "") or "", data, g["id"], str(f.get("toelichting", "")).strip())
            return terug(f"/vacature/{vid}#opvolger", request, f"De verklaring W 2 van {kandidaat_naam(k)} is vastgelegd. "
                         "Hieronder staat wie nu in aanmerking komt.")
        if actie == "brieven":
            b = con.execute("SELECT id FROM benoeming WHERE vacature_id=? ORDER BY id DESC LIMIT 1", (vid,)).fetchone()
            if b is None:
                raise register.RegisterFout("Er is nog niemand benoemd in deze plaats.")
            gemaakt, overgeslagen, al = brieven.maak_tussentijds(con, b["id"], g["id"])
            tekst = f"{len(gemaakt)} document(en) gemaakt." if gemaakt else "Er is geen nieuw document gemaakt."
            if al:
                tekst += " Bestond al: " + "; ".join(al) + "."
            if overgeslagen:
                tekst += " Niet gemaakt: " + " ".join(overgeslagen)
            return terug(f"/vacature/{vid}#brieven", request, tekst, "let_op" if overgeslagen else "ok")
        lijst_keuze = str(f.get("lijst_id", "")).strip()
        register.benoem_opvolger(con, vid, datum_veld(f, "datum"), g["id"],
                                       int(lijst_keuze) if lijst_keuze.isdigit() else None,
                                       str(f.get("toelichting_keuze", "")).strip())
        return terug(f"/vacature/{vid}#brieven", request, "De {} is benoemd. Maak nu de brieven.".format(
            "vervanger" if v["soort"] == "tijdelijk" else "opvolger"))
    weg = con.execute("SELECT * FROM kandidaat WHERE id=?", (v["kandidaat_id"],)).fetchone()
    l = con.execute("SELECT * FROM lijst WHERE id=?", (v["lijst_id"],)).fetchone()
    opv, uit, melding = register.zoek_opvolger(con, vid) if v["status"] == "open" else (None, [], None)
    lu = register.lijstuitputting(con, vid) if (v["status"] == "open" and opv is None) or \
        con.execute("SELECT 1 FROM zetel_overgang WHERE vacature_id=?", (vid,)).fetchone() else None
    vdocs = con.execute("SELECT d.id, d.titel, d.op, d.pdf IS NOT NULL AS heeft_pdf FROM document d "
                        "LEFT JOIN benoeming b ON b.id=d.benoeming_id WHERE d.vacature_id=? OR b.vacature_id=? ORDER BY d.id DESC",
                        (vid, vid)).fetchall()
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
                  w2docs=con.execute("SELECT id, titel, op, pdf IS NOT NULL AS heeft_pdf FROM document WHERE kandidaat_id=? "
                                     "AND sjabloon='verklaring_w2' ORDER BY id DESC", (opv["id"],)).fetchall() if opv else [],
                  opv_lijst=con.execute("SELECT * FROM lijst WHERE id=?", (opv["lijst_id"],)).fetchone() if opv else None,
                  mag=mag_fn(rol, p))


@met_login
async def document_pagina(request: Request):
    """Eén document: downloaden en laten nakijken door een collega (vier ogen, niet verplicht)."""
    con, g = request.state.con, request.state.g
    did = int(request.path_params["id"])
    d = con.execute("SELECT d.id, d.periode_id, d.benoeming_id, d.kandidaat_id, d.vacature_id, d.sjabloon, d.titel, d.op, d.door, "
                    "d.ontvanger_adres, d.pdf IS NOT NULL AS heeft_pdf, m.naam AS maker FROM document d "
                    "LEFT JOIN gebruiker m ON m.id=d.door WHERE d.id=?", (did,)).fetchone()
    if d is None:
        raise HTTPException(404)
    p, o, rol = periode_en_orgaan(request, d["periode_id"])
    if request.method == "POST":
        f = await formulier(request)
        actie = f.get("actie")
        with db.transactie(con):
            if actie == "vraag":
                vereis_orgaan(request, o["id"], "medewerker")
                vereis_wijzigbaar(p)
                c = str(f.get("controleur", ""))
                nakijken.vraag(con, [did], g["id"], int(c) if c.isdigit() else None, str(f.get("toelichting", "")))
                tekst = "Het document ligt ter controle."
            elif actie in ("akkoord", "opmerking"):
                nakijken.beoordeel(con, did, g, actie == "akkoord", str(f.get("opmerking", "")))
                tekst = "Nagekeken: akkoord." if actie == "akkoord" else "Uw opmerking is vastgelegd."
            elif actie == "intrekken":
                vereis_orgaan(request, o["id"], "medewerker")
                nakijken.trek_in(con, did, g["id"])
                tekst = "Het verzoek is ingetrokken."
            else:
                raise HTTPException(400)
        return terug(f"/document/{did}", request, tekst)
    kid = d["kandidaat_id"]
    if not kid and d["benoeming_id"]:
        kid = con.execute("SELECT kandidaat_id FROM benoeming WHERE id=?", (d["benoeming_id"],)).fetchone()[0]
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kid,)).fetchone() if kid else None
    laatste = nakijken.laatste(con, did)
    return render(request, "document.html", con, d=d, p=p, o=o, rol=rol, k=k, laatste=laatste,
                  geschiedenis=nakijken.geschiedenis(con, did), collega_s=nakijken.collega_s(con, o["id"], g["id"]),
                  mag_beoordelen=nakijken.mag_beoordelen(con, laatste, g), STAND=nakijken.STAND, mag=mag_fn(rol, p))


@met_login
async def agenda_download(request: Request):
    """Een termijn als agenda-afspraak (.ics)."""
    import re
    con = request.state.con
    soort, id_ = request.path_params["soort"], int(request.path_params["id"])
    a = agenda.afspraak(con, soort, id_)
    if a is None:
        raise HTTPException(404, "Deze termijn loopt niet meer.")
    pid, dag, titel, omschrijving, pad, naam = a
    periode_en_orgaan(request, pid)
    url = f"{request.url.scheme}://{request.url.netloc}{u(pad)}"
    data = agenda.ics(f"zetelwacht-{soort}-{id_}@{request.url.hostname or 'zetelwacht'}", dag, titel, omschrijving, url)
    naam = re.sub(r"[^A-Za-z0-9_-]+", "_", naam)[:60] or "termijn"
    return Response(data, media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{naam}.ics"'})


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


@met_login
async def logboek(request: Request):
    con = request.state.con
    pid = int(request.path_params["id"])
    p, o, rol = periode_en_orgaan(request, pid)
    regels = con.execute("SELECT l.*, g.gebruikersnaam FROM logboek l LEFT JOIN gebruiker g ON g.id=l.gebruiker_id "
                         "WHERE l.periode_id=? ORDER BY l.id DESC", (pid,)).fetchall()
    return render(request, "logboek.html", con, p=p, o=o, regels=regels)
