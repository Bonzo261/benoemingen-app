"""Handtekening van de voorzitter: verwerken, opslaan en in documenten."""
import io
import os
import sys

import pytest
from docx import Document
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import db, documenten, handtekening, opmaak  # noqa: E402


def _scan(breedte=900, hoogte=400, achtergrond=(250, 250, 248), formaat="PNG") -> bytes:
    """Een 'gescande' handtekening: blauwe lijnen op bijna wit papier, met veel witte rand."""
    img = Image.new("RGB", (breedte, hoogte), achtergrond)
    d = ImageDraw.Draw(img)
    d.line([(300, 250), (360, 150), (420, 240), (480, 160), (560, 230)], fill=(20, 40, 140), width=6)
    uit = io.BytesIO()
    img.save(uit, formaat)
    return uit.getvalue()


@pytest.fixture
def con(tmp_path):
    c = db.connect(str(tmp_path / "t.sqlite"))
    db.init(c)
    c.execute("INSERT INTO csb (naam, korte_naam, voorzitter, adres, plaats, aangemaakt) VALUES ('CSB','CSB','J. Voorzitter','','Juinen','')")
    return c


def test_verwerken_maakt_wit_doorzichtig_en_snijdt_bij():
    png = handtekening.verwerk(_scan())
    img = Image.open(io.BytesIO(png))
    assert img.format == "PNG" and img.mode == "RGBA"
    assert img.width < 300 and img.height < 130  # de witte rand is eraf
    assert img.getpixel((0, 0))[3] == 0  # hoek doorzichtig
    assert not img.info.get("exif")


def test_jpg_mag_en_wordt_png():
    assert Image.open(io.BytesIO(handtekening.verwerk(_scan(formaat="JPEG")))).format == "PNG"


@pytest.mark.parametrize("data, tekst", [
    (b"", "Kies een afbeelding"),
    (b"geen afbeelding", "geen leesbare afbeelding"),
    (b"x" * (handtekening.MAX_UPLOAD + 1), "groter dan 2 MB"),
])
def test_foute_uploads(data, tekst):
    with pytest.raises(handtekening.HandtekeningFout, match=tekst):
        handtekening.verwerk(data)


def test_alleen_wit_wordt_geweigerd():
    leeg = io.BytesIO()
    Image.new("RGB", (200, 100), (255, 255, 255)).save(leeg, "PNG")
    with pytest.raises(handtekening.HandtekeningFout, match="geen handtekening"):
        handtekening.verwerk(leeg.getvalue())


def test_gif_wordt_geweigerd():
    gif = io.BytesIO()
    Image.new("RGB", (20, 20), (0, 0, 0)).save(gif, "GIF")
    with pytest.raises(handtekening.HandtekeningFout, match="PNG- of JPG"):
        handtekening.verwerk(gif.getvalue())


def test_grote_afbeelding_wordt_kleiner():
    png = handtekening.verwerk(_scan(breedte=6000, hoogte=1500))
    assert Image.open(io.BytesIO(png)).width <= handtekening.MAX_BREEDTE


def test_opslaan_aan_uit_verwijderen(con):
    assert handtekening.png(con, 1) is None and handtekening.voor_document(con, 1) is None
    handtekening.opslaan(con, 1, _scan())
    assert handtekening.is_aan(con, 1) and handtekening.voor_document(con, 1)
    handtekening.zet_aan(con, 1, False)
    assert handtekening.png(con, 1) and handtekening.voor_document(con, 1) is None
    handtekening.verwijderen(con, 1)
    assert handtekening.png(con, 1) is None and not handtekening.is_aan(con, 1)


def _vul(tekst, velden):
    data, onbekend = documenten.vul(opmaak.naar_docx(tekst), {"csb_naam": "CSB", "kenmerk": "K", **velden})
    assert not onbekend
    return Document(io.BytesIO(data))


def _plaatjes(d):
    return len(d.inline_shapes)


def test_ondertekening_tabel_zonder_handtekening_heeft_stippellijn():
    d = _vul("Tekst\n[ondertekening_tabel]", {"csb_plaats": "Juinen", "datum": "3 juni 2026", "voorzitter": "J. Voorzitter"})
    t = d.tables[-1]
    assert [r.cells[0].text for r in t.rows] == ["Plaats:", "Datum:", "Naam voorzitter:", "Handtekening:"]
    assert [r.cells[1].text for r in t.rows][:3] == ["Juinen", "3 juni 2026", "J. Voorzitter"]
    assert t.rows[3].cells[1].text.startswith("....") and _plaatjes(d) == 0


def test_ondertekening_tabel_met_handtekening(con):
    handtekening.opslaan(con, 1, _scan())
    d = _vul("[ondertekening_tabel]", {"csb_plaats": "Juinen", "datum": "3 juni 2026", "voorzitter": "J. Voorzitter",
                                       "handtekening": handtekening.afbeelding(con, 1)})
    assert _plaatjes(d) == 1 and d.tables[-1].rows[3].cells[1].text == ""


def test_gewone_ondertekening_houdt_lege_regel_zonder_handtekening(con):
    d = _vul("Met vriendelijke groet,\n[ondertekening]", {"voorzitter": "J. Voorzitter"})
    tekst = [p.text for p in d.paragraphs]
    i = tekst.index("De voorzitter van het centraal stembureau,")
    assert tekst[i + 1] == "" and tekst[i + 2] == "J. Voorzitter" and _plaatjes(d) == 0
    handtekening.opslaan(con, 1, _scan())
    d = _vul("[ondertekening]", {"voorzitter": "J. Voorzitter", "handtekening": handtekening.afbeelding(con, 1)})
    assert _plaatjes(d) == 1


def test_handtekening_uit_geeft_geen_afbeelding(con):
    handtekening.opslaan(con, 1, _scan())
    handtekening.zet_aan(con, 1, False)
    d = _vul("[ondertekening]", {"voorzitter": "J. Voorzitter", "handtekening": handtekening.afbeelding(con, 1)})
    assert _plaatjes(d) == 0


def test_einddatum_alleen_bij_tijdelijke_vervanging():
    tekst = opmaak.STANDAARD["besluit_w1-3"]["tekst"]
    assert "{{benoeming_geldt_zin}}" in tekst and "tot en met" not in tekst  # de zin komt alleen uit het veld
    d = _vul(tekst, {**{k: "x" for k in opmaak.VELD.findall(tekst) + ["csb_plaats", "datum", "voorzitter"]},
                     "benoeming_geldt_zin": "", "tijdelijk_zin_besluit": "",
                     "tabel_uitgesloten": opmaak.Tabel(["a"]), "handtekening": opmaak.Afbeelding(None)})
    assert "tot en met" not in "\n".join(p.text for p in d.paragraphs)


def test_besluiten_w1_hebben_ondertekening_als_tabel():
    for code in ("besluit_w1-1", "besluit_w1-2", "besluit_w1-3", "besluit_x12"):
        tekst = opmaak.STANDAARD[code]["tekst"]
        assert "[ondertekening_tabel]" in tekst and "{{tabel_uitgesloten}}" in tekst, code


def test_voorbeeld_html_toont_tabellen():
    h = opmaak.naar_html(opmaak.STANDAARD["besluit_w1-3"]["tekst"])
    assert 'class="vb-tabel"' in h and "B. de Groot" in h and 'class="vb-ondertekening"' in h and "Naam voorzitter:" in h
