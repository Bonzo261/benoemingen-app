"""Zetels en kandidaten binnen een lijstengroep (Kieswet P 12, P 13, P 15 – P 19).

Een lijstengroep: een partij levert in de kieskringen niet overal dezelfde lijst in (H 11, tweede lid). De groep telt
bij de zetelverdeling als één lijst (P 3); de zetels van de groep worden daarna over de lijsten van de groep verdeeld.
Een lijst van de groep kan zelf een stel gelijkluidende lijsten zijn (meer kieskringen, dezelfde kandidaten).

1. P 12: groepskiesdeler = stemcijfer van de groep / zetels van de groep; elke lijst krijgt zoveel zetels als de
   groepskiesdeler in haar stemcijfer past; de restzetels gaan naar de grootste overschotten (bij gelijke overschotten
   beslist het lot).
2. P 13: krijgt een lijst meer zetels dan zij kandidaten heeft, dan gaat het overschot door voortgezette toepassing van
   P 12 naar een andere lijst van de groep.
3. P 15: gekozen met voorkeurstemmen zijn de kandidaten die op de gezamenlijke lijsten waarop zij voorkomen meer stemmen
   hebben dan de voorkeurdrempel, in volgorde van hun stemmen, voor zover de groep zetels heeft.
4. P 16: staat zo iemand op meer lijsten, dan telt hij op de lijst waarop hij de meeste stemmen kreeg (bij gelijk aantal:
   de laagste kieskring), voor zover die lijst nog een zetel heeft. Heeft geen van zijn lijsten nog een zetel, dan krijgt
   hij er toch een op de lijst met de meeste stemmen en vervalt de zetel die bij P 12 als laatste aan een andere lijst
   van de groep is toegewezen (tweede lid).
5. P 17: de overige zetels van een lijst gaan naar de nog niet gekozen kandidaten van die lijst, in de volgorde van de
   lijst.
6. P 18: is iemand zo op meer lijsten gekozen, dan telt hij op de lijst met de meeste stemmen; op de andere lijsten
   schuift de volgende kandidaat door. Dat wordt herhaald tot alles vastligt.
7. P 19: rangschikking per lijst: eerst wie met P 15/P 16 op deze lijst gekozen is (in volgorde van toewijzing), dan de
   overige kandidaten boven de voorkeurdrempel (op stemmen), dan de rest in lijstvolgorde.

Interpretaties die het centraal stembureau moet nalopen staan in de meldingen (gelijke stand, P 13, P 16 lid 2).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction

from .rangschikking import boven


@dataclass
class Kand:
    positie: int
    persoon: str
    stemmen: int          # stemmen op deze lijst


@dataclass
class Lijst:
    sleutel: object       # bijvoorbeeld het id in de database
    kieskring: int        # laagste kieskringnummer van de lijst (voor gelijke stand, P 16 en P 18)
    stemcijfer: int
    kandidaten: list      # [Kand] in lijstvolgorde
    naam: str = ""


@dataclass
class Uitkomst:
    groepskiesdeler: Fraction
    zetels: dict                         # sleutel -> aantal zetels (na P 12, P 13 en P 16 lid 2)
    p12: list                            # [{"sleutel", "stemcijfer", "volle", "overschot", "rest"}]
    gekozen: dict                        # sleutel -> [(positie, grond)] in volgorde van toewijzing
    rangschikking: dict                  # sleutel -> [posities]
    groepsstemmen: dict                  # persoon -> stemmen op de gezamenlijke lijsten
    onthouden: list = field(default_factory=list)   # P 16 lid 2: [(persoon, sleutel_kreeg, sleutel_onthouden)]
    p18: list = field(default_factory=list)         # [(persoon, sleutel waarop hij telt, [andere sleutels])]
    meldingen: list = field(default_factory=list)


def _label(l: Lijst) -> str:
    return l.naam or f"kieskring {l.kieskring}"


def _haal_laatste_weg(rij: list, waarde) -> None:
    """Haalt het laatste voorkomen van waarde uit de lijst."""
    del rij[len(rij) - 1 - rij[::-1].index(waarde)]


def verdeel(zetels_groep: int, lijsten: list[Lijst], drempel: Fraction, of_gelijk: bool = False) -> Uitkomst:
    meldingen = []
    lijsten = sorted(lijsten, key=lambda l: l.kieskring)
    per = {l.sleutel: l for l in lijsten}
    totaal = sum(l.stemcijfer for l in lijsten)
    G = zetels_groep
    gkd = Fraction(totaal, G) if G and totaal else Fraction(0)

    # ---- P 12
    zetels, p12, volgorde_toewijzing = {}, [], []
    for l in lijsten:
        volle = int(Fraction(l.stemcijfer) // gkd) if gkd else 0
        zetels[l.sleutel] = volle
        volgorde_toewijzing += [l.sleutel] * volle
        p12.append({"sleutel": l.sleutel, "stemcijfer": l.stemcijfer, "volle": volle,
                    "overschot": Fraction(l.stemcijfer) - volle * gkd if gkd else Fraction(0), "rest": 0})
    rest = G - sum(zetels.values())
    overschot_volgorde = sorted(p12, key=lambda r: (-r["overschot"], per[r["sleutel"]].kieskring))
    if 0 < rest < len(overschot_volgorde) and overschot_volgorde[rest - 1]["overschot"] == overschot_volgorde[rest]["overschot"]:
        a, b = overschot_volgorde[rest - 1], overschot_volgorde[rest]
        meldingen.append(("let_op", f"P 12: {_label(per[a['sleutel']])} en {_label(per[b['sleutel']])} hebben een gelijk "
                                    "overschot; het lot beslist (P 12, vijfde lid). De app gaf de restzetel aan de laagste "
                                    "kieskring; controleer de uitkomst van de loting."))
    i = 0
    while rest > 0 and overschot_volgorde:
        r = overschot_volgorde[i % len(overschot_volgorde)]
        zetels[r["sleutel"]] += 1
        r["rest"] += 1
        volgorde_toewijzing.append(r["sleutel"])
        rest -= 1
        i += 1

    # ---- P 13: meer zetels dan kandidaten
    def aantal_kand(s):
        return len(per[s].kandidaten)
    for s in list(zetels):
        while zetels[s] > aantal_kand(s):
            ander = next((r["sleutel"] for r in overschot_volgorde[i % len(overschot_volgorde):] + overschot_volgorde
                          if r["sleutel"] != s and zetels[r["sleutel"]] < aantal_kand(r["sleutel"])), None)
            if ander is None:
                meldingen.append(("let_op", f"P 13: {_label(per[s])} heeft meer zetels dan kandidaten en geen andere lijst van "
                                            "de groep heeft nog kandidaten. De zetel gaat volgens P 13, tweede lid, naar een "
                                            "andere lijst of groep (grootste gemiddelden); dat rekent de app niet uit."))
                break
            zetels[s] -= 1
            zetels[ander] += 1
            _haal_laatste_weg(volgorde_toewijzing, s)
            volgorde_toewijzing.append(ander)
            meldingen.append(("info", f"P 13: {_label(per[s])} had meer zetels dan kandidaten; een zetel gaat naar {_label(per[ander])}."))
            i += 1

    # ---- stemmen per persoon op de gezamenlijke lijsten
    T, op = {}, {}
    for l in lijsten:
        for k in l.kandidaten:
            T[k.persoon] = T.get(k.persoon, 0) + k.stemmen
            op.setdefault(k.persoon, []).append((l, k))

    def beste_lijsten(persoon):
        return [l for l, k in sorted(op[persoon], key=lambda lk: (-lk[1].stemmen, lk[0].kieskring))]

    # ---- P 15 en P 16
    gekozen = {l.sleutel: [] for l in lijsten}
    bezet = {l.sleutel: 0 for l in lijsten}
    persoon_lijst = {}       # persoon -> sleutel waarop gekozen
    voorkeur = sorted((p for p in T if boven(T[p], drempel, of_gelijk)),
                      key=lambda p: (-T[p], min(l.kieskring for l, _ in op[p]), min(k.positie for _, k in op[p])))
    if 0 < G < len(voorkeur) and T[voorkeur[G - 1]] == T[voorkeur[G]]:
        meldingen.append(("let_op", f"P 15: kandidaten hebben evenveel stemmen ({T[voorkeur[G]]}) op de grens van de laatste "
                                    "zetel; het lot beslist (P 15). De app gebruikt de volgorde van de lijst."))
    onthouden = []
    for p in voorkeur[:G]:
        kandidaat_lijsten = beste_lijsten(p)
        doel = next((l for l in kandidaat_lijsten if bezet[l.sleutel] < zetels[l.sleutel]), None)
        if doel is None:
            # P 16, tweede lid
            doel = kandidaat_lijsten[0]
            weg = next((s for s in reversed(volgorde_toewijzing) if s != doel.sleutel and bezet[s] < zetels[s]), None)
            if weg is None:
                meldingen.append(("let_op", f"P 16, tweede lid: voor een kandidaat met voorkeurstemmen op {_label(doel)} is "
                                            "geen zetel van een andere lijst meer over. Controleer de verdeling."))
                continue
            zetels[doel.sleutel] += 1
            zetels[weg] -= 1
            _haal_laatste_weg(volgorde_toewijzing, weg)
            onthouden.append((p, doel.sleutel, weg))
            meldingen.append(("let_op", f"P 16, tweede lid: een kandidaat met voorkeurstemmen krijgt een zetel op {_label(doel)}; "
                                        f"daartegenover vervalt een zetel van {_label(per[weg])}. Controleer dit."))
        k = next(k for l, k in op[p] if l.sleutel == doel.sleutel)
        gekozen[doel.sleutel].append((k.positie, "P 15"))
        bezet[doel.sleutel] += 1
        persoon_lijst[p] = doel.sleutel
    vast = set(persoon_lijst)

    # ---- P 17 en P 18
    uitgesloten = {l.sleutel: set() for l in lijsten}   # personen die (P 18) op een andere lijst tellen
    p18 = []
    for _ronde in range(1000):
        p17 = {}
        for l in lijsten:
            vrij = zetels[l.sleutel] - bezet[l.sleutel]
            p17[l.sleutel] = [k for k in l.kandidaten if k.persoon not in vast and k.persoon not in uitgesloten[l.sleutel]][:max(vrij, 0)]
        dubbel = {}
        for s, ks in p17.items():
            for k in ks:
                dubbel.setdefault(k.persoon, []).append(s)
        dubbel = {p: ss for p, ss in dubbel.items() if len(ss) > 1}
        if not dubbel:
            break
        for p, ss in dubbel.items():
            best = next(l.sleutel for l in beste_lijsten(p) if l.sleutel in ss)
            for s in ss:
                if s != best:
                    uitgesloten[s].add(p)
            p18.append((p, best, [s for s in ss if s != best]))
    for s, ks in p17.items():
        for k in ks:
            gekozen[s].append((k.positie, "P 17"))
            persoon_lijst[k.persoon] = s
        if zetels[s] - bezet[s] > len(ks):
            meldingen.append(("let_op", f"{_label(per[s])}: niet alle zetels konden aan een kandidaat worden toegewezen."))

    # ---- P 19
    rangschikking = {}
    for l in lijsten:
        eerst = [pos for pos, grond in gekozen[l.sleutel] if grond == "P 15"]
        hoog = sorted((k for k in l.kandidaten if k.positie not in eerst and boven(T[k.persoon], drempel, of_gelijk)),
                      key=lambda k: (-T[k.persoon], k.positie))
        bovenpos = [k.positie for k in hoog]
        rangschikking[l.sleutel] = eerst + bovenpos + [k.positie for k in l.kandidaten if k.positie not in eerst and k.positie not in bovenpos]
    return Uitkomst(gkd, zetels, p12, gekozen, rangschikking, T, onthouden=onthouden, meldingen=meldingen, p18=p18)
