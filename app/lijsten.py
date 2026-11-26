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


def _persoon(k: eml.Kandidaat) -> tuple:
    if k.korte_code:
        return ("code", k.korte_code)
    return ("naam", k.voorletters.replace(" ", "").upper(), k.tussenvoegsel.lower(), k.achternaam.lower(), k.geboortedatum)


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
        if len(varianten) > 1:
            kks = "; ".join(", ".join(str(x.kieskring) for x in ls) for ls in varianten.values())
            meldingen.append(("fout", f"Lijst {nr} ({lijsten[0].naam or 'blanco'}) heeft verschillende kandidaten per kieskring "
                                      f"(kieskringen {kks}): dat is een lijstengroep. De app ondersteunt lijstengroepen nog niet "
                                      "(Kieswet P 12, W 1 derde lid, W 3)."))
            continue
        eerste = lijsten[0]
        # de volledige persoonsgegevens: neem per positie het eerste record dat geen verwijzing is
        kandidaten = []
        for i, k in enumerate(eerste.kandidaten):
            vol = next((l.kandidaten[i] for l in lijsten if i < len(l.kandidaten) and not l.kandidaten[i].verwijzing), k)
            kandidaten.append(vol)
        types = {l.type for l in lijsten if l.type}
        if len(lijsten) > 1 and types and types != {"stel gelijkluidende lijsten"}:
            meldingen.append(("let_op", f"Lijst {nr}: in meer kieskringen dezelfde kandidaten, maar het type is "
                                        f"'{', '.join(sorted(types))}'. De app behandelt de lijsten als een stel gelijkluidende "
                                        "lijsten (P 2)."))
        eenheden.append(Eenheid(nr, eerste.naam, "stel gelijkluidende lijsten" if len(lijsten) > 1 else (eerste.type or ""),
                                [str(l.kieskring) for l in lijsten], kandidaten))
    return eenheden, meldingen
