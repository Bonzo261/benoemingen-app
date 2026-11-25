"""Sjablonen: opmaak, opslag per niveau, versies, uploaden en eigen sjablonen."""
import io
import os
import sys

import pytest
from docx import Document

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, documenten, opmaak, register, sjablonen  # noqa: E402
from tests.test_kern import con, importeer  # noqa: E402,F401


def tekst_van(data: bytes) -> str:
    d = Document(io.BytesIO(data))
    delen = [p.text for p in d.paragraphs]
    for t in d.tables:
        for r in t.rows:
            delen += [c.text for c in r.cells]
    return "\n".join(delen)


def test_opmaak_naar_docx_en_html():
    t = "# Kop\n## Tussen\nGewoon **vet** en *schuin* {{kandidaat_naam}}\n- punt\n[ ] vak\n---\nNa de pagina"
    d = Document(io.BytesIO(opmaak.naar_docx(t)))
    teksten = [p.text for p in d.paragraphs]
    assert "Kop" in teksten and "Gewoon vet en schuin {{kandidaat_naam}}" in teksten
    p = next(p for p in d.paragraphs if p.text.startswith("Gewoon"))
    assert any(r.bold and r.text == "vet" for r in p.runs) and any(r.italic and r.text == "schuin" for r in p.runs)
    assert any(p.paragraph_format.page_break_before for p in d.paragraphs if p.text == "Na de pagina")
    h = opmaak.naar_html(t + "\n{{bestaat_niet}}")
    assert "<strong>vet</strong>" in h and "<mark" in h and "onbekend-veld" in h and 'class="pagina"' in h


def test_vullen_houdt_opmaak():
    data = opmaak.naar_docx("Beste **{{kandidaat_naam}}**, tot *{{uiterste_datum}}*.")
    uit, onbekend = documenten.vul(data, {"kandidaat_naam": "A. de Vries", "uiterste_datum": "1 april", "csb_naam": "CSB", "kenmerk": "1"})
    p = next(p for p in Document(io.BytesIO(uit)).paragraphs if p.text.startswith("Beste"))
    assert p.text == "Beste A. de Vries, tot 1 april." and onbekend == []
    assert any(r.bold and r.text == "A. de Vries" for r in p.runs)


def test_standaardsjablonen_kennen_alle_velden():
    bekend = set(documenten.veldenlijst())
    for code, st in opmaak.STANDAARD.items():
        assert set(opmaak.VELD.findall(st["tekst"])) <= bekend, code
        assert code in documenten.SJABLONEN


def test_volgorde_orgaan_csb_installatie(con):  # noqa: F811
    code = "kennisgeving_benoemde"
    assert sjablonen.effectief(con, code, 1, 1)["niveau"] == "standaard"
    sjablonen.opslaan(con, code, "installatie", None, None, titel="x", ontvanger="benoemde", bron="editor",
                      tekst="INSTALLATIE {{kandidaat_naam}}", gebruiker_id=1)
    assert sjablonen.effectief(con, code, 1, 1)["niveau"] == "installatie"
    sjablonen.opslaan(con, code, "csb", 1, None, titel="x", ontvanger="benoemde", bron="editor", tekst="CSB", gebruiker_id=1)
    assert sjablonen.effectief(con, code, 1, 1)["tekst"] == "CSB"
    sjablonen.opslaan(con, code, "orgaan", 1, 1, titel="x", ontvanger="benoemde", bron="editor", tekst="ORGAAN v1", gebruiker_id=1)
    sjablonen.opslaan(con, code, "orgaan", 1, 1, titel="x", ontvanger="benoemde", bron="editor", tekst="ORGAAN v2", gebruiker_id=1)
    e = sjablonen.effectief(con, code, 1, 1)
    assert (e["niveau"], e["versie"], e["tekst"]) == ("orgaan", 2, "ORGAAN v2")
    # een ander orgaan van hetzelfde CSB krijgt het CSB-sjabloon
    assert sjablonen.effectief(con, code, 1, 99)["tekst"] == "CSB"
    # versie 1 terugzetten
    v1 = [v for v in sjablonen.versies(con, code, "orgaan", 1, 1) if v["versie"] == 1][0]
    sjablonen.activeer(con, v1["id"], 1)
    assert sjablonen.effectief(con, code, 1, 1)["tekst"] == "ORGAAN v1"
    # uitzetten: CSB geldt weer
    sjablonen.uitzetten(con, code, "orgaan", 1, 1, 1)
    assert sjablonen.effectief(con, code, 1, 1)["tekst"] == "CSB"


def test_upload_controle(con):  # noqa: F811
    with pytest.raises(sjablonen.SjabloonFout):
        sjablonen.controleer_docx(b"geen word")
    data = opmaak.naar_docx("Hallo {{kandidaat_naam}} en {{verzonnen_veld}}")
    assert sjablonen.controleer_docx(data) == ["verzonnen_veld"]
    sjablonen.opslaan(con, "kennisgeving_orgaan", "csb", 1, None, titel="Geloofsbrief", ontvanger="orgaan", bron="upload",
                      docx=data, gebruiker_id=1)
    e = sjablonen.effectief(con, "kennisgeving_orgaan", 1, 1)
    assert e["bron"] == "upload" and e["tekst"] is None and e["docx"] == data


def test_eigen_sjabloon_maakt_document(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    code = sjablonen.nieuwe_code("Uitnodiging beëdiging")
    assert code.startswith("eigen_")
    sjablonen.opslaan(con, code, "orgaan", 1, 1, titel="Uitnodiging beëdiging", ontvanger="benoemde", bron="editor",
                      tekst="[briefhoofd]\n{{aanhef}},\nU bent welkom bij de beëdiging.\n[ondertekening]", gebruiker_id=1)
    assert code in sjablonen.eigen_sjablonen(con, 1, 1)
    assert code not in sjablonen.eigen_sjablonen(con, 1, 99)
    bid = con.execute("SELECT id FROM benoeming ORDER BY id LIMIT 1").fetchone()[0]
    did = brieven.maak(con, bid, code, 1, pdf=False)
    doc = con.execute("SELECT * FROM document WHERE id=?", (did,)).fetchone()
    t = tekst_van(doc["docx"])
    assert "U bent welkom bij de beëdiging." in t and "Uitnodiging beëdiging" in t and "{{" not in t
    # bulk kent het eigen sjabloon ook
    gemaakt, _ = brieven.maak_bulk(con, [bid], code, 1, pdf=False)[:2]
    assert gemaakt


def test_eigen_sjabloon_aan_orgaan_zonder_adres(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    con.execute("UPDATE orgaan SET adres='' WHERE id=1")
    sjablonen.opslaan(con, "eigen_griffie", "orgaan", 1, 1, titel="Aan de griffie", ontvanger="orgaan", bron="editor",
                      tekst="[briefhoofd]\nTekst", gebruiker_id=1)
    bid = con.execute("SELECT id FROM benoeming ORDER BY id LIMIT 1").fetchone()[0]
    with pytest.raises(Exception):
        brieven.maak(con, bid, "eigen_griffie", 1, pdf=False)
