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
    """Voorkeurdrempel als de 110a er geen heeft: 25%, of 50% bij een GR met minder dan 19 zetels."""
    if categorie == "GR" and zetels < 19:
        return 50
    return 25


def rangschik(posities: list[int], stemmen: dict[int, int], drempelwaarde: Fraction):
    """posities: kandidaatposities op de lijst; stemmen: positie -> stemmen.

    Geeft (volgorde, meldingen) terug. volgorde is een lijst posities.
    """
    # P 15: een aantal stemmen *groter dan* de voorkeurdrempel (zoals Abacus)
    boven = [p for p in posities if Fraction(stemmen.get(p, 0)) > drempelwaarde and drempelwaarde > 0]
    boven.sort(key=lambda p: (-stemmen.get(p, 0), p))
    meldingen = []
    for a, b in zip(boven, boven[1:]):
        if stemmen.get(a, 0) == stemmen.get(b, 0):
            meldingen.append(f"Kandidaten {a} en {b} hebben evenveel stemmen ({stemmen.get(a, 0)}) en zitten boven de "
                             "voorkeurdrempel. De app gebruikt de lijstvolgorde; controleer of loting nodig is.")
    rest = [p for p in posities if p not in boven]
    return boven + rest, meldingen
