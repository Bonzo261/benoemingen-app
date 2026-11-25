"""Meerdere benoemingen tegelijk: status wijzigen en documenten maken."""
import io
import os
import shutil
import sys
import zipfile  # noqa: F401

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import brieven, documenten, register  # noqa: E402
from tests.test_kern import con, importeer, k  # noqa: E402,F401


@pytest.fixture
def raad(con):  # noqa: F811
    pid, _ = importeer(con)
    register.benoem_na_uitslag(con, pid, "2026-03-23", 1)
    return con, pid


def ids(con):
    return [r[0] for r in con.execute("SELECT id FROM benoeming ORDER BY id")]


def test_status_in_bulk(raad):
    con, pid = raad
    alle = ids(con)
    # toelaten kan pas na aannemen: allemaal overgeslagen, met een reden per persoon
    gelukt, fouten = register.registreer_besluit_bulk(con, alle, "toegelaten", "2026-03-26", 1)
    assert gelukt == 0 and len(fouten) == 23 and "status 'open'" in fouten[0]
    gelukt, fouten = register.registreer_besluit_bulk(con, alle[:20], "aangenomen", "2026-03-25", 1)
    assert (gelukt, fouten) == (20, [])
    gelukt, fouten = register.registreer_besluit_bulk(con, alle, "toegelaten", "2026-03-26", 1)
    assert gelukt == 20 and len(fouten) == 3
    assert con.execute("SELECT COUNT(*) FROM kandidaat WHERE status='lid'").fetchone()[0] == 20
    # niet aangenomen in bulk maakt per persoon een vacature
    gelukt, _ = register.registreer_besluit_bulk(con, alle[20:], "niet_aangenomen", "2026-03-27", 1)
    assert gelukt == 3 and con.execute("SELECT COUNT(*) FROM vacature WHERE status='open'").fetchone()[0] == 3


def test_documenten_in_bulk(raad):
    con, pid = raad
    gemaakt, overgeslagen = brieven.maak_bulk(con, ids(con), "kennisgeving_benoemde", 1, pdf=False)
    assert len(gemaakt) == 22 and len(overgeslagen) == 1 and "Haverman" in overgeslagen[0]
    gemaakt, overgeslagen = brieven.maak_bulk(con, ids(con)[:2], "besluit", 1, pdf=False)
    assert gemaakt == [] and all("geen benoemingsbesluit" in x for x in overgeslagen)
    gemaakt, overgeslagen = brieven.maak_bulk(con, ids(con)[:2], "einde_vervanging", 1, pdf=False)
    assert gemaakt == [] and len(overgeslagen) == 2
    with pytest.raises(ValueError):
        brieven.maak_bulk(con, ids(con), "onbekend", 1)


@pytest.mark.skipif(not (shutil.which("soffice") or shutil.which("libreoffice")), reason="LibreOffice ontbreekt")
def test_pdf_in_een_keer_en_samenvoegen(raad):
    con, pid = raad
    gemaakt, _ = brieven.maak_bulk(con, ids(con)[:3], "kennisgeving_orgaan", 1, pdf=True)
    pdfs = [r[0] for r in con.execute(f"SELECT pdf FROM document WHERE id IN ({','.join('?' * len(gemaakt))})", gemaakt)]
    assert len(pdfs) == 3 and all(p and p[:4] == b"%PDF" for p in pdfs)
    from pypdf import PdfReader
    samen = documenten.voeg_pdfs_samen(pdfs)
    assert len(PdfReader(io.BytesIO(samen)).pages) == sum(len(PdfReader(io.BytesIO(p)).pages) for p in pdfs)
