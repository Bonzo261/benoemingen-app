"""Brieven en besluiten: Word-sjablonen met velden {{veld}}, gevuld door de app.

Een sjabloon is een gewoon .docx-bestand. Velden staan tussen dubbele accolades,
bijvoorbeeld {{kandidaat_naam}}. Regels:
- zet een veld in één opmaak (niet half vet), anders gaat de opmaak binnen die alinea verloren;
- een alinea die alleen uit een veld bestaat en leeg blijft, wordt weggelaten
  (zo verdwijnt bijvoorbeeld het tekstblok met uitgesloten kandidaten als er geen zijn);
- een veld met meerdere regels (zoals het adresblok) krijgt regeleinden;
- een tabelveld (zoals {{tabel_uitgesloten}}) dat als enige in een alinea staat, wordt een Word-tabel;
  midden in een zin wordt het een opsomming in tekst.

Welk sjabloon geldt (installatie, CSB, orgaan of standaard) regelt sjablonen.py.
De standaardsjablonen staan als tekst in opmaak.py.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from .opmaak import Afbeelding, Tabel

STIPPEL_HANDTEKENING = ".........................................."


def _standaardtitels():
    from .opmaak import STANDAARD
    return {code: v["titel"] for code, v in STANDAARD.items()}


SJABLONEN = _standaardtitels()

VELD = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")
MAANDEN = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober",
           "november", "december"]


def lange_datum(iso: str) -> str:
    if not iso:
        return ""
    j, m, d = iso[:10].split("-")
    return f"{int(d)} {MAANDEN[int(m) - 1]} {j}"


def _rand(el, naam, kleur="A6A6A6", dikte=4):
    b = OxmlElement(f"w:{naam}")
    b.set(qn("w:val"), "single")
    b.set(qn("w:sz"), str(dikte))
    b.set(qn("w:space"), "0")
    b.set(qn("w:color"), kleur)
    el.append(b)


def _maak_tabel(doc, alinea, t: Tabel):
    """Zet de tabel op de plaats van de alinea (die daarna wordt verwijderd)."""
    tabel = doc.add_table(rows=1 + len(t.rijen), cols=len(t.kop))
    tabel.autofit = False
    tblpr = tabel._tbl.tblPr
    randen = OxmlElement("w:tblBorders")
    for naam in ("top", "left", "bottom", "right", "insideH", "insideV"):
        _rand(randen, naam)
    tblpr.append(randen)
    marge = OxmlElement("w:tblCellMar")
    for naam, w in (("left", 80), ("right", 80), ("top", 30), ("bottom", 30)):
        m = OxmlElement(f"w:{naam}")
        m.set(qn("w:w"), str(w))
        m.set(qn("w:type"), "dxa")
        marge.append(m)
    tblpr.append(marge)
    sec = doc.sections[-1]
    beschikbaar = (sec.page_width - sec.left_margin - sec.right_margin) if sec.page_width else Cm(16)
    vast = sum(Cm(b) for b in t.breedtes if b)
    rest = [b for b in (t.breedtes or [None] * len(t.kop))]
    rest += [None] * (len(t.kop) - len(rest))
    vrij = max(int((beschikbaar - vast) / max(1, rest.count(None))), Cm(2))
    breedtes = [Cm(b) if b else vrij for b in rest]
    for i, kol in enumerate(tabel.columns):  # het raster (gridCol) bepaalt de breedte in LibreOffice
        kol.width = breedtes[i]
    indeling = OxmlElement("w:tblLayout")
    indeling.set(qn("w:type"), "fixed")
    tblpr.append(indeling)
    for r, waarden in enumerate([t.kop] + t.rijen):
        rij = tabel.rows[r]
        if r == 0:  # kopregel herhalen op een volgende pagina
            trpr = rij._tr.get_or_add_trPr()
            h = OxmlElement("w:tblHeader")
            h.set(qn("w:val"), "true")
            trpr.append(h)
        for c, waarde in enumerate(waarden):
            cel = rij.cells[c]
            cel.width = breedtes[c]
            if r == 0:
                arc = OxmlElement("w:shd")
                arc.set(qn("w:val"), "clear")
                arc.set(qn("w:color"), "auto")
                arc.set(qn("w:fill"), "EDEDED")
                cel._tc.get_or_add_tcPr().append(arc)
            par = cel.paragraphs[0]
            par.paragraph_format.space_before = Pt(0)
            par.paragraph_format.space_after = Pt(0)
            run = par.add_run(str(waarde))
            run.font.size = Pt(9.5)
            run.bold = r == 0
    alinea._p.addnext(tabel._tbl)
    # een lege alinea na de tabel, zodat de volgende kop niet tegen de tabel aan staat
    leeg = OxmlElement("w:p")
    tabel._tbl.addnext(leeg)


def _alineas(doc):
    for p in doc.paragraphs:
        yield p
    for t in doc.tables:
        for rij in t.rows:
            for cel in rij.cells:
                yield from cel.paragraphs
    for s in doc.sections:
        for deel in (s.header, s.footer, s.first_page_header, s.first_page_footer):
            if deel is not None:
                yield from deel.paragraphs


def vul(sjabloon, velden: dict) -> tuple[bytes, list[str]]:
    """Vult het sjabloon (pad of bytes). Geeft (docx-bytes, onbekende velden).

    Een veld dat helemaal binnen één stuk tekst (run) staat, wordt daar vervangen; zo blijft vet en cursief
    binnen een alinea behouden. Is een veld door Word over meerdere runs verdeeld, dan wordt de alinea
    samengevoegd in de opmaak van het eerste stuk.
    """
    doc = Document(io.BytesIO(sjabloon) if isinstance(sjabloon, (bytes, bytearray)) else sjabloon)
    onbekend = set()
    weg = []
    velden = dict(velden)
    # zonder handtekening: een lege regel in de brief, een stippellijn in de ondertekening als tabel
    if not isinstance(velden.get("handtekening"), Afbeelding):
        velden["handtekening"] = Afbeelding(None)
    if not isinstance(velden.get("handtekening_lijn"), Afbeelding):
        velden["handtekening_lijn"] = Afbeelding(velden["handtekening"].data, velden["handtekening"].breedte_cm,
                                                 STIPPEL_HANDTEKENING)
    for p in list(_alineas(doc)):
        m = VELD.fullmatch("".join(r.text for r in p.runs).strip())
        if m and isinstance(velden.get(m.group(1)), Afbeelding):
            a = velden[m.group(1)]
            for r in p.runs[1:]:
                r._element.getparent().remove(r._element)
            run = p.runs[0]
            run.text = "" if a.data else a.leeg
            if a.data:
                run.add_picture(io.BytesIO(a.data), width=Cm(a.breedte_cm))
    # tabelvelden die als enige in een alinea van de hoofdtekst staan, worden een Word-tabel
    for p in list(doc.paragraphs):
        m = VELD.fullmatch("".join(r.text for r in p.runs).strip())
        if m and isinstance(velden.get(m.group(1)), Tabel):
            if velden[m.group(1)]:
                _maak_tabel(doc, p, velden[m.group(1)])
            p._element.getparent().remove(p._element)

    def sub(m):
        k = m.group(1)
        if k not in velden:
            onbekend.add(k)
            return m.group(0)
        v = velden[k]
        return "" if v is None else str(v)

    def zet(run, tekst):
        regels = tekst.split("\n")
        run.text = regels[0]
        for regel in regels[1:]:
            run.add_break()
            run.add_text(regel)

    for p in list(_alineas(doc)):
        tekst = "".join(r.text for r in p.runs)
        if "{{" not in tekst:
            continue
        if VELD.fullmatch(tekst.strip()) and not VELD.sub(sub, tekst).strip():
            weg.append(p)
            continue
        if all("{{" not in VELD.sub("", r.text) for r in p.runs):
            # elk veld staat binnen één run: per run vervangen
            for r in p.runs:
                if "{{" in r.text:
                    zet(r, VELD.sub(sub, r.text))
            continue
        eerste = p.runs[0]
        for r in p.runs[1:]:
            r._element.getparent().remove(r._element)
        zet(eerste, VELD.sub(sub, tekst))
    for p in weg:
        p._element.getparent().remove(p._element)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), sorted(onbekend)


def velden_in_docx(data: bytes) -> list[str]:
    doc = Document(io.BytesIO(data))
    return sorted({v for p in _alineas(doc) for v in VELD.findall("".join(r.text for r in p.runs))})


def naar_pdf(docx: bytes, timeout: int = 90) -> bytes | None:
    """Zet om naar PDF met LibreOffice, als dat er is. Anders None."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        bron = os.path.join(tmp, "document.docx")
        with open(bron, "wb") as f:
            f.write(docx)
        try:
            subprocess.run([soffice, "--headless", "--norestore", f"-env:UserInstallation=file://{tmp}/lo",
                            "--convert-to", "pdf", "--outdir", tmp, bron],
                           check=True, timeout=timeout, capture_output=True)
        except (subprocess.SubprocessError, OSError):
            return None
        uit = os.path.join(tmp, "document.pdf")
        if not os.path.exists(uit):
            return None
        with open(uit, "rb") as f:
            return f.read()


def naar_pdf_veel(docxs: list[bytes], timeout: int = 600) -> list[bytes | None]:
    """Zet meerdere documenten in één keer om naar PDF (één LibreOffice-start). Zonder LibreOffice: None per document."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice or not docxs:
        return [None] * len(docxs)
    with tempfile.TemporaryDirectory() as tmp:
        namen = []
        for i, data in enumerate(docxs):
            pad = os.path.join(tmp, f"d{i:04d}.docx")
            with open(pad, "wb") as f:
                f.write(data)
            namen.append(pad)
        try:
            subprocess.run([soffice, "--headless", "--norestore", f"-env:UserInstallation=file://{tmp}/lo",
                            "--convert-to", "pdf", "--outdir", tmp, *namen], check=True, timeout=timeout, capture_output=True)
        except (subprocess.SubprocessError, OSError):
            return [None] * len(docxs)
        uit = []
        for pad in namen:
            pdf = pad[:-5] + ".pdf"
            uit.append(open(pdf, "rb").read() if os.path.exists(pdf) else None)
        return uit


def voeg_pdfs_samen(pdfs: list[bytes]) -> bytes:
    """Eén PDF om af te drukken. Elk document begint op een nieuwe pagina."""
    from pypdf import PdfWriter
    w = PdfWriter()
    for data in pdfs:
        w.append(io.BytesIO(data))
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


VELDGROEPEN = [
    ("Centraal stembureau", ["csb_naam", "csb_adres", "csb_adres_regel", "csb_plaats", "voorzitter", "handtekening",
                             "handtekening_lijn", "kenmerk", "datum"]),
    ("Orgaan en verkiezing", ["orgaan_naam", "orgaan_voorzitter", "orgaan_adres", "verkiezing_naam", "verkiezingsdatum"]),
    ("Brief", ["adresblok", "aanhef", "onderwerp", "gemachtigde_zin"]),
    ("Benoemde", ["kandidaat_naam", "kandidaat_voorletters", "kandidaat_achternaam", "kandidaat_woonplaats", "lijst_nr", "lijst_naam", "benoeming_datum",
                  "uiterste_datum", "termijn_dagen", "reden_benoeming", "aanleiding"]),
    ("Opengevallen plaats", ["vertrokken_naam", "voormalig_lid", "vertrokken_woonplaats", "vacature_reden", "vacature_datum",
                             "kop_uitgesloten", "inleiding_uitgesloten", "tabel_uitgesloten", "tekstblok_uitgesloten",
                             "bekendmaking"]),
    ("Lijstuitputting en loting", ["vertrokken_lijst_nr", "vertrokken_lijst_naam", "naar_lijst_nr", "naar_lijst_naam",
                                   "lijstuitputting_zin", "artikel_opvolging", "w4_overweging", "loting_datum", "loting_tijd",
                                   "loting_lijsten", "loting_maatstaf", "loting_toelichting", "loting_aanwezig"]),
    ("Register van aanduidingen", ["aanduiding", "aanduiding_nr", "groepering", "statutaire_naam", "vestigingsplaats", "gemachtigde",
                                   "pv_gemachtigde_zin", "verzoek_datum", "besluit_datum", "artikel_register", "publicatieblad",
                                   "logo_zin", "geschrapt_op", "schrap_letter", "schrap_grond", "laatste_verkiezing"]),
    ("Tijdelijke vervanging", ["vervangen_naam", "vervangen_woonplaats", "tijdelijk_reden", "tijdelijk_ingang",
                               "vervanging_einde", "tijdelijk_tot_en_met", "benoeming_geldt_zin", "tijdelijk_zin_besluit",
                               "tijdelijk_zin_orgaan"]),
    ("Mededeling (W 7)", ["besluit_datum", "tijdelijk_zin_mededeling"]),
    ("Onverenigbare functie", ["onverenigbare_functie", "onverenigbaar_zin", "onverenigbaar_zin_orgaan"]),
]


def veldenlijst() -> dict:
    """Uitleg van de velden, voor wie een eigen sjabloon maakt."""
    return {
        "csb_naam": "Volledige naam van het centraal stembureau",
        "csb_adres": "Adres van het CSB (meerdere regels)",
        "csb_adres_regel": "Adres van het CSB op één regel",
        "csb_plaats": "Plaats voor de datering",
        "voorzitter": "Naam van de voorzitter van het CSB",
        "handtekening": "Handtekening van de voorzitter als afbeelding (als die aan staat in de instellingen van het CSB); "
                        "zet het veld op een eigen regel. Zonder handtekening blijft de regel leeg",
        "handtekening_lijn": "Als handtekening, maar zonder handtekening een stippellijn (voor een ondertekening om met de "
                             "hand te tekenen)",
        "orgaan_naam": "Naam van het orgaan, bijv. de gemeenteraad van Juinen",
        "orgaan_voorzitter": "Aanhef voor de voorzitter van het orgaan",
        "orgaan_adres": "Postadres van het orgaan (griffie)",
        "verkiezing_naam": "Naam van de verkiezing",
        "verkiezingsdatum": "Dag van stemming, voluit",
        "datum": "Dagtekening van het document, voluit",
        "uiterste_datum": "Laatste dag om de benoeming aan te nemen, voluit",
        "termijn_dagen": "Aantal dagen om de benoeming aan te nemen (10 of 28)",
        "kenmerk": "Kenmerk van het document",
        "onderwerp": "Onderwerp van de brief",
        "adresblok": "Ontvanger en correspondentieadres (of gemachtigde), meerdere regels",
        "aanhef": "Aanhef van de brief, bijv. Geachte mevrouw Brinkhorst",
        "gemachtigde_zin": "Zin voor een brief aan een gemachtigde (leeg als er geen gemachtigde is)",
        "kandidaat_naam": "Voorletters, tussenvoegsel en achternaam van de benoemde",
        "kandidaat_voorletters": "Voorletters van de kandidaat",
        "kandidaat_achternaam": "Tussenvoegsel en achternaam van de kandidaat",
        "kandidaat_woonplaats": "Woonplaats zoals vermeld op de kandidatenlijst",
        "lijst_nr": "Lijstnummer",
        "lijst_naam": "Aanduiding van de lijst (of: blanco)",
        "reden_benoeming": "Zin over de aanleiding van de benoeming",
        "vertrokken_naam": "Naam van wie de plaats openliet (bij een besluit)",
        "voormalig_lid": "Naam van wie de plaats openliet; leeg is een stippellijn om in te vullen (verklaring W 2)",
        "vertrokken_woonplaats": "Woonplaats van die persoon volgens de kandidatenlijst",
        "vacature_reden": "Bijv. heeft ontslag genomen",
        "vacature_datum": "Datum waarop de plaats openviel, voluit",
        "kop_uitgesloten": "Kop boven het tekstblok uitgesloten kandidaten (leeg als er geen zijn)",
        "inleiding_uitgesloten": "Zin uit model W 1-3 boven de tabel met uitgesloten kandidaten (leeg als er geen zijn)",
        "tabel_uitgesloten": "Tabel met de kandidaten die volgens W 2 buiten beschouwing blijven: nr., naam, woonplaats en reden. "
                             "Zet het veld op een eigen regel; leeg = regel vervalt",
        "tekstblok_uitgesloten": "Dezelfde kandidaten als tekst, één per regel (oude vorm; leeg = alinea vervalt)",
        "bekendmaking": "Zin over de mededeling in het blad en het afschrift aan het orgaan (W 7)",
        "aanleiding": "Aanleiding van de benoeming, in de derde persoon (voor de geloofsbrief)",
        "vervangen_naam": "Bij tijdelijke vervanging: het lid met tijdelijk ontslag",
        "vervangen_woonplaats": "Woonplaats van dat lid volgens de kandidatenlijst",
        "tijdelijk_reden": "Reden van het tijdelijk ontslag, bijv. zwangerschap en bevalling",
        "tijdelijk_ingang": "Ingangsdatum van het tijdelijk ontslag, voluit",
        "vervanging_einde": "Dag waarop de vervanging van rechtswege eindigt, voluit",
        "tijdelijk_tot_en_met": "Laatste dag van de tijdelijke vervanging (de dag vóór het einde), voluit",
        "benoeming_geldt_zin": "Alleen bij tijdelijke vervanging: \"De benoeming geldt tot en met …\" (model W 1-3, tekstblok 5); "
                               "anders leeg (regel vervalt)",
        "tijdelijk_zin_besluit": "Alleen bij tijdelijke vervanging: wie er wordt vervangen (artikel X 12); anders leeg",
        "tijdelijk_zin_orgaan": "Zin voor de geloofsbrief bij een tijdelijke vervanging (leeg = alinea vervalt)",
        "besluit_datum": "Datum van het besluit (benoeming, of registratie van een aanduiding), voluit",
        "tijdelijk_zin_mededeling": "Bij een tijdelijke vervanging: ' ter tijdelijke vervanging van … tot en met …' (anders leeg)",
        "onverenigbare_functie": "Functie van de benoemde die onverenigbaar is met het lidmaatschap, bijv. wethouder (leeg = geen)",
        "onverenigbaar_zin": "Alinea voor de benoemde over de onverenigbare functie (leeg = alinea vervalt)",
        "onverenigbaar_zin_orgaan": "Alinea voor het orgaan (geloofsbrief) over de onverenigbare functie (leeg = alinea vervalt)",
        "benoeming_datum": "Datum van het benoemingsbesluit (in de brief over het einde van de vervanging)",
        "vertrokken_lijst_nr": "Nummer van de lijst waarop de vertrokken persoon is gekozen",
        "vertrokken_lijst_naam": "Aanduiding van die lijst",
        "naar_lijst_nr": "Lijst waaraan de plaats bij lijstuitputting is toegekend",
        "naar_lijst_naam": "Aanduiding van die lijst",
        "lijstuitputting_zin": "Uitleg bij lijstuitputting (leeg als de opvolger van dezelfde lijst komt)",
        "artikel_opvolging": "artikel W 1, of de artikelen W 1 en W 4 bij lijstuitputting",
        "w4_overweging": "Waarom de plaats niet naar een andere lijst gaat (besluit W 4)",
        "loting_datum": "Datum van de zitting met de loting, voluit",
        "loting_tijd": "Tijdstip van de loting (bijv. ' om 10.00 uur')",
        "loting_lijsten": "De lijsten die gelijk stonden",
        "loting_maatstaf": "Waarin ze gelijk stonden (overschot of gemiddelde)",
        "loting_toelichting": "Toelichting bij de loting",
        "loting_aanwezig": "Aanwezige leden van het centraal stembureau",
        "aanduiding": "Geregistreerde aanduiding (partijnaam)",
        "aanduiding_nr": "Nummer in het register van aanduidingen",
        "groepering": "Statutaire naam en vestigingsplaats van de politieke groepering",
        "statutaire_naam": "Statutaire naam van de politieke groepering",
        "vestigingsplaats": "Statutaire vestigingsplaats van de politieke groepering",
        "gemachtigde": "Gemachtigde van de politieke groepering",
        "pv_gemachtigde_zin": "Zinsdeel over de plaatsvervangend gemachtigde (leeg als die er niet is)",
        "verzoek_datum": "Datum waarop het registratieverzoek is ontvangen, voluit",
        "artikel_register": "Artikel van de Kieswet over het register, bijv. artikel G 3",
        "publicatieblad": "Waar besluiten worden bekendgemaakt, bijv. het gemeenteblad",
        "logo_zin": "Zin over het geregistreerde logo (leeg = alinea vervalt)",
        "geschrapt_op": "Datum van schrapping, voluit",
        "schrap_letter": "Onderdeel van het zevende lid (a, b, c of d)",
        "schrap_grond": "Grond voor schrapping, als bijzin",
        "laatste_verkiezing": "De laatst gehouden verkiezing van dit orgaan",
    }
