"""Lijsten bij een verkiezing met meer kieskringen (provinciale staten).

Kieswet P 2: een stel gelijkluidende lijsten (dezelfde kandidaten in dezelfde volgorde in meer kieskringen) geldt bij
de uitslag als één lijst; de stemmen worden opgeteld. Een partij die maar in één of enkele kieskringen meedoet, heeft
één lijst. Heeft een partij in verschillende kieskringen verschillende lijsten, dan vormen die een lijstengroep (P 3,
P 12): elke lijst krijgt eigen zetels en een eigen rangschikking. Dat ondersteunt de app nog niet.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import eml


@dataclass
class Eenheid:
    nr: int
    naam: str
    type: str
    kieskringen: list = field(default_factory=list)
    kandidaten: list = field(default_factory=list)   # eml.Kandidaat uit de eerste kieskring, met de volledige gegevens
    groep: bool = False                              # deel van een lijstengroep


def persoon(k) -> str:
    """Sleutel voor dezelfde persoon op verschillende lijsten van een lijstengroep."""
    return "|".join(str(x) for x in _persoon(k))


def _persoon(k: eml.Kandidaat) -> tuple:
    if k.korte_code:
        return ("code", k.korte_code)
    return ("naam", k.voorletters.replace(" ", "").upper(), k.tussenvoegsel.lower(), k.achternaam.lower(), k.geboortedatum)


def _kk_tekst(groepen) -> str:
    return "; ".join("kieskring " + ", ".join(g) for g in groepen)


def _kk_sleutel(kk: str):
    return (0, int(kk)) if str(kk).isdigit() else (1, str(kk))


def samenvoegen(k230: eml.Kandidatenlijsten) -> tuple[list[Eenheid], list]:
    """Groepeert de lijsten per lijstnummer. Geeft (eenheden, meldingen)."""
    per_nr: dict = {}
    for l in k230.lijsten:
        per_nr.setdefault(l.nr, []).append(l)
    eenheden, meldingen = [], []
    for nr in sorted(per_nr):
        lijsten = sorted(per_nr[nr], key=lambda l: _kk_sleutel(l.kieskring))
        varianten: dict = {}
        for l in lijsten:
            varianten.setdefault(tuple(_persoon(k) for k in l.kandidaten), []).append(l)
        groep = len(varianten) > 1
        # e-KS geeft in kr:ListData BelongsToSet aan welke lijsten samen een stel vormen. Dat moet kloppen met de
        # vergelijking van de kandidaten; zo niet, dan een waarschuwing (de app gaat uit van de kandidaten).
        stellen_eks = {}
        for l in lijsten:
            if l.stel:
                stellen_eks.setdefault(l.stel, set()).add(str(l.kieskring))
        if stellen_eks:
            eigen = sorted(sorted(str(x.kieskring) for x in ls) for ls in varianten.values() if len(ls) > 1)
            eks = sorted(sorted(v) for v in stellen_eks.values() if len(v) > 1)
            if eigen != eks:
                meldingen.append(("let_op", f"Lijst {nr}: volgens het bestand (BelongsToSet) vormen de lijsten in "
                                            f"{_kk_tekst(eks) or 'geen kieskringen'} een stel, maar volgens de kandidaten "
                                            f"{_kk_tekst(eigen) or 'geen kieskringen'}. De app gaat uit van de kandidaten."))
        if groep:
            types = {l.type for l in lijsten if l.type}
            if types and types != {"lijstengroep"}:
                meldingen.append(("let_op", f"Lijst {nr}: verschillende kandidaten per kieskring, maar het type is "
                                            f"'{', '.join(sorted(types))}'. De app behandelt de lijsten als een lijstengroep (P 3)."))
            meldingen.append(("info", f"Lijst {nr} ({lijsten[0].naam or 'blanco'}) is een lijstengroep: "
                                      + "; ".join(f"kieskring {', '.join(str(x.kieskring) for x in ls)}" for ls in varianten.values())
                                      + ". De zetels worden over de lijsten van de groep verdeeld (P 12)."))
            for ls in varianten.values():
                eenheden.append(_eenheid(nr, ls, groep=True))
            continue
        types = {l.type for l in lijsten if l.type}
        if len(lijsten) > 1 and types and types != {"stel gelijkluidende lijsten"}:
            meldingen.append(("let_op", f"Lijst {nr}: in meer kieskringen dezelfde kandidaten, maar het type is "
                                        f"'{', '.join(sorted(types))}'. De app behandelt de lijsten als een stel gelijkluidende "
                                        "lijsten (P 2)."))
        eenheden.append(_eenheid(nr, lijsten))
    return eenheden, meldingen


def _eenheid(nr, lijsten, groep=False) -> Eenheid:
    eerste = lijsten[0]
    # de volledige persoonsgegevens: neem per positie het eerste record dat geen verwijzing is
    kandidaten = []
    for i, k in enumerate(eerste.kandidaten):
        vol = next((l.kandidaten[i] for l in lijsten if i < len(l.kandidaten) and not l.kandidaten[i].verwijzing), k)
        kandidaten.append(vol)
    if len(lijsten) > 1:
        soort = "stel gelijkluidende lijsten"
    else:
        soort = "lijst in een lijstengroep" if groep else (eerste.type if eerste.type != "lijstengroep" else "")
    return Eenheid(nr, eerste.naam, soort, [str(l.kieskring) for l in lijsten], kandidaten, groep)
