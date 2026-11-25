"""Brieven en besluiten: Word-sjablonen met velden {{veld}}, gevuld door de app.

Een sjabloon is een gewoon .docx-bestand. Velden staan tussen dubbele accolades,
bijvoorbeeld {{kandidaat_naam}}. Regels:
- zet een veld in één opmaak (niet half vet), anders gaat de opmaak binnen die alinea verloren;
- een alinea die alleen uit een veld bestaat en leeg blijft, wordt weggelaten
  (zo verdwijnt bijvoorbeeld het tekstblok met uitgesloten kandidaten als er geen zijn);
- een veld met meerdere regels (zoals het adresblok) krijgt regeleinden.

Volgorde bij het zoeken naar een sjabloon (het meest specifieke wint):
  <datamap>/sjablonen/orgaan_<id>/<naam>.docx
  <datamap>/sjablonen/csb_<id>/<naam>.docx
  <datamap>/sjablonen/<naam>.docx
  app/sjablonen/<naam>.docx  (standaard van de app)
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile

from docx import Document

from . import db

HIER = os.path.dirname(__file__)
STANDAARD = os.path.join(HIER, "sjablonen")

SJABLONEN = {
    "kennisgeving_benoemde": "Kennisgeving van benoeming aan de benoemde (V 1)",
    "kennisgeving_orgaan": "Kennisgeving van benoeming aan het orgaan – geloofsbrief (V 1, derde lid)",
    "besluit_w1-1": "Benoemingsbesluit na niet aannemen benoeming (model W 1-1)",
    "besluit_w1-2": "Benoemingsbesluit na niet toelaten als lid (model W 1-2)",
    "besluit_w1-3": "Benoemingsbesluit na openvallen plaats (model W 1-3)",
    "besluit_x12": "Benoemingsbesluit tijdelijke vervanging (X 12)",
    "einde_vervanging": "Brief aan de vervanger over het einde van de tijdelijke vervanging (X 12, tweede lid)",
}

VELD = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")
MAANDEN = ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus", "september", "oktober",
           "november", "december"]


def lange_datum(iso: str) -> str:
    if not iso:
        return ""
    j, m, d = iso[:10].split("-")
    return f"{int(d)} {MAANDEN[int(m) - 1]} {j}"


def sjabloon_pad(naam: str, csb_id: int | None = None, orgaan_id: int | None = None) -> str:
    kandidaten = []
    if orgaan_id:
        kandidaten.append(os.path.join(db.DATA_DIR, "sjablonen", f"orgaan_{orgaan_id}", naam + ".docx"))
    if csb_id:
        kandidaten.append(os.path.join(db.DATA_DIR, "sjablonen", f"csb_{csb_id}", naam + ".docx"))
    kandidaten.append(os.path.join(db.DATA_DIR, "sjablonen", naam + ".docx"))
    kandidaten.append(os.path.join(STANDAARD, naam + ".docx"))
    for p in kandidaten:
        if os.path.exists(p):
            return p
    raise FileNotFoundError(f"Sjabloon {naam} niet gevonden.")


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


def vul(sjabloon: str, velden: dict) -> tuple[bytes, list[str]]:
    """Vult het sjabloon. Geeft (docx-bytes, onbekende velden)."""
    doc = Document(sjabloon)
    onbekend = set()
    weg = []
    for p in list(_alineas(doc)):
        tekst = "".join(r.text for r in p.runs)
        if "{{" not in tekst:
            continue
        alleen_veld = VELD.fullmatch(tekst.strip()) is not None

        def sub(m):
            k = m.group(1)
            if k not in velden:
                onbekend.add(k)
                return m.group(0)
            v = velden[k]
            return "" if v is None else str(v)

        nieuw = VELD.sub(sub, tekst)
        if alleen_veld and not nieuw.strip():
            weg.append(p)
            continue
        eerste = p.runs[0]
        for r in p.runs[1:]:
            r._element.getparent().remove(r._element)
        regels = nieuw.split("\n")
        eerste.text = regels[0]
        for regel in regels[1:]:
            eerste.add_break()
            eerste.add_text(regel)
    for p in weg:
        p._element.getparent().remove(p._element)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), sorted(onbekend)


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


def veldenlijst() -> dict:
    """Uitleg van de velden, voor wie een eigen sjabloon maakt."""
    return {
        "csb_naam": "Volledige naam van het centraal stembureau",
        "csb_adres": "Adres van het CSB (meerdere regels)",
        "csb_plaats": "Plaats voor de datering",
        "voorzitter": "Naam van de voorzitter van het CSB",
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
        "kandidaat_woonplaats": "Woonplaats zoals vermeld op de kandidatenlijst",
        "lijst_nr": "Lijstnummer",
        "lijst_naam": "Aanduiding van de lijst (of: blanco)",
        "reden_benoeming": "Zin over de aanleiding van de benoeming",
        "vertrokken_naam": "Naam van wie de plaats openliet (bij een besluit)",
        "vertrokken_woonplaats": "Woonplaats van die persoon volgens de kandidatenlijst",
        "vacature_reden": "Bijv. heeft ontslag genomen",
        "vacature_datum": "Datum waarop de plaats openviel, voluit",
        "kop_uitgesloten": "Kop boven het tekstblok uitgesloten kandidaten (leeg als er geen zijn)",
        "tekstblok_uitgesloten": "Kandidaten die volgens W 2 buiten beschouwing blijven (leeg = alinea vervalt)",
        "bekendmaking": "Zin over de bekendmaking (W 7)",
        "aanleiding": "Aanleiding van de benoeming, in de derde persoon (voor de geloofsbrief)",
        "vervangen_naam": "Bij tijdelijke vervanging: het lid met tijdelijk ontslag",
        "vervangen_woonplaats": "Woonplaats van dat lid volgens de kandidatenlijst",
        "tijdelijk_reden": "Reden van het tijdelijk ontslag, bijv. zwangerschap en bevalling",
        "tijdelijk_ingang": "Ingangsdatum van het tijdelijk ontslag, voluit",
        "vervanging_einde": "Dag waarop de vervanging van rechtswege eindigt, voluit",
        "tijdelijk_zin_orgaan": "Zin voor de geloofsbrief bij een tijdelijke vervanging (leeg = alinea vervalt)",
        "benoeming_datum": "Datum van het benoemingsbesluit (in de brief over het einde van de vervanging)",
    }


# ------------------------------------------------------------------ standaardsjablonen maken

def maak_standaardsjablonen(map_: str = STANDAARD):
    from docx.shared import Cm, Pt

    os.makedirs(map_, exist_ok=True)

    def nieuw():
        d = Document()
        s = d.sections[0]
        s.page_height, s.page_width = Cm(29.7), Cm(21.0)
        s.left_margin = s.right_margin = Cm(2.5)
        s.top_margin, s.bottom_margin = Cm(2.0), Cm(2.0)
        st = d.styles["Normal"]
        st.font.name = "Arial"
        st.font.size = Pt(11)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.line_spacing = 1.15
        from docx.oxml.ns import qn
        for kop in ("Heading 1", "Heading 2"):
            h = d.styles[kop]
            h.font.name = "Arial"
            h.font.color.rgb = None
            rf = h.element.rPr.rFonts
            for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
                rf.attrib.pop(qn(attr), None)
            h.paragraph_format.space_before = Pt(10)
            h.paragraph_format.space_after = Pt(2)
        d.styles["Heading 1"].font.size = Pt(14)
        d.styles["Heading 2"].font.size = Pt(11.5)
        voet = s.footer.paragraphs[0]
        voet.text = "{{csb_naam}} · kenmerk {{kenmerk}}"
        voet.runs[0].font.size = Pt(8)
        return d

    def briefhoofd(d):
        p = d.add_paragraph()
        r = p.add_run("{{csb_naam}}")
        r.bold = True
        d.add_paragraph("{{csb_adres}}").runs[0].font.size = Pt(9)
        d.add_paragraph()
        d.add_paragraph("{{adresblok}}")
        d.add_paragraph()
        t = d.add_table(rows=3, cols=2)
        for i, (a, b) in enumerate([("Datum", "{{datum}}"), ("Kenmerk", "{{kenmerk}}"), ("Onderwerp", "{{onderwerp}}")]):
            t.cell(i, 0).text = a
            t.cell(i, 1).text = b
            t.cell(i, 0).width = Cm(3)
            t.cell(i, 0).paragraphs[0].runs[0].font.size = Pt(9)
        d.add_paragraph()

    def ondertekening(d, wie="De voorzitter van het centraal stembureau,"):
        d.add_paragraph(wie)
        d.add_paragraph()
        d.add_paragraph("{{voorzitter}}")

    # 1. Kennisgeving aan de benoemde
    d = nieuw()
    briefhoofd(d)
    d.add_paragraph("{{aanhef}},")
    d.add_paragraph("{{gemachtigde_zin}}")
    d.add_paragraph("{{reden_benoeming}} Ik geef u hierbij kennis van uw benoeming tot lid van {{orgaan_naam}}. "
                    "U was kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}).")
    d.add_heading("Neemt u de benoeming aan?", level=2)
    d.add_paragraph("Laat dan uiterlijk op {{uiterste_datum}} schriftelijk weten dat u de benoeming aanneemt. "
                    "Stuur uw bericht aan {{orgaan_voorzitter}}. U hebt hiervoor {{termijn_dagen}} dagen "
                    "(artikel V 2 van de Kieswet).")
    d.add_paragraph("Stuur bij uw bericht mee:")
    d.add_paragraph("een ondertekende verklaring met alle openbare betrekkingen die u bekleedt;", style="List Bullet")
    d.add_paragraph("een gewaarmerkt uittreksel uit de basisregistratie personen met uw woonplaats, geboortedatum en "
                    "geboorteplaats, als u niet al lid bent van dit orgaan (artikel V 3 van de Kieswet).", style="List Bullet")
    d.add_heading("Neemt u de benoeming niet aan?", level=2)
    d.add_paragraph("Laat dit dan binnen dezelfde termijn schriftelijk weten aan de voorzitter van het centraal stembureau.")
    d.add_paragraph("Hebt u op {{uiterste_datum}} niets laten weten, dan geldt de benoeming als niet aangenomen "
                    "(artikel V 2, tweede lid, van de Kieswet).")
    d.add_paragraph("Met vriendelijke groet,")
    ondertekening(d)
    d.add_heading("Antwoordformulier benoeming", level=1).paragraph_format.page_break_before = True
    d.add_paragraph("Naam: {{kandidaat_naam}}, te {{kandidaat_woonplaats}}")
    d.add_paragraph("Benoemd tot lid van {{orgaan_naam}} (lijst {{lijst_nr}}, {{lijst_naam}}). Kenmerk {{kenmerk}}.")
    d.add_paragraph("☐  Ik neem de benoeming aan. Ik stuur dit formulier met de stukken aan {{orgaan_voorzitter}}.")
    d.add_paragraph("☐  Ik neem de benoeming niet aan. Ik stuur dit formulier aan de voorzitter van het centraal stembureau.")
    d.add_paragraph()
    d.add_paragraph("Datum: ____________________      Handtekening: ______________________________")
    d.add_paragraph("Uiterlijk op {{uiterste_datum}} ontvangen.").runs[0].italic = True
    d.save(os.path.join(map_, "kennisgeving_benoemde.docx"))

    # 2. Kennisgeving aan het orgaan (geloofsbrief)
    d = nieuw()
    briefhoofd(d)
    d.add_paragraph("Geachte voorzitter,")
    d.add_paragraph("{{aanleiding}} Hierbij geef ik u kennis van de benoeming van {{kandidaat_naam}} te "
                    "{{kandidaat_woonplaats}} tot lid van {{orgaan_naam}}. De benoemde was kandidaat op lijst {{lijst_nr}} "
                    "({{lijst_naam}}).")
    d.add_paragraph("{{tijdelijk_zin_orgaan}}")
    d.add_paragraph("Deze kennisgeving geldt als geloofsbrief van de benoemde (artikel V 1, derde lid, van de Kieswet).")
    d.add_paragraph("De benoemde moet uiterlijk op {{uiterste_datum}} laten weten of hij of zij de benoeming aanneemt. "
                    "Wilt u mij laten weten of de benoeming is aangenomen en, na het onderzoek van de geloofsbrief, "
                    "of de benoemde als lid is toegelaten (artikel V 2, derde lid, van de Kieswet)?")
    d.add_paragraph("Met vriendelijke groet,")
    ondertekening(d)
    d.save(os.path.join(map_, "kennisgeving_orgaan.docx"))

    # 3. Besluiten W 1-1, W 1-2, W 1-3
    aanleiding = {
        "besluit_w1-1": ("Benoemingsbesluit in verband met het niet aannemen van een benoeming",
                         "{{vertrokken_naam}} te {{vertrokken_woonplaats}}, kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}), "
                         "heeft de benoeming tot lid van {{orgaan_naam}} niet aangenomen. Daardoor is een plaats open."),
        "besluit_w1-2": ("Benoemingsbesluit in verband met het niet toelaten van een benoemde als lid",
                         "{{vertrokken_naam}} te {{vertrokken_woonplaats}}, kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}), "
                         "is niet als lid van {{orgaan_naam}} toegelaten. Daardoor is een plaats open."),
        "besluit_w1-3": ("Benoemingsbesluit in verband met het openvallen van een plaats",
                         "In {{orgaan_naam}} is met ingang van {{vacature_datum}} een plaats opengevallen, omdat "
                         "{{vertrokken_naam}} te {{vertrokken_woonplaats}}, gekozen op lijst {{lijst_nr}} ({{lijst_naam}}), "
                         "{{vacature_reden}}."),
    }
    for naam, (titel, tekst) in aanleiding.items():
        d = nieuw()
        p = d.add_paragraph()
        p.add_run("{{csb_naam}}").bold = True
        d.add_heading(titel, level=1)
        d.add_paragraph("De voorzitter van het centraal stembureau voor de verkiezing van de leden van {{orgaan_naam}};")
        d.add_heading("Aanleiding", level=2)
        d.add_paragraph(tekst)
        d.add_heading("{{kop_uitgesloten}}", level=2)
        d.add_paragraph("{{tekstblok_uitgesloten}}")
        d.add_heading("Opvolger", level=2)
        d.add_paragraph("Volgens artikel W 1 van de Kieswet komt {{kandidaat_naam}} te {{kandidaat_woonplaats}} thans "
                        "in aanmerking voor benoeming.")
        d.add_heading("Besluit", level=2)
        p = d.add_paragraph()
        p.add_run("De voorzitter van het centraal stembureau verklaart {{kandidaat_naam}} te {{kandidaat_woonplaats}} "
                  "benoemd tot lid van {{orgaan_naam}}.").bold = True
        d.add_paragraph("{{bekendmaking}}")
        d.add_paragraph()
        d.add_paragraph("{{csb_plaats}}, {{datum}}")
        ondertekening(d)
        d.save(os.path.join(map_, naam + ".docx"))


    # 4. Besluit tijdelijke vervanging (X 12)
    d = nieuw()
    p = d.add_paragraph()
    p.add_run("{{csb_naam}}").bold = True
    d.add_heading("Benoemingsbesluit tijdelijke vervanging", level=1)
    d.add_paragraph("De voorzitter van het centraal stembureau voor de verkiezing van de leden van {{orgaan_naam}};")
    d.add_heading("Aanleiding", level=2)
    d.add_paragraph("{{aanleiding}}")
    d.add_heading("{{kop_uitgesloten}}", level=2)
    d.add_paragraph("{{tekstblok_uitgesloten}}")
    d.add_heading("Vervanger", level=2)
    d.add_paragraph("Volgens artikel X 12 in samenhang met artikel W 1 van de Kieswet komt {{kandidaat_naam}} te "
                    "{{kandidaat_woonplaats}}, kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}), thans in aanmerking voor "
                    "benoeming als vervanger.")
    d.add_heading("Besluit", level=2)
    p = d.add_paragraph()
    p.add_run("De voorzitter van het centraal stembureau verklaart {{kandidaat_naam}} te {{kandidaat_woonplaats}} benoemd "
              "tot lid van {{orgaan_naam}} ter vervanging van {{vervangen_naam}}.").bold = True
    d.add_paragraph("Het lidmaatschap van de vervanger eindigt van rechtswege met ingang van {{vervanging_einde}} "
                    "(artikel X 12, tweede lid, van de Kieswet). De benoemde moet binnen {{termijn_dagen}} dagen laten weten "
                    "of hij of zij de benoeming aanneemt (artikel X 12, eerste lid).")
    d.add_paragraph("{{bekendmaking}}")
    d.add_paragraph()
    d.add_paragraph("{{csb_plaats}}, {{datum}}")
    ondertekening(d)
    d.save(os.path.join(map_, "besluit_x12.docx"))

    # 5. Brief over het einde van de vervanging
    d = nieuw()
    briefhoofd(d)
    d.add_paragraph("{{aanhef}},")
    d.add_paragraph("{{gemachtigde_zin}}")
    d.add_paragraph("Op {{benoeming_datum}} bent u benoemd tot lid van {{orgaan_naam}} ter vervanging van {{vervangen_naam}}, "
                    "die tijdelijk ontslag had wegens {{tijdelijk_reden}}.")
    d.add_paragraph("Uw lidmaatschap eindigt van rechtswege met ingang van {{vervanging_einde}} (artikel X 12, tweede lid, van "
                    "de Kieswet). U hoeft daarvoor zelf geen ontslag te nemen. Op die dag herleeft het lidmaatschap van "
                    "{{vervangen_naam}} (artikel X 10 van de Kieswet).")
    d.add_paragraph("U blijft kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}). Valt later een plaats open, dan kunt u "
                    "opnieuw in aanmerking komen voor benoeming.")
    d.add_paragraph("Met vriendelijke groet,")
    ondertekening(d)
    d.save(os.path.join(map_, "einde_vervanging.docx"))


if __name__ == "__main__":
    maak_standaardsjablonen()
    print("Sjablonen gemaakt in", STANDAARD)
