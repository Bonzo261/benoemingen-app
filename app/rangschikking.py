"""Rangschikking van de kandidaten per lijst (Kieswet P 15, P 16 en P 19).

Werkwijze (gemeenteraad, één kieskring):
1. kandidaten met een aantal stemmen groter dan de voorkeurdrempel staan
   bovenaan, in volgorde van hun aantal stemmen (bij gelijk aantal: de volgorde
   op de lijst);
2. daarna de overige kandidaten in de volgorde van de lijst.
De eerste <zetels van de lijst> kandidaten zijn gekozen; de rest is de volgorde
waarin opvolgers in aanmerking komen (W 1 verwijst naar P 19).

Let op: bij gelijke stemmen kan de wet loting voorschrijven. De app gebruikt
dan de lijstvolgorde en meldt het, zodat het CSB dit kan controleren.
"""
from __future__ import annotations

from fractions import Fraction


def kiesdeler(totaal_stemmen: int, zetels: int) -> Fraction:
    return Fraction(totaal_stemmen, zetels) if zetels else Fraction(0)


def drempel(kd: Fraction, percentage: int) -> Fraction:
    return kd * Fraction(percentage, 100)


def standaard_drempelpercentage(categorie: str, zetels: int) -> int:
    """Voorkeurdrempel als de 110a er geen heeft: 25%, of 50% bij minder dan 19 zetels (P 15; zo rekent Abacus ook).
    Europees Parlement 10% (Y 23a), Eerste Kamer 100%: de hele kiesdeler (U 15, derde lid)."""
    if categorie == "EP":
        return 10
    if categorie == "EK":
        return 100
    if zetels < 19:
        return 50
    return 25


def boven(stemmen, drempelwaarde: Fraction, of_gelijk: bool = False) -> bool:
    """Haalt een aantal stemmen de voorkeurdrempel? P 15: *groter dan* de drempel (zoals Abacus). Bij de Eerste Kamer:
    groter dan *of gelijk aan* de kiesdeler (U 15, derde lid)."""
    if drempelwaarde <= 0:
        return False
    s = Fraction(stemmen or 0)
    return s >= drempelwaarde if of_gelijk else s > drempelwaarde


def rangschik(posities: list[int], stemmen: dict[int, int], drempelwaarde: Fraction, of_gelijk: bool = False):
    """posities: kandidaatposities op de lijst; stemmen: positie -> stemmen.

    Geeft (volgorde, meldingen) terug. volgorde is een lijst posities.
    """
    # P 15: een aantal stemmen *groter dan* de voorkeurdrempel (zoals Abacus)
    hoog = [p for p in posities if boven(stemmen.get(p, 0), drempelwaarde, of_gelijk)]
    hoog.sort(key=lambda p: (-stemmen.get(p, 0), p))
    meldingen = []
    for a, b in zip(hoog, hoog[1:]):
        if stemmen.get(a, 0) == stemmen.get(b, 0):
            meldingen.append(f"Kandidaten {a} en {b} hebben evenveel stemmen ({stemmen.get(a, 0)}) en zitten boven de "
                             "voorkeurdrempel. De app gebruikt de lijstvolgorde; controleer of loting nodig is.")
    rest = [p for p in posities if p not in hoog]
    return hoog + rest, meldingen
