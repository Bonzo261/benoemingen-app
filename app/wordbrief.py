"""Bestaande brieven (Word, ook .doc, .odt, .rtf) inlezen en geschikt maken als sjabloon.

- omzetten naar .docx (LibreOffice) als het geen .docx is;
- een voorbeeld als HTML, met de velden gemarkeerd;
- tekst in de brief vervangen door een veld, met behoud van de opmaak;
- voorstellen voor vervangingen: invulplekken zoals <naam> of [datum] (zoals in de modellen van de Kiesraad) en datums;
- omzetten naar de eenvoudige opmaak van de editor (de Word-opmaak gaat dan verloren).
"""
from __future__ import annotations

import html
import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile

from docx import Document
from docx.oxml.ns import qn

from . import documenten, opmaak

MAX = 10 * 1024 * 1024
OMZETBAAR = (".doc", ".docx", ".docm", ".dot", ".dotx", ".odt", ".ott", ".rtf")


class BriefFout(ValueError):
    pass


# ------------------------------------------------------------------ inlezen

def _soffice_naar_docx(data: bytes, ext: str, timeout: int = 90) -> bytes | None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        bron = os.path.join(tmp, "brief" + ext)
        with open(bron, "wb") as f:
            f.write(data)
        uitmap = os.path.join(tmp, "uit")
        os.mkdir(uitmap)
        try:
            subprocess.run([soffice, "--headless", "--norestore", f"-env:UserInstallation=file://{tmp}/lo",
                            "--convert-to", "docx:MS Word 2007 XML", "--outdir", uitmap, bron],
                           check=True, timeout=timeout, capture_output=True)
        except (subprocess.SubprocessError, OSError):
            return None
        uit = os.path.join(uitmap, "brief.docx")
        if not os.path.exists(uit):
            return None
        with open(uit, "rb") as f:
            return f.read()


def _leesbaar(data: bytes) -> bool:
    try:
        Document(io.BytesIO(data))
        return True
    except Exception:
        return False


def inlezen(data: bytes, bestandsnaam: str) -> tuple[bytes, str]:
    """Geeft (docx-bytes, melding). Zet .doc, .odt, .rtf en .dotx om met LibreOffice."""
    if not data:
        raise BriefFout("Kies een bestand.")
    if len(data) > MAX:
        raise BriefFout("Het bestand is groter dan 10 MB.")
    ext = os.path.splitext(bestandsnaam or "")[1].lower()
    if ext and ext not in OMZETBAAR:
        raise BriefFout("Dit bestandstype kan niet. Gebruik Word (.docx of .doc), OpenDocument (.odt) of RTF (.rtf).")
    if zipfile.is_zipfile(io.BytesIO(data)) and ext in ("", ".docx") and _leesbaar(data):
        return data, ""
    docx = _soffice_naar_docx(data, ext or ".doc")
    if docx is None or not _leesbaar(docx):
        raise BriefFout("Het bestand kon niet worden omgezet naar Word (.docx). Open het in Word of LibreOffice en sla het "
                        "op als .docx.")
    return docx, f"Het bestand ({ext or 'onbekend type'}) is omgezet naar .docx. Controleer de opmaak in het voorbeeld."


# ------------------------------------------------------------------ vervangen met behoud van opmaak

def _alle_alineas(doc):
    """Alle alinea's, ook in (geneste) tabellen, kop- en voetteksten."""
    def uit_tabellen(tabellen):
        for t in tabellen:
            for rij in t.rows:
                for cel in rij.cells:
                    yield from cel.paragraphs
                    yield from uit_tabellen(cel.tables)

    yield from doc.paragraphs
    yield from uit_tabellen(doc.tables)
    gezien = set()
    for s in doc.sections:
        for deel in (s.header, s.footer, s.first_page_header, s.first_page_footer, s.even_page_header, s.even_page_footer):
            if deel is None or deel.is_linked_to_previous or id(deel._element) in gezien:
                continue
            gezien.add(id(deel._element))
            yield from deel.paragraphs
            yield from uit_tabellen(deel.tables)


def _vind(tekst: str, zoek: str, vanaf: int = 0) -> int:
    """Zoekt `zoek` als los stuk: '3 april' wordt niet gevonden in '13 april', 'Jan' niet in 'Jansen'."""
    while True:
        i = tekst.find(zoek, vanaf)
        if i < 0:
            return -1
        voor = tekst[i - 1] if i > 0 else ""
        na = tekst[i + len(zoek)] if i + len(zoek) < len(tekst) else ""
        if not ((zoek[0].isalnum() and voor.isalnum()) or (zoek[-1].isalnum() and na.isalnum())):
            return i
        vanaf = i + 1


def _vervang_in_alinea(p, zoek: str, door: str, max_aantal: int | None) -> int:
    """Vervangt `zoek` door `door` in één alinea. De vervanging krijgt de opmaak van de run waar de gevonden
    tekst begint; de opmaak van de rest van de alinea blijft staan."""
    aantal = 0
    while max_aantal is None or aantal < max_aantal:
        runs = p.runs
        tekst = "".join(r.text for r in runs)
        start = _vind(tekst, zoek)
        if start < 0 or not zoek:
            break
        eind = start + len(zoek)
        pos = 0
        eerste = True
        for r in runs:
            rs, re_ = pos, pos + len(r.text)
            pos = re_
            if re_ <= start or rs >= eind:
                continue
            a, b = max(start, rs) - rs, min(eind, re_) - rs
            if eerste:
                r.text = r.text[:a] + door + r.text[b:]
                eerste = False
            else:
                r.text = r.text[:a] + r.text[b:]
        aantal += 1
    return aantal


def vervang(docx: bytes, zoek: str, veld: str, alle: bool = True) -> tuple[bytes, int]:
    """Vervangt tekst in de brief door {{veld}}. Geeft (docx, aantal vervangingen)."""
    zoek = zoek or ""
    if not zoek.strip():
        raise BriefFout("Vul de tekst in die u wilt vervangen.")
    if veld not in documenten.veldenlijst():
        raise BriefFout("Kies een veld uit de lijst.")
    doc = Document(io.BytesIO(docx))
    totaal = 0
    for p in _alle_alineas(doc):
        n = _vervang_in_alinea(p, zoek, "{{%s}}" % veld, None if alle else 1 - totaal)
        totaal += n
        if not alle and totaal:
            break
    if not totaal:
        raise BriefFout(f"De tekst '{zoek}' staat niet in de brief. Let op hoofdletters, spaties en leestekens.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), totaal


# ------------------------------------------------------------------ voorstellen

_MAANDEN = "januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|december"
INVULPLEK = re.compile(r"<[^<>\n]{2,60}>|\[[^\[\]\n]{2,60}\]|«[^«»\n]{2,60}»|\.{5,}|_{5,}")
_INVULPLEK_HTML = re.compile(r"&lt;[^&<>\n]{2,60}?&gt;|\[[^\[\]\n]{2,60}\]|«[^«»\n]{2,60}»|\.{5,}|_{5,}")
DATUM = re.compile(r"\b\d{1,2} (?:%s) \d{4}\b|\b\d{1,2}-\d{1,2}-\d{4}\b" % _MAANDEN, re.IGNORECASE)

# Volgorde telt: het eerste trefwoord dat voorkomt, bepaalt het veld.
GOK = [
    (r"voormalig|vertrokken|opengevallen", "vertrokken_naam"),
    (r"voorletter", "kandidaat_voorletters"),
    (r"achternaam", "kandidaat_achternaam"),
    (r"woonplaats", "kandidaat_woonplaats"),
    (r"kenmerk", "kenmerk"),
    (r"onderwerp", "onderwerp"),
    (r"uiterste|uiterlijk", "uiterste_datum"),
    (r"datum", "datum"),
    (r"voorzitter", "voorzitter"),
    (r"lijstnummer|nummer( van de)? lijst|lijst ?nr|^lijst$|nummer", "lijst_nr"),
    (r"aanduiding|partij|groepering|lijstnaam", "lijst_naam"),
    (r"orgaan|gemeenteraad|raad|staten|algemeen bestuur", "orgaan_naam"),
    (r"centraal stembureau|stembureau", "csb_naam"),
    (r"gemeente|plaats", "csb_plaats"),
    (r"naam", "kandidaat_naam"),
    (r"adres", "adresblok"),
    (r"aanhef", "aanhef"),
]


def gok_veld(tekst: str) -> str:
    t = tekst.strip("<>[]«»").lower()
    bekend = documenten.veldenlijst()
    for patroon, veld in GOK:
        if re.search(patroon, t) and veld in bekend:
            return veld
    return ""


def tekst_van(docx: bytes) -> list[str]:
    return ["".join(r.text for r in p.runs) for p in _alle_alineas(Document(io.BytesIO(docx)))]


def suggesties(docx: bytes, max_aantal: int = 40) -> list[dict]:
    """Invulplekken en datums die waarschijnlijk een veld moeten worden."""
    gezien, uit = set(), []
    for regel in tekst_van(docx):
        stuk = opmaak.VELD.sub("", regel)
        for m in INVULPLEK.finditer(stuk):
            t = m.group(0)
            if t in gezien or t in ("[briefhoofd]", "[ondertekening]", "[ondertekening_tabel]"):
                continue
            gezien.add(t)
            uit.append({"tekst": t, "veld": gok_veld(t) if t[0] in "<[«" else "", "soort": "invulplek"})
        for m in DATUM.finditer(stuk):
            t = m.group(0)
            if t not in gezien:
                gezien.add(t)
                ervoor = stuk[max(0, m.start() - 30):m.start()].lower()
                veld = "uiterste_datum" if re.search(r"uiterlijk|vóór|voor|uiterste", ervoor) else "datum"
                uit.append({"tekst": t, "veld": veld, "soort": "datum"})
        if re.match(r"\s*(Geachte|Beste)\b", stuk) and stuk.strip() not in gezien and len(stuk) < 80:
            gezien.add(stuk.strip())
            uit.append({"tekst": stuk.strip().rstrip(","), "veld": "aanhef", "soort": "aanhef"})
        if len(uit) >= max_aantal:
            break
    return uit[:max_aantal]


# ------------------------------------------------------------------ voorbeeld

def _run_html(r, bekend):
    t = html.escape(r.text)

    def veld(m):
        k = m.group(1)
        if k in bekend:
            return '<mark title="veld">{{%s}}</mark>' % k
        return '<span class="onbekend-veld" title="Onbekend veld">{{%s}}</span>' % html.escape(k)
    t = opmaak.VELD.sub(veld, t)
    t = _INVULPLEK_HTML.sub(lambda m: '<span class="invulplek" title="Invulplek: vervang door een veld">%s</span>' % m.group(0), t)
    if r.bold:
        t = f"<strong>{t}</strong>"
    if r.italic:
        t = f"<em>{t}</em>"
    if r.underline:
        t = f"<u>{t}</u>"
    return t


def _alinea_html(p, bekend):
    stijl = (p.style.name if p.style is not None else "") or ""
    binnen = "".join(_run_html(r, bekend) for r in p.runs) or "&nbsp;"
    if stijl.startswith("Heading 1") or stijl == "Title":
        return f"<h3>{binnen}</h3>"
    if stijl.startswith("Heading"):
        return f"<h4>{binnen}</h4>"
    if "List" in stijl:
        return f"<p>• {binnen}</p>"
    return f"<p>{binnen}</p>"


def _blok_html(element, doc, bekend):
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    delen = []
    for kind in element.iterchildren():
        if kind.tag == qn("w:p"):
            delen.append(_alinea_html(Paragraph(kind, doc), bekend))
        elif kind.tag == qn("w:tbl"):
            t = Table(kind, doc)
            rijen = []
            for rij in t.rows:
                cellen = "".join("<td>%s</td>" % "".join(_blok_html(c._tc, c, bekend)) for c in rij.cells)
                rijen.append(f"<tr>{cellen}</tr>")
            delen.append('<table class="vb-tabel">%s</table>' % "".join(rijen))
    return delen


def naar_html(docx: bytes) -> str:
    doc = Document(io.BytesIO(docx))
    bekend = documenten.veldenlijst()
    delen = []
    kop = [p for s in doc.sections for p in s.header.paragraphs if not s.header.is_linked_to_previous and p.text.strip()]
    if kop:
        delen.append('<div class="vb-kopvoet">Koptekst: %s</div>' % " · ".join(
            "".join(_run_html(r, bekend) for r in p.runs) for p in kop))
    delen += _blok_html(doc.element.body, doc, bekend)
    voet = [p for s in doc.sections for p in s.footer.paragraphs if not s.footer.is_linked_to_previous and p.text.strip()]
    if voet:
        delen.append('<div class="vb-kopvoet">Voettekst: %s</div>' % " · ".join(
            "".join(_run_html(r, bekend) for r in p.runs) for p in voet))
    if any(doc.inline_shapes):
        delen.insert(0, '<p class="hint">De brief bevat afbeeldingen (bijvoorbeeld een logo); die staan niet in dit voorbeeld '
                        'maar blijven in het Word-bestand.</p>')
    return "\n".join(delen)


def velden(docx: bytes) -> tuple[list[str], list[str]]:
    """(bekende velden, onbekende velden) in de brief."""
    bekend = documenten.veldenlijst()
    alle = sorted({v for regel in tekst_van(docx) for v in opmaak.VELD.findall(regel)})
    return [v for v in alle if v in bekend], [v for v in alle if v not in bekend]


# ------------------------------------------------------------------ naar de editor

def _inline_opmaak(p) -> str:
    uit = []
    for r in p.runs:
        t = r.text.replace("*", "")
        if not t:
            continue
        kern = t.strip()
        if kern and (r.bold or r.italic):
            voor, na = t[:len(t) - len(t.lstrip())], t[len(t.rstrip()):]
            teken = "**" if r.bold else "*"
            t = f"{voor}{teken}{kern}{teken}{na}"
        uit.append(t)
    tekst = "".join(uit)
    return re.sub(r"\*\*\s*\*\*", "", tekst)


def naar_opmaak(docx: bytes) -> str:
    """Zet de brief om naar de eenvoudige opmaak van de editor. Tabellen worden regels; afbeeldingen,
    lettertypen, kop- en voetteksten vallen weg."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    doc = Document(io.BytesIO(docx))
    regels: list[str] = []

    def alinea(p):
        stijl = (p.style.name if p.style is not None else "") or ""
        if p.paragraph_format.page_break_before or p._p.xpath('.//w:br[@w:type="page"]'):
            regels.append("---")
        tekst = _inline_opmaak(p).replace("\n", " ").rstrip()
        if tekst.startswith(("☐", "□")):
            regels.append("[ ] " + tekst[1:].strip())
        elif stijl.startswith("Heading 1") or stijl == "Title":
            regels.append("# " + tekst.replace("**", ""))
        elif stijl.startswith("Heading"):
            regels.append("## " + tekst.replace("**", ""))
        elif "List" in stijl and tekst:
            regels.append("- " + tekst)
        else:
            regels.append(tekst)

    def blok(element, ouder):
        for kind in element.iterchildren():
            if kind.tag == qn("w:p"):
                alinea(Paragraph(kind, ouder))
            elif kind.tag == qn("w:tbl"):
                for rij in Table(kind, ouder).rows:
                    cellen = []
                    for c in rij.cells:
                        t = " ".join(_inline_opmaak(p) for p in c.paragraphs if p.text.strip())
                        if t and t not in cellen:
                            cellen.append(t)
                    if cellen:
                        regels.append(": ".join(cellen))

    blok(doc.element.body, doc)
    # hoogstens één lege regel achter elkaar, geen lege regels aan begin en eind
    uit: list[str] = []
    for r in regels:
        if not r.strip() and (not uit or not uit[-1].strip()):
            continue
        uit.append(r)
    while uit and not uit[-1].strip():
        uit.pop()
    return "\n".join(uit)
