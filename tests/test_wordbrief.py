"""Bestaande brieven inlezen en klaarmaken als sjabloon."""
import io
import os
import shutil
import sys

import pytest
from docx import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import documenten, opmaak, wordbrief  # noqa: E402


def brief() -> bytes:
    d = Document()
    d.sections[0].header.paragraphs[0].text = "Gemeente Juinen – centraal stembureau"
    d.add_heading("Kennisgeving van benoeming", level=1)
    p = d.add_paragraph("Geachte heer De Vries,")
    p = d.add_paragraph()
    p.add_run("Bij besluit van ")
    p.add_run("12 maart").bold = True       # datum verdeeld over runs
    p.add_run(" 2026 bent u, J. de ")
    p.add_run("Vries").italic = True
    p.add_run(", benoemd tot lid van <naam orgaan>. U stond op lijst [lijstnummer].")
    d.add_paragraph("J. de Vries wordt verzocht te antwoorden.", style="List Bullet")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Kenmerk"
    t.cell(0, 1).text = "<kenmerk>"
    d.add_paragraph("Handtekening: ..........")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_inlezen_docx_en_fouten():
    data = brief()
    docx, melding = wordbrief.inlezen(data, "oude brief.docx")
    assert docx == data and melding == ""
    with pytest.raises(wordbrief.BriefFout):
        wordbrief.inlezen(b"", "x.docx")
    with pytest.raises(wordbrief.BriefFout):
        wordbrief.inlezen(b"abc", "foto.jpg")


def test_vervangen_over_runs_heen_met_behoud_van_opmaak():
    docx, n = wordbrief.vervang(brief(), "J. de Vries", "kandidaat_naam")
    assert n == 2  # in de lopende tekst (over twee runs) en in de opsomming
    doc = Document(io.BytesIO(docx))
    alinea = doc.paragraphs[2]
    assert "{{kandidaat_naam}}" in alinea.text
    assert any(r.bold and r.text == "12 maart" for r in alinea.runs)  # opmaak van de rest blijft
    assert doc.paragraphs[3].style.name == "List Bullet"
    docx, n = wordbrief.vervang(docx, "12 maart 2026", "datum", alle=False)
    assert n == 1 and "{{datum}}" in Document(io.BytesIO(docx)).paragraphs[2].text
    with pytest.raises(wordbrief.BriefFout):
        wordbrief.vervang(docx, "staat er niet", "datum")
    d = Document()
    d.add_paragraph("Op 13 april 2022 en 3 april 2022; Jansen en Jan.")
    buf = io.BytesIO()
    d.save(buf)
    uit, n = wordbrief.vervang(buf.getvalue(), "3 april 2022", "datum")
    assert n == 1 and "13 april 2022 en {{datum}}" in wordbrief.tekst_van(uit)[0]
    uit, n = wordbrief.vervang(uit, "Jan", "kandidaat_naam")
    assert n == 1 and "Jansen en {{kandidaat_naam}}." in wordbrief.tekst_van(uit)[0]
    with pytest.raises(wordbrief.BriefFout):
        wordbrief.vervang(docx, "Kenmerk", "bestaat_niet")


def test_voorstellen_herkennen_invulplekken_datums_en_aanhef():
    v = {x["tekst"]: x for x in wordbrief.suggesties(brief())}
    assert v["<naam orgaan>"]["veld"] == "orgaan_naam"
    assert v["[lijstnummer]"]["veld"] == "lijst_nr"
    assert v["<kenmerk>"]["veld"] == "kenmerk"
    assert v["12 maart 2026"]["veld"] == "datum"
    assert v["Geachte heer De Vries"]["veld"] == "aanhef"
    assert ".........." in v and v[".........."]["veld"] == ""
    docx = brief()
    for x in v.values():
        if x["veld"]:
            docx, _ = wordbrief.vervang(docx, x["tekst"], x["veld"])
    bekend, onbekend = wordbrief.velden(docx)
    assert {"orgaan_naam", "lijst_nr", "kenmerk", "datum", "aanhef"} <= set(bekend) and not onbekend
    gevuld, onb = documenten.vul(docx, opmaak.VOORBEELDWAARDEN)
    assert not onb and "{{" not in "\n".join(wordbrief.tekst_van(gevuld))


def test_voorbeeld_en_omzetten_naar_editor():
    docx, _ = wordbrief.vervang(brief(), "J. de Vries", "kandidaat_naam")
    h = wordbrief.naar_html(docx)
    assert "<mark" in h and "invulplek" in h and "Koptekst" in h and "vb-tabel" in h
    tekst = wordbrief.naar_opmaak(docx)
    assert tekst.startswith("# Kennisgeving van benoeming")
    assert "**12 maart**" in tekst and "- {{kandidaat_naam}} wordt verzocht" in tekst and "Kenmerk: <kenmerk>" in tekst
    opmaak.naar_docx(tekst)  # moet een geldig document opleveren


@pytest.mark.skipif(not (shutil.which("soffice") or shutil.which("libreoffice")), reason="LibreOffice ontbreekt")
def test_rtf_wordt_omgezet():
    rtf = rb"{\rtf1\ansi Geachte heer Jansen,\par U bent benoemd op <datum>.\par}"
    docx, melding = wordbrief.inlezen(rtf, "brief.rtf")
    assert "omgezet" in melding and "<datum>" in "\n".join(wordbrief.tekst_van(docx))
