"""Handtekening van de voorzitter van een CSB, als afbeelding in besluiten en brieven.

De afbeelding staat in de database (tabel instelling, base64), zodat ze met de back-up meegaat. Bij het opslaan zet de
app haar om naar PNG: metadata gaan eraf, een witte achtergrond wordt doorzichtig en de witte rand wordt bijgesneden.
De handtekening wordt alleen gebruikt als ze aan staat.
"""
from __future__ import annotations

import base64
import io

from PIL import Image, ImageChops, UnidentifiedImageError

from . import db
from .opmaak import Afbeelding

MAX_UPLOAD = 2 * 1024 * 1024
MAX_BREEDTE = 1200  # px; groter heeft in een document geen zin
BREEDTE_CM = 4.5    # breedte in het document


class HandtekeningFout(ValueError):
    pass


def _sleutel(cid: int) -> str:
    return f"handtekening_csb_{cid}"


def _aan_sleutel(cid: int) -> str:
    return f"handtekening_csb_{cid}_aan"


def verwerk(data: bytes) -> bytes:
    """Controleert de upload en geeft een schone PNG terug."""
    if not data:
        raise HandtekeningFout("Kies een afbeelding.")
    if len(data) > MAX_UPLOAD:
        raise HandtekeningFout("De afbeelding is groter dan 2 MB.")
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ("PNG", "JPEG"):
            raise HandtekeningFout("Gebruik een PNG- of JPG-bestand.")
        img.load()
    except (UnidentifiedImageError, OSError):
        raise HandtekeningFout("Dit bestand is geen leesbare afbeelding.")
    if img.width * img.height > 25_000_000:
        raise HandtekeningFout("De afbeelding is te groot (meer dan 25 miljoen pixels).")
    img = img.convert("RGBA")
    if img.width > 2 * MAX_BREEDTE:  # eerst kleiner maken, dan gaat de rest vlot
        img = img.resize((2 * MAX_BREEDTE, max(1, round(img.height * 2 * MAX_BREEDTE / img.width))), Image.LANCZOS)
    # wit (of bijna wit) wordt doorzichtig, zodat de handtekening ook op een gekleurde ondergrond goed staat
    r, g, b, a = img.split()
    wit = ImageChops.multiply(ImageChops.multiply(*(k.point(lambda v: 255 if v > 235 else 0) for k in (r, g)) ),
                              b.point(lambda v: 255 if v > 235 else 0))
    img.putalpha(ImageChops.subtract(a, wit))
    vak = img.getchannel("A").getbbox()
    if vak is None:
        raise HandtekeningFout("Op de afbeelding staat geen handtekening (alleen wit of doorzichtig).")
    marge = 8
    img = img.crop((max(0, vak[0] - marge), max(0, vak[1] - marge), min(img.width, vak[2] + marge),
                    min(img.height, vak[3] + marge)))
    if img.width > MAX_BREEDTE:
        img = img.resize((MAX_BREEDTE, max(1, round(img.height * MAX_BREEDTE / img.width))), Image.LANCZOS)
    uit = io.BytesIO()
    img.save(uit, "PNG")  # zonder metadata
    return uit.getvalue()


def opslaan(con, cid: int, data: bytes) -> None:
    png = verwerk(data)
    db.zet_instelling(con, _sleutel(cid), base64.b64encode(png).decode("ascii"))
    db.zet_instelling(con, _aan_sleutel(cid), "1")


def verwijderen(con, cid: int) -> None:
    con.execute("DELETE FROM instelling WHERE sleutel IN (?, ?)", (_sleutel(cid), _aan_sleutel(cid)))


def zet_aan(con, cid: int, aan: bool) -> None:
    db.zet_instelling(con, _aan_sleutel(cid), "1" if aan else "0")


def is_aan(con, cid: int) -> bool:
    return db.instelling(con, _aan_sleutel(cid)) == "1"


def png(con, cid: int) -> bytes | None:
    """De opgeslagen handtekening (ook als ze uit staat), of None."""
    w = db.instelling(con, _sleutel(cid))
    return base64.b64decode(w) if w else None


def voor_document(con, cid: int) -> bytes | None:
    """De handtekening als ze aan staat, anders None."""
    return png(con, cid) if is_aan(con, cid) else None



def afbeelding(con, cid: int) -> Afbeelding:
    """Het veld {{handtekening}} voor documenten van dit CSB."""
    return Afbeelding(voor_document(con, cid), BREEDTE_CM)
