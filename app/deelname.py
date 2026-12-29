"""Deelname aan een aankomende verkiezing en het logopakket voor de drukker.

Het centraal stembureau legt per aankomende verkiezing vast welke partijen meedoen, met hun lijstnummer
(na de nummering van de kandidatenlijsten). Op basis daarvan maakt de app een zip voor de drukker: de logo's
als originele bestanden, genoemd naar lijstnummer, met een overzicht (CSV en PDF) en de controle op de
ingestelde logo-eisen. De logo's worden niet bewerkt: de drukker krijgt precies het geregistreerde bestand.
"""
from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from datetime import date

from . import aanduidingen as A
from . import db, documenten, eml


class DeelnameFout(ValueError):
    pass


def plannen(con, orgaan_id):
    return con.execute("SELECT * FROM verkiezing_plan WHERE orgaan_id=? ORDER BY datum DESC, id DESC", (orgaan_id,)).fetchall()


def nieuw_plan(con, orgaan_id, naam: str, datum: str, gebruiker_id) -> int:
    d = A.lees_datum(datum)
    if not (naam or "").strip() or not d:
        raise DeelnameFout("Vul de naam van de verkiezing en de dag van stemming in.")
    with db.transactie(con):
        pid = con.execute("INSERT INTO verkiezing_plan (orgaan_id, naam, datum, aangemaakt) VALUES (?,?,?,?)",
                          (orgaan_id, naam.strip(), d, db.nu())).lastrowid
        A.log(con, orgaan_id, gebruiker_id, "aankomende verkiezing aangemaakt", details={"naam": naam.strip(), "datum": d})
    return pid


def plan(con, plan_id, orgaan_id):
    p = con.execute("SELECT * FROM verkiezing_plan WHERE id=? AND orgaan_id=?", (plan_id, orgaan_id)).fetchone()
    if p is None:
        raise DeelnameFout("Deze verkiezing bestaat niet (meer).")
    return p


def regels(con, p) -> dict:
    """Alle geregistreerde aanduidingen en de extra lijsten, met deelname, lijstnummer en waarschuwingen."""
    uiterste = A.uiterste_verzoekdatum(p["datum"])
    eisen = A.logo_eisen(con, p["orgaan_id"])
    deel = {d["aanduiding_id"]: d for d in con.execute("SELECT * FROM deelname WHERE plan_id=? AND aanduiding_id IS NOT NULL",
                                                       (p["id"],))}
    uit = []
    for a in con.execute("SELECT * FROM aanduiding WHERE orgaan_id=? AND status='geregistreerd' ORDER BY nr", (p["orgaan_id"],)):
        d = deel.get(a["id"])
        datum = a["verzoek_datum"] or a["besluit_datum"]
        uit.append({"soort": "register", "id": a["id"], "a": a, "d": d, "mee": d is not None, "naam": a["aanduiding"],
                    "lijstnummer": d["lijstnummer"] if d else None, "logo": a["logo"], "logo_mime": a["logo_mime"],
                    "logo_naam": a["logo_naam"], "te_laat": bool(uiterste and datum and datum > uiterste)})
    for d in con.execute("SELECT * FROM deelname WHERE plan_id=? AND aanduiding_id IS NULL ORDER BY lijstnummer, id", (p["id"],)):
        uit.append({"soort": "extra", "id": d["id"], "a": None, "d": d, "mee": True, "naam": d["naam"],
                    "lijstnummer": d["lijstnummer"], "logo": d["logo"], "logo_mime": d["logo_mime"], "logo_naam": d["logo_naam"],
                    "te_laat": False})
    nummers = [r["lijstnummer"] for r in uit if r["mee"] and r["lijstnummer"]]
    for r in uit:
        w = []
        if r["mee"]:
            if not r["lijstnummer"]:
                w.append("geen lijstnummer")
            elif nummers.count(r["lijstnummer"]) > 1:
                w.append(f"lijstnummer {r['lijstnummer']} komt vaker voor")
            if r["te_laat"]:
                w.append(f"het registratieverzoek kwam na {uiterste[8:10]}-{uiterste[5:7]}-{uiterste[:4]}: de aanduiding geldt nog niet "
                         "voor deze verkiezing")
            if r["logo"] is not None:
                try:
                    lw, eig = A.controleer_logo(r["logo"], eisen)
                    r["eigenschappen"] = eig
                    w += [f"logo: {x}" for x in lw]
                except A.RegisterFout as e:
                    w.append(f"logo: {e}")
        r["waarschuwingen"] = w
    mee = sorted([r for r in uit if r["mee"]], key=lambda r: (r["lijstnummer"] is None, r["lijstnummer"] or 0, r["naam"]))
    return {"plan": p, "regels": uit, "mee": mee, "uiterste": uiterste, "eisen": eisen,
            "zonder_logo": [r for r in mee if r["logo"] is None]}


def bewaar(con, p, keuzes: dict, gebruiker_id):
    """keuzes: {aanduiding_id: (mee: bool, lijstnummer: str)} en {('extra', deelname_id): lijstnummer}."""
    def nummer(x):
        x = str(x or "").strip()
        if not x:
            return None
        if not x.isdigit() or int(x) < 1:
            raise DeelnameFout("Een lijstnummer is een positief geheel getal.")
        return int(x)

    with db.transactie(con):
        for sleutel, waarde in keuzes.items():
            if isinstance(sleutel, tuple):
                con.execute("UPDATE deelname SET lijstnummer=? WHERE id=? AND plan_id=? AND aanduiding_id IS NULL",
                            (nummer(waarde), sleutel[1], p["id"]))
                continue
            mee, nr = waarde
            if not con.execute("SELECT 1 FROM aanduiding WHERE id=? AND orgaan_id=?", (sleutel, p["orgaan_id"])).fetchone():
                continue
            if mee:
                con.execute("INSERT INTO deelname (plan_id, aanduiding_id, lijstnummer) VALUES (?,?,?) "
                            "ON CONFLICT(plan_id, aanduiding_id) DO UPDATE SET lijstnummer=excluded.lijstnummer",
                            (p["id"], sleutel, nummer(nr)))
            else:
                con.execute("DELETE FROM deelname WHERE plan_id=? AND aanduiding_id=?", (p["id"], sleutel))
        A.log(con, p["orgaan_id"], gebruiker_id, "deelname aankomende verkiezing bijgewerkt",
              details={"verkiezing": p["naam"],
                       "aantal": con.execute("SELECT COUNT(*) FROM deelname WHERE plan_id=?", (p["id"],)).fetchone()[0]})


def extra(con, p, naam: str, lijstnummer: str, logo: bytes, logo_naam: str, gebruiker_id) -> list[str]:
    naam = (naam or "").strip()
    if not naam:
        raise DeelnameFout("Vul de aanduiding van de lijst in.")
    nr = int(lijstnummer) if str(lijstnummer or "").strip().isdigit() else None
    mime, w = "", []
    if logo:
        if len(logo) > A.LOGO_MAX_BYTES:
            raise DeelnameFout("Het logobestand is groter dan 10 MB.")
        w, eig = A.controleer_logo(logo, A.logo_eisen(con, p["orgaan_id"]))
        mime = A.MIME.get(eig["formaat"].lower(), "application/octet-stream")
    with db.transactie(con):
        con.execute("INSERT INTO deelname (plan_id, aanduiding_id, naam, lijstnummer, logo, logo_naam, logo_mime) "
                    "VALUES (?,NULL,?,?,?,?,?)", (p["id"], naam, nr, logo or None, logo_naam if logo else "", mime))
        A.log(con, p["orgaan_id"], gebruiker_id, "lijst buiten het register toegevoegd aan aankomende verkiezing",
              details={"verkiezing": p["naam"], "aanduiding": naam, "logo": bool(logo)})
    return w


def _vergelijk(naam: str) -> str:
    """Aanduiding om te vergelijken: hoofdletters, spaties, aanhalingstekens en streepjes doen niet mee."""
    t = (naam or "").casefold()
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("`", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2013", "-"), ("\u2014", "-")):
        t = t.replace(a, b)
    return " ".join(t.split())


def uit_kandidatenlijsten(con, p, bestanden: list[tuple[str, bytes]], gebruiker_id) -> list[tuple[str, str]]:
    """Deelname en lijstnummers overnemen uit de kandidatenlijsten (EML 230b of 230c), na de nummering.
    Een aanduiding die in het register staat, wordt aangevinkt met het lijstnummer uit het bestand. Een lijst die er
    niet in staat (of zonder aanduiding) komt erbij als lijst buiten het register. Niets wordt uitgevinkt: staat een
    aangevinkte partij niet in het bestand, dan volgt een melding. Geeft meldingen (soort, tekst)."""
    meldingen: list[tuple[str, str]] = []
    lijsten: dict[int, str] = {}
    gelezen = 0
    for naam, data in bestanden:
        try:
            k = eml.lees_230(data)
        except eml.EMLFout as e:
            meldingen.append(("let_op", f"{naam}: {e} Overgeslagen."))
            continue
        gelezen += 1
        if k.verkiezing.datum and k.verkiezing.datum != p["datum"]:
            meldingen.append(("let_op", f"{naam}: de dag van stemming in het bestand ({k.verkiezing.datum[8:10]}-"
                                        f"{k.verkiezing.datum[5:7]}-{k.verkiezing.datum[:4]}) is een andere dan bij deze verkiezing."))
        for lijst in k.lijsten:
            if not lijst.nr:
                continue
            if lijst.nr in lijsten and _vergelijk(lijsten[lijst.nr]) != _vergelijk(lijst.naam):
                meldingen.append(("let_op", f"Lijst {lijst.nr} heeft in de bestanden twee aanduidingen: "
                                            f"\u201c{lijsten[lijst.nr]}\u201d en \u201c{lijst.naam}\u201d. De eerste is gebruikt."))
                continue
            lijsten.setdefault(lijst.nr, lijst.naam)
    if not gelezen:
        raise DeelnameFout("Er staat geen kandidatenlijst (EML 230b of 230c) in de upload.")
    if not lijsten:
        raise DeelnameFout("In de kandidatenlijsten staan geen genummerde lijsten.")
    register_ = {_vergelijk(a["aanduiding"]): a for a in con.execute(
        "SELECT * FROM aanduiding WHERE orgaan_id=? AND status='geregistreerd'", (p["orgaan_id"],))}
    bestaand = {d["aanduiding_id"]: d for d in con.execute(
        "SELECT * FROM deelname WHERE plan_id=? AND aanduiding_id IS NOT NULL", (p["id"],))}
    extra_ = {_vergelijk(d["naam"]): d for d in con.execute(
        "SELECT * FROM deelname WHERE plan_id=? AND aanduiding_id IS NULL", (p["id"],))}
    gekoppeld, buiten, gewijzigd = 0, [], []
    with db.transactie(con):
        for nr, naam in sorted(lijsten.items()):
            a = register_.get(_vergelijk(naam)) if naam else None
            if a is not None:
                oud = bestaand.get(a["id"])
                if oud is not None and oud["lijstnummer"] and oud["lijstnummer"] != nr:
                    gewijzigd.append(f"{a['aanduiding']} ({oud['lijstnummer']} \u2192 {nr})")
                con.execute("INSERT INTO deelname (plan_id, aanduiding_id, lijstnummer) VALUES (?,?,?) "
                            "ON CONFLICT(plan_id, aanduiding_id) DO UPDATE SET lijstnummer=excluded.lijstnummer",
                            (p["id"], a["id"], nr))
                gekoppeld += 1
                continue
            weergave = naam or f"Lijst {nr} (zonder aanduiding)"
            d = extra_.get(_vergelijk(weergave))
            if d is not None:
                con.execute("UPDATE deelname SET lijstnummer=? WHERE id=?", (nr, d["id"]))
            else:
                con.execute("INSERT INTO deelname (plan_id, aanduiding_id, naam, lijstnummer) VALUES (?,NULL,?,?)",
                            (p["id"], weergave, nr))
            buiten.append(f"{nr}. {weergave}")
        in_bestand = {_vergelijk(n) for n in lijsten.values()}
        niet_in_bestand = [register_[n]["aanduiding"] for n in register_
                           if register_[n]["id"] in bestaand and n not in in_bestand]
        A.log(con, p["orgaan_id"], gebruiker_id, "deelname overgenomen uit kandidatenlijsten",
              details={"verkiezing": p["naam"], "lijsten": len(lijsten), "uit_register": gekoppeld, "buiten_register": len(buiten)})
    meldingen.insert(0, ("ok", f"{len(lijsten)} lijsten ingelezen: {gekoppeld} uit het register aangevinkt met lijstnummer"
                               + (f", {len(buiten)} toegevoegd als lijst buiten het register" if buiten else "") + "."))
    if buiten:
        meldingen.append(("let_op", "Niet in het register gevonden (toegevoegd als lijst buiten het register, zonder logo): "
                                    + "; ".join(buiten) + ". Staat de partij wel in het register onder een iets andere naam? "
                                    "Verwijder dan de losse lijst en vink de aanduiding aan."))
    if gewijzigd:
        meldingen.append(("let_op", "Lijstnummer aangepast: " + "; ".join(gewijzigd) + "."))
    if niet_in_bestand:
        meldingen.append(("let_op", "Aangevinkt, maar niet in de kandidatenlijsten: " + "; ".join(niet_in_bestand)
                                    + ". Controleer of deze partij meedoet en vink haar zo nodig uit."))
    return meldingen


def verwijder_extra(con, p, deelname_id: int, gebruiker_id):
    with db.transactie(con):
        con.execute("DELETE FROM deelname WHERE id=? AND plan_id=? AND aanduiding_id IS NULL", (deelname_id, p["id"]))
        A.log(con, p["orgaan_id"], gebruiker_id, "lijst verwijderd uit aankomende verkiezing", details={"verkiezing": p["naam"]})


def verwijder_plan(con, p, gebruiker_id):
    with db.transactie(con):
        con.execute("DELETE FROM deelname WHERE plan_id=?", (p["id"],))
        con.execute("DELETE FROM verkiezing_plan WHERE id=?", (p["id"],))
        A.log(con, p["orgaan_id"], gebruiker_id, "aankomende verkiezing verwijderd", details={"naam": p["naam"]})


# ------------------------------------------------------------------ voor de drukker

def _bestandsnaam(r) -> str:
    rij = {"aanduiding": r["naam"], "logo_mime": r["logo_mime"], "logo_naam": r["logo_naam"] or "logo.bin"}
    nummer = f"lijst_{r['lijstnummer']:02d}" if r["lijstnummer"] else "lijst_zonder_nummer"
    return A.bestandsnaam_logo(rij, nummer)


def overzicht_docx(con, p, gegevens: dict | None = None) -> bytes:
    from docx import Document
    from docx.shared import Cm, Pt, RGBColor

    g = gegevens or regels(con, p)
    o = con.execute("SELECT * FROM orgaan WHERE id=?", (p["orgaan_id"],)).fetchone()
    c = con.execute("SELECT * FROM csb WHERE id=?", (o["csb_id"],)).fetchone()
    d = Document()
    s = d.sections[0]
    s.page_height, s.page_width = Cm(29.7), Cm(21.0)
    s.left_margin = s.right_margin = Cm(1.8)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Arial", Pt(9.5)
    kop = d.add_paragraph().add_run(f"Logo's voor het stembiljet – {p['naam']}")
    kop.bold, kop.font.size, kop.font.color.rgb = True, Pt(15), RGBColor(0, 0, 0)
    d.add_paragraph(f"{c['naam']}. Verkiezing van de leden van {o['naam']} op "
                    f"{documenten.lange_datum(p['datum'])}. Stand op {documenten.lange_datum(date.today().isoformat())}.")
    e = g["eisen"]
    d.add_paragraph("Ingestelde eisen aan het logo: " + ", ".join(x for x in [
        (e["formaten"] or "").upper(), f"{e['dpi']} dpi" if e["dpi"] else "",
        f"{e['min_breedte']}–{e['max_breedte']} pixels breed" if e["max_breedte"] else "",
        f"hoogstens {e['max_hoogte']} pixels hoog" if e["max_hoogte"] else ""] if x) + ". "
        "De bestanden in de map logos zijn de geregistreerde originelen, niet bewerkt.")
    t = d.add_table(rows=1, cols=5)
    t.style = "Table Grid"
    t.autofit = False
    breedtes = [1.3, 4.5, 4.2, 3.5, 3.9]
    for i, k in enumerate(["Lijst", "Aanduiding", "Logo", "Bestand", "Controle"]):
        t.rows[0].cells[i].text = k
        t.rows[0].cells[i].paragraphs[0].runs[0].bold = True
    for r in g["mee"]:
        cel = t.add_row().cells
        cel[0].text = str(r["lijstnummer"] or "–")
        cel[1].text = r["naam"] + (" (niet in het register)" if r["soort"] == "extra" else "")
        if r["logo"] is not None:
            A._plaats_logo(cel[2].paragraphs[0], r["logo"], Cm(3.6))
            eig = r.get("eigenschappen") or {}
            cel[3].text = _bestandsnaam(r) + (f"\n{eig.get('formaat', '')} {eig.get('breedte', '')}×{eig.get('hoogte', '')} px, "
                                               f"{eig.get('dpi') or '?'} dpi" if eig else "")
        else:
            cel[2].text = "geen logo"
            cel[3].text = ""
        cel[4].text = "\n".join("• " + x.removeprefix("logo: ").rstrip(".") for x in r["waarschuwingen"]) or "in orde"
    for kol, b in zip(t.columns, breedtes):
        kol.width = Cm(b)
        for c_ in kol.cells:
            c_.width = Cm(b)
    if not g["mee"]:
        d.add_paragraph("Er zijn nog geen deelnemende partijen vastgelegd.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def drukker_zip(con, p, gebruiker_id=None) -> bytes:
    g = regels(con, p)
    if not g["mee"]:
        raise DeelnameFout("Leg eerst vast welke partijen meedoen.")
    buf = io.BytesIO()
    regels_csv = [["lijstnummer", "aanduiding", "in register", "bestand", "formaat", "breedte_px", "hoogte_px", "dpi", "sha256",
                   "controle"]]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for r in g["mee"]:
            naam, eig = "", r.get("eigenschappen") or {}
            if r["logo"] is not None:
                naam = _bestandsnaam(r)
                z.writestr(f"logos/{naam}", r["logo"])
            regels_csv.append([r["lijstnummer"] or "", r["naam"], "ja" if r["soort"] == "register" else "nee", naam,
                               eig.get("formaat", ""), eig.get("breedte", ""), eig.get("hoogte", ""), eig.get("dpi") or "",
                               hashlib.sha256(r["logo"]).hexdigest() if r["logo"] is not None else "",
                               "; ".join(r["waarschuwingen"]) or "in orde"])
        tekst = io.StringIO()
        csv.writer(tekst, delimiter=";").writerows(regels_csv)
        z.writestr("overzicht.csv", "﻿" + tekst.getvalue())
        docx = overzicht_docx(con, p, g)
        z.writestr("overzicht.docx", docx)
        pdf = documenten.naar_pdf(docx)
        if pdf:
            z.writestr("overzicht.pdf", pdf)
        z.writestr("LEESMIJ.txt", (
            f"Logo's voor het stembiljet: {p['naam']} (dag van stemming {p['datum']}).\n\n"
            "logos/       de geregistreerde logobestanden, ongewijzigd, genoemd naar lijstnummer\n"
            "overzicht.*  lijstnummer, aanduiding, bestand, afmetingen, controlesom (SHA-256) en controle op de eisen\n\n"
            "Lijsten zonder logo staan in het overzicht met 'geen logo'. Een logo wordt alleen op het stembiljet geplaatst\n"
            "als het is geregistreerd en de aanduiding van de partij boven de lijst staat (artikel M 6a van de Kieswet).\n"
            "Controleer het overzicht voordat de drukproef wordt goedgekeurd.\n"))
    A.log(con, p["orgaan_id"], gebruiker_id, "logopakket voor de drukker gemaakt",
          details={"verkiezing": p["naam"], "lijsten": len(g["mee"]), "logos": len(g["mee"]) - len(g["zonder_logo"])})
    return buf.getvalue()
