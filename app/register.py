"""Register: inlezen van de uitslag, benoemingen, vacatures en opvolging.

Wettelijke basis (samengevat, Kieswet stand 01-10-2026):
- V 1: kennisgeving van de benoeming aan de benoemde en aan het orgaan.
- V 2: aannemen binnen 10 dagen; 28 dagen bij een plaats die openvalt na de eerste
  samenkomst van het nieuw gekozen orgaan. Geen bericht = niet aangenomen.
- W 1: opvolger = hoogst geplaatste kandidaat van dezelfde lijst volgens P 19;
  het CSB benoemt binnen 14 dagen.
- W 2: kandidaten die buiten beschouwing blijven.
"""
from __future__ import annotations

import hashlib
from fractions import Fraction
import json
import re
import os
from dataclasses import dataclass
from datetime import date, timedelta

from . import db, eml, lijsten as lijstenmod, termijnen
from .rangschikking import boven, drempel, kiesdeler, rangschik, standaard_drempelpercentage

TERMIJN_UITSLAG = 10
TERMIJN_VACATURE_NA_EERSTE_VERGADERING = 28
TERMIJN_CSB_BENOEMEN = 14

REDENEN_VACATURE = {
    "niet_aangenomen": "heeft de benoeming niet aangenomen",
    "geacht_niet_aangenomen": ("heeft niet binnen de wettelijke termijn laten weten dat hij of zij de benoeming aanneemt en "
                               "wordt daarom geacht de benoeming niet aan te nemen"),
    "niet_toegelaten": "is niet als lid toegelaten",
    "ontslag": "heeft ontslag genomen",
    "overlijden": "is overleden",
    "einde_lidmaatschap": "is geen lid meer (artikel X 1 van de Kieswet)",
    "tijdelijk_ontslag": "heeft tijdelijk ontslag (artikel X 10 van de Kieswet)",
    "vervanger_weg": "is als tijdelijk vervanger in een vaste plaats benoemd",
    "wethouder": "is benoemd tot wethouder en wordt geacht ontslag te nemen als lid van de raad "
                 "(artikel 13, tweede lid, van de Gemeentewet)",
    "gedeputeerde": "is benoemd tot gedeputeerde en wordt geacht ontslag te nemen als lid van provinciale staten "
                    "(artikel 13, tweede lid, van de Provinciewet)",
    "minister": "is benoemd tot minister of staatssecretaris; dat ambt is onverenigbaar met het lidmaatschap van de "
                "Tweede Kamer (artikel 57, tweede lid, van de Grondwet)",
    "eilandgedeputeerde": "is benoemd tot eilandgedeputeerde en wordt geacht ontslag te nemen als lid van de eilandsraad "
                          "(artikel 14, derde lid, van de Wet openbare lichamen Bonaire, Sint Eustatius en Saba)",
}
REDENEN_BESTUURDER = ("wethouder", "gedeputeerde", "minister", "eilandgedeputeerde")

# Een raadslid of statenlid dat wethouder of gedeputeerde wordt, wordt geacht ontslag te nemen, maar mag lid blijven
# tot de toelating (goedkeuring van de geloofsbrief) van zijn opvolger onherroepelijk is, of tot het centraal
# stembureau heeft besloten dat er geen opvolger kan worden benoemd (art. 13, tweede lid, onder b, Gemeentewet en
# Provinciewet; X 6 Kieswet).
BLIJFT_LID = {
    "wethouder": "artikel 13, tweede lid, onder b, van de Gemeentewet",
    "gedeputeerde": "artikel 13, tweede lid, onder b, van de Provinciewet",
    "eilandgedeputeerde": "artikel 14, tweede lid, onder b, van de Wet openbare lichamen Bonaire, Sint Eustatius en Saba",
}

# Functies die onverenigbaar zijn met het raadslidmaatschap (artikel 13, eerste lid, Gemeentewet). Dit is geen grond
# om iemand bij de opvolging over te slaan (W 2 noemt het niet): de kandidaat wordt benoemd en moet de functie
# neerleggen voordat de raad hem of haar toelaat (artikel V 4, eerste lid, Kieswet). De lijst is een hulp; "anders"
# laat een eigen omschrijving toe.
ONVERENIGBAAR = {
    "wethouder": "wethouder",
    "burgemeester": "burgemeester",
    "ambtenaar": "ambtenaar in dienst van de gemeente of werkzaam ten behoeve van de gemeente",
    "gedeputeerde": "gedeputeerde",
    "rekenkamer": "lid van de rekenkamer",
    "minister": "minister of staatssecretaris",
    "eilandgedeputeerde": "eilandgedeputeerde",
    "anders": "andere onverenigbare functie",
}


class RegisterFout(ValueError):
    pass


def d(s: str) -> date:
    return date.fromisoformat(s)


def plus_dagen(datum: str, dagen: int) -> str:
    return (d(datum) + timedelta(days=dagen)).isoformat()


def termijn_csb(con, vacature) -> tuple[str, str]:
    """Uiterste dag waarop het CSB in een open plaats benoemt (W 1, eerste lid: binnen 14 dagen), met Atw-uitleg."""
    return termijnen.einde(vacature["datum"], TERMIJN_CSB_BENOEMEN, con)


# ------------------------------------------------------------------ inlezen

@dataclass
class Invoer:
    def110a: eml.Definitie | None = None
    k230: eml.Kandidatenlijsten | None = None      # 230c (of 230b als er geen 230c is)
    k230b: eml.Kandidatenlijsten | None = None     # 230b ter controle
    t510: eml.Telling | None = None
    u520: eml.Uitslag | None = None


def lees_bestanden(bestanden: list[tuple[str, bytes]]):
    """Herkent en leest de bestanden. Geeft (Invoer, meldingen, [(soort, naam, data)])."""
    inv = Invoer()
    meldingen, gelezen = [], []
    soort_510 = ""
    tellingen_c, andere_510 = [], []
    for naam, data in bestanden:
        try:
            s = eml.soort(data)
            if s == "110a":
                inv.def110a = eml.lees_110a(data)
            elif s == "230c":
                k = eml.lees_230(data)
                inv.k230 = eml.voeg_230_samen(inv.k230, k) if inv.k230 is not None else k
            elif s == "230b":
                k = eml.lees_230(data)
                inv.k230b = eml.voeg_230_samen(inv.k230b, k) if inv.k230b is not None else k
            elif s == "510d":
                if soort_510 == "510d":
                    meldingen.append(("let_op", f"{naam}: er is meer dan één 510d; de app gebruikt de laatste."))
                inv.t510, soort_510 = eml.lees_510(data), s
            elif s.startswith("510"):
                t = eml.lees_510(data)
                if s == "510c":
                    tellingen_c.append((naam, t))
                else:
                    meldingen.append(("let_op", f"{naam}: dit is een {s} (telling van een gemeente). Voor de uitslag is "
                                                "de 510d (CSB) bedoeld, of de 510c's van alle hoofdstembureaus."))
                    andere_510.append((naam, t))
            elif s == "520":
                inv.u520 = eml.lees_520(data)
            else:
                meldingen.append(("fout", f"{naam}: EML {s or '?'} wordt niet gebruikt in deze app."))
                continue
            gelezen.append((s, naam, data))
        except eml.EMLFout as e:
            meldingen.append(("fout", f"{naam}: {e}"))
    if inv.t510 is not None and (tellingen_c or andere_510):
        weg = {n for n, _ in tellingen_c + andere_510}
        gelezen = [x for x in gelezen if x[1] not in weg]
        meldingen[:] = [x for x in meldingen if "Voor de uitslag is de 510d" not in x[1]]
        meldingen.append(("info", f"{len(weg)} telling(en) van hoofdstembureaus of gemeenten niet gebruikt; de 510d van "
                                  "het centraal stembureau is er."))
    elif tellingen_c:
        kks = [t.contest[0] for _, t in tellingen_c]
        dubbel = sorted({k for k in kks if kks.count(k) > 1})
        if dubbel:
            meldingen.append(("fout", "Er zijn meer 510c's voor dezelfde kieskring: " + ", ".join(dubbel) + "."))
        inv.t510 = eml.voeg_510c_samen([t for _, t in tellingen_c])
        meldingen.append(("info", f"Geen 510d: de app telt de {len(tellingen_c)} telling(en) van de hoofdstembureaus "
                                  "(510c) op."))
        if inv.def110a is not None:
            verwacht = {str(nr) for nr, _ in inv.def110a.kieskringen}
            ontbreekt = sorted(verwacht - {eml.kieskring_nr(k) or k for k in kks}, key=lambda x: (len(x), x))
            if ontbreekt and len(verwacht) > 0:
                namen = dict((str(nr), n) for nr, n in inv.def110a.kieskringen)
                meldingen.append(("fout", "De 510c ontbreekt voor kieskring " + ", ".join(
                    f"{k} ({namen.get(k, '')})" for k in ontbreekt) + ". Zonder alle kieskringen klopt het totaal niet."))
    elif andere_510:
        inv.t510 = andere_510[-1][1]
    if inv.k230 is None and inv.k230b is not None:
        inv.k230 = inv.k230b
        meldingen.append(("let_op", "Er is geen 230c. De kandidaten komen uit de 230b, die geen adressen bevat. "
                                    "Vul de correspondentieadressen in voordat u brieven maakt."))
    # zelfde verkiezing?
    ids = {x.verkiezing.id for x in (inv.def110a, inv.k230, inv.k230b, inv.t510, inv.u520) if x is not None}
    if len(ids) > 1:
        meldingen.append(("fout", "De bestanden horen bij verschillende verkiezingen: " + ", ".join(sorted(ids)) + "."))
    for x in (inv.k230,):
        if x is not None:
            meldingen.extend(x.meldingen)
    return inv, meldingen, gelezen


ONDERSTEUND = ("GR", "PS", "AB", "TK", "EK", "EP", "KC", "ER")
# Eén kieskring: meer kandidatenlijsten per lijstnummer kan dan niet.
EEN_KIESKRING = ("GR", "AB", "EP", "KC", "ER")


def controleer_invoer(inv: Invoer) -> list:
    m = []
    if inv.def110a is None:
        m.append(("fout", "De verkiezingsdefinitie (110a) ontbreekt."))
    if inv.k230 is None:
        m.append(("fout", "De kandidatenlijsten ontbreken (230c, of anders 230b)."))
    if inv.t510 is None:
        m.append(("fout", "De totaaltelling (510d) ontbreekt; zonder stemmen kan de app de rangschikking niet maken."))
    cat = inv.def110a.verkiezing.categorie if inv.def110a else ""
    if inv.def110a and cat not in ONDERSTEUND:
        m.append(("fout", f"Deze versie ondersteunt de gemeenteraad (GR), provinciale staten (PS), het algemeen bestuur van "
                          f"een waterschap (AB), de Tweede Kamer (TK), de Eerste Kamer (EK), het Europees Parlement (EP) en "
                          f"een kiescollege (KC) en een eilandsraad (ER). Dit is {cat}."))
    if inv.k230:
        kks = {l.kieskring for l in inv.k230.lijsten}
        if len(kks) > 1 and cat in EEN_KIESKRING:
            m.append(("fout", "De kandidatenlijsten hebben meer dan één kieskring, maar bij deze verkiezing (gemeenteraad, "
                              "algemeen bestuur, Europees Parlement, kiescollege of eilandsraad) is er één."))
        if len(kks) > 1:
            eenheden, mm = lijstenmod.samenvoegen(inv.k230)
            m.extend(mm)
            groep_kks = {kk for e in eenheden if e.groep for kk in e.kieskringen}
            if groep_kks and inv.t510 is not None and inv.def110a is not None:
                per_kk = eml.eenheid_per_kieskring(inv.t510, inv.def110a.kieskringen)
                mist = sorted(groep_kks - set(per_kk), key=lambda x: (len(x), x))
                if mist:
                    m.append(("fout", "Er is een lijstengroep. Daarvoor zijn de stemmen per kieskring nodig, want de totalen "
                                      "in de 510d tellen kandidaten op hetzelfde nummer bij elkaar, ook als dat per kieskring "
                                      "verschillende personen zijn. De 510d bevat geen telling per hoofdstembureau voor "
                                      "kieskring " + ", ".join(mist) + "."))
            if inv.def110a and inv.def110a.kieskringen:
                bekend = {str(nr) for nr, _ in inv.def110a.kieskringen}
                vreemd = sorted(str(x) for x in kks if str(x) not in bekend and str(x) not in ("geen", "alle"))
                if vreemd and len(bekend) > 1:
                    m.append(("let_op", "De kandidatenlijsten noemen kieskringen die niet in de 110a staan: " + ", ".join(vreemd)))
    if inv.k230 and inv.k230b and inv.k230 is not inv.k230b:
        m.extend(vergelijk_230(inv.k230, inv.k230b))
    if inv.k230 and inv.t510:
        lijsten = {l.nr for l in inv.k230.lijsten}
        extra = set(inv.t510.lijststemmen) - lijsten
        if extra:
            m.append(("fout", "In de 510d staan lijsten die niet in de kandidatenlijsten staan: " + ", ".join(map(str, sorted(extra)))))
    return m


def vergelijk_230(c: eml.Kandidatenlijsten, b: eml.Kandidatenlijsten) -> list:
    m = []
    idx = {(k.kieskring, k.lijst, k.positie): k for l in b.lijsten for k in l.kandidaten}
    for l in c.lijsten:
        for k in l.kandidaten:
            o = idx.pop((k.kieskring, k.lijst, k.positie), None)
            if o is None:
                m.append(("let_op", f"Lijst {k.lijst}, kandidaat {k.positie} ({k.naam}) staat wel in de 230c, niet in de 230b."))
            elif (o.achternaam, o.voorletters, o.geboortedatum) != (k.achternaam, k.voorletters, k.geboortedatum):
                m.append(("let_op", f"Lijst {k.lijst}, kandidaat {k.positie}: 230c ({k.naam}) en 230b ({o.naam}) verschillen."))
    for (_kk, l, p), o in idx.items():
        m.append(("let_op", f"Lijst {l}, kandidaat {p} ({o.naam}) staat wel in de 230b, niet in de 230c."))
    return m


def lees_stemwaarden(inv: Invoer, velden: dict) -> dict:
    """Eerste Kamer: de stemwaarde per provincie en kiescollege (artikel U 2), zoals het centraal stembureau die in de
    Staatscourant heeft bekendgemaakt. Ze staan niet in de EML-bestanden en worden dus ingevuld. velden: nr -> tekst."""
    uit, mist = {}, []
    for nr, naam in inv.def110a.kieskringen:
        w = str(velden.get(str(nr), "")).strip()
        if w.isdigit() and int(w) > 0:
            uit[str(nr)] = int(w)
        else:
            mist.append(naam or str(nr))
    if mist:
        raise RegisterFout("Vul de stemwaarde in van: " + ", ".join(mist) + ". De stemwaarden staan niet in de EML-bestanden; "
                           "het centraal stembureau maakt ze bekend in de Staatscourant (artikel U 2, vierde lid).")
    return uit


def importeer(con, orgaan_id: int, inv: Invoer, gelezen, gebruiker_id: int, handmatige_zetels: dict | None = None,
              stemwaarden: dict | None = None):
    """Maakt een zittingsperiode met lijsten, kandidaten, adressen, stemmen en rangschikking.
    Eerste Kamer: stemwaarden (kieskringnummer -> stemwaarde) zijn verplicht; de stemmen worden daarmee gewogen."""
    fouten = [x for x in controleer_invoer(inv) if x[0] == "fout"]
    if fouten:
        raise RegisterFout(" ".join(x[1] for x in fouten))
    if inv.def110a.verkiezing.categorie == "EK":
        stemwaarden = lees_stemwaarden(inv, stemwaarden or {})
        inv.t510 = eml.weeg(inv.t510, inv.def110a.kieskringen, stemwaarden)
    else:
        stemwaarden = None
    v = inv.def110a.verkiezing
    zetels = inv.def110a.zetels
    pct = inv.def110a.voorkeurdrempel or standaard_drempelpercentage(v.categorie, zetels)
    meldingen = []
    with db.transactie(con):
        if con.execute("SELECT 1 FROM periode WHERE orgaan_id=? AND verkiezing_id=?", (orgaan_id, v.id)).fetchone():
            raise RegisterFout(f"Voor dit orgaan is de verkiezing {v.id} al ingelezen.")
        cur = con.execute(
            "INSERT INTO periode (orgaan_id, verkiezing_id, verkiezing_naam, categorie, verkiezingsdatum, zetels, drempel_pct, aangemaakt,"
            " kieskringen, stemwaarden) VALUES (?,?,?,?,?,?,?,?,?,?)", (orgaan_id, v.id, v.naam, v.categorie, v.datum, zetels, pct,
                                                                     db.nu(), json.dumps(inv.def110a.kieskringen, ensure_ascii=False),
                                                                     json.dumps(stemwaarden) if stemwaarden else ""))
        pid = cur.lastrowid
        if stemwaarden:
            meldingen.append(("info", "De stemmen zijn gewogen met de stemwaarden (artikel U 2): " + ", ".join(
                f"{naam or nr} {stemwaarden[str(nr)]}" for nr, naam in inv.def110a.kieskringen) + "."))
            db.log(con, gebruiker_id, pid, "stemwaarden", stemwaarden)
        for s, naam, data in gelezen:
            con.execute("INSERT INTO bestand (periode_id, soort, naam, sha256, inhoud, door, op) VALUES (?,?,?,?,?,?,?)",
                        (pid, s, naam, eml.sha256(data), data, gebruiker_id, db.nu()))
        kandidaat_ids = {}
        eenheden, _ = lijstenmod.samenvoegen(inv.k230)
        groep_nrs = {e.nr for e in eenheden if e.groep}
        per_kk = eml.eenheid_per_kieskring(inv.t510, inv.def110a.kieskringen)
        for l in eenheden:
            heeft_kk = bool(l.kieskringen) and all(kk in per_kk for kk in l.kieskringen)
            if l.groep:
                # binnen een lijstengroep: de stemmen van de kieskringen van deze lijst (de totalen van de 510d tellen
                # per nummer op, over de lijsten van de groep heen)
                lijststemmen = sum(per_kk[kk]["lijst"].get(l.nr, 0) for kk in l.kieskringen)
                kstemmen = {k.positie: sum(per_kk[kk]["kandidaat"].get((l.nr, k.positie), 0) for kk in l.kieskringen)
                            for k in l.kandidaten}
            else:
                lijststemmen = inv.t510.lijststemmen.get(l.nr, 0)
                if any((l.nr, k.positie) in inv.t510.kandidaatstemmen for k in l.kandidaten):
                    kstemmen = {k.positie: inv.t510.kandidaatstemmen.get((l.nr, k.positie), 0) for k in l.kandidaten}
                elif heeft_kk:
                    # OSV2020 noemt kandidaten in het totaal alleen bij korte code; per kieskring staat ook het nummer
                    kstemmen = {k.positie: sum(per_kk[kk]["kandidaat"].get((l.nr, k.positie), 0) for kk in l.kieskringen)
                                for k in l.kandidaten}
                else:
                    kstemmen = {k.positie: inv.t510.kandidaatstemmen_code.get((l.nr, k.korte_code), 0) for k in l.kandidaten}
            if heeft_kk:
                # korte codes uit de telling per kieskring, als de kandidatenlijst (bijv. een 230b) ze niet heeft
                for k in l.kandidaten:
                    if not k.korte_code:
                        k.korte_code = next((per_kk[kk]["code"].get((l.nr, k.positie)) for kk in l.kieskringen
                                             if per_kk[kk]["code"].get((l.nr, k.positie))), "")
            lid = con.execute("INSERT INTO lijst (periode_id, nr, naam, type, stemmen, kieskringen, groep) VALUES (?,?,?,?,?,?,?)",
                              (pid, l.nr, l.naam, l.type, lijststemmen, ",".join(l.kieskringen), 1 if l.groep else 0)).lastrowid
            for k in l.kandidaten:
                kid = con.execute(
                    "INSERT INTO kandidaat (periode_id, lijst_id, positie, voorletters, voornaam, tussenvoegsel, achternaam,"
                    " geboortedatum, geslacht, woonplaats_kandidatenlijst, woonland, korte_code, stemmen, persoon)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pid, lid, k.positie, k.voorletters, k.voornaam, k.tussenvoegsel, k.achternaam, k.geboortedatum,
                     k.geslacht, k.woonplaats, k.woonland, k.korte_code, kstemmen[k.positie],
                     lijstenmod.persoon(k))).lastrowid
                if not l.groep:
                    kandidaat_ids[(l.nr, k.positie)] = kid
                bron = f"{inv.k230.soort} ({v.id})"
                if k.correspondentieadres is not None:
                    _adres_toevoegen(con, kid, "correspondentie", "", k.correspondentieadres, v.kandidaatstelling or db.nu()[:10], bron, gebruiker_id)
                elif k.gemachtigde_adres is not None:
                    _adres_toevoegen(con, kid, "gemachtigde", k.gemachtigde_naam, k.gemachtigde_adres, v.kandidaatstelling or db.nu()[:10], bron, gebruiker_id)
        # zetels per lijst
        zetels_per_lijst = {}
        if inv.u520 is not None:
            if not inv.u520.oud_formaat:
                koppel_520(inv.u520, inv.k230, overslaan=groep_nrs)
            zetels_per_lijst = dict(inv.u520.zetels)
            onbekend = [g for g in inv.u520.gekozen if g not in kandidaat_ids]
            if onbekend:
                raise RegisterFout("In de 520 staan gekozen kandidaten die niet in de kandidatenlijsten staan: "
                                   + ", ".join(f"lijst {a} nr {b}" for a, b in onbekend))
        elif handmatige_zetels:
            zetels_per_lijst = {int(k): int(v) for k, v in handmatige_zetels.items() if int(v)}
        else:
            raise RegisterFout("Er is geen 520. Vul het aantal zetels per lijst in (uit het proces-verbaal P 22).")
        if sum(zetels_per_lijst.values()) != zetels:
            # De EML's van het centraal stembureau zijn officieel: de app past niets zelf aan, maar meldt het. Het centraal
            # stembureau kan het aantal te verdelen zetels op de periodepagina aanpassen (bijv. AB2023 Rijn en IJssel:
            # de 110a noemt 30, ook de geborgde zetels; de 520 verdeelt er 26).
            meldingen.append(("let_op", f"Samen {sum(zetels_per_lijst.values())} zetels toegewezen; de 110a noemt {zetels}. "
                                        f"De app rekent kiesdeler en voorkeurdrempel met {zetels} uit de 110a. Noemt de 110a "
                                        "ook zetels die niet gekozen worden (zoals geborgde zetels bij een waterschap), pas dan "
                                        "het aantal te verdelen zetels aan op de periodepagina."))
        for nr, z in zetels_per_lijst.items():
            con.execute("UPDATE lijst SET zetels=? WHERE periode_id=? AND nr=? AND groep=0", (z, pid, nr))
        meldingen += bereken_rangschikking(con, pid, inv.u520)
        meldingen += verdeel_lijstengroepen(con, pid, zetels_per_lijst, inv.u520)
        db.log(con, gebruiker_id, pid, "uitslag ingelezen",
               {"verkiezing": v.id, "bestanden": [(s, n, eml.sha256(dt)) for s, n, dt in gelezen]})
    return pid, list(dict.fromkeys(meldingen))  # dezelfde melding één keer (bijv. P 16 bij meerdere zetels)


def _adres_toevoegen(con, kid, soort, tav, a: eml.Adres, ingang, bron, gebruiker_id):
    con.execute("INSERT INTO adres (kandidaat_id, soort, t_a_v, regels, postcode, plaats, land, ingangsdatum, bron, door, op)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (kid, soort, tav, json.dumps(a.regels, ensure_ascii=False), a.postcode, a.plaats, a.land, ingang, bron,
                 gebruiker_id, db.nu()))


def _sleutel_naam(voorletters, tussenvoegsel, achternaam) -> tuple:
    return (re.sub(r"[\s.]", "", voorletters or "").upper(), (tussenvoegsel or "").strip().lower(),
            (achternaam or "").strip().lower())


def koppel_520(u: eml.Uitslag, k230: eml.Kandidatenlijsten, overslaan=()):
    """Zoekt bij elke gekozene uit de 520 het nummer op de lijst: op korte code, anders op naam (en woonplaats).
    Vult u.gekozen in de volgorde van verkiezing. Geeft een RegisterFout als iemand niet eenduidig te vinden is.
    Lijstengroepen (overslaan) worden niet gekoppeld: de 520 zegt niet op welke lijst van de groep iemand gekozen is."""
    per_lijst: dict = {}
    for l in k230.lijsten:
        if l.nr in overslaan:
            continue
        for k in l.kandidaten:
            per_lijst.setdefault(l.nr, {})[k.positie] = k  # bij meer kieskringen: dezelfde persoon op dezelfde positie
    gekozen, fouten = [], []
    for nr, lijst in u.per_lijst.items():
        if nr in overslaan:
            continue
        kandidaten = per_lijst.get(nr, {})
        for g in lijst:
            kandidaat = None
            if g.korte_code:
                kandidaat = [p for p, k in kandidaten.items() if k.korte_code and k.korte_code == g.korte_code]
            if not kandidaat:
                sleutel = _sleutel_naam(g.voorletters, g.tussenvoegsel, g.achternaam)
                kandidaat = [p for p, k in kandidaten.items() if _sleutel_naam(k.voorletters, k.tussenvoegsel, k.achternaam) == sleutel]
                if len(kandidaat) > 1 and g.woonplaats:
                    kandidaat = [p for p in kandidaat if kandidaten[p].woonplaats.lower() == g.woonplaats.lower()]
            if len(kandidaat) != 1:
                fouten.append(f"lijst {nr}: {g.naam} ({'niet gevonden' if not kandidaat else 'niet eenduidig'})")
                continue
            gekozen.append((nr, kandidaat[0]))
    if fouten:
        raise RegisterFout("De gekozen kandidaten uit de 520 zijn niet allemaal terug te vinden in de kandidatenlijsten: "
                           + "; ".join(fouten) + ".")
    u.gekozen = gekozen
    u.voorkeur = {gk for (nr, lijst) in u.per_lijst.items() if nr not in overslaan
                  for gk, g in zip([x for x in gekozen if x[0] == nr], lijst) if g.voorkeur}


def pas_zetels_aan(con, pid: int, zetels: int, toelichting: str, gebruiker_id: int) -> list:
    """Het centraal stembureau stelt het aantal te verdelen zetels vast als de 110a een ander aantal noemt dan de 520
    verdeelt. Kiesdeler, voorkeurdrempel en rangschikking worden opnieuw berekend; de zetels per lijst blijven die van
    de 520. Komt in het logboek."""
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    if p is None:
        raise RegisterFout("Onbekende zittingsperiode.")
    if zetels < 1:
        raise RegisterFout("Vul een aantal zetels in.")
    if not toelichting.strip():
        raise RegisterFout("Vul een toelichting in (bijvoorbeeld: de 110a telt de geborgde zetels mee; besluit CSB van ...).")
    rij520 = con.execute("SELECT inhoud FROM bestand WHERE periode_id=? AND soort='520' ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
    u520 = eml.lees_520(rij520["inhoud"]) if rij520 else None
    if u520 is not None and not u520.oud_formaat:
        soort230 = con.execute("SELECT MAX(soort) FROM bestand WHERE periode_id=? AND soort IN ('230c','230b')", (pid,)).fetchone()[0]
        k230 = None
        for r in con.execute("SELECT inhoud FROM bestand WHERE periode_id=? AND soort=? ORDER BY id", (pid, soort230)):
            k = eml.lees_230(r["inhoud"])
            k230 = eml.voeg_230_samen(k230, k) if k230 is not None else k
        groep_nrs = {r["nr"] for r in con.execute("SELECT DISTINCT nr FROM lijst WHERE periode_id=? AND groep=1", (pid,))}
        koppel_520(u520, k230, overslaan=groep_nrs)
    oud = p["zetels"]
    with db.transactie(con):
        con.execute("UPDATE periode SET zetels=? WHERE id=?", (zetels, pid))
        meldingen = bereken_rangschikking(con, pid, u520)
        if u520 is not None:
            meldingen += verdeel_lijstengroepen(con, pid, dict(u520.zetels), u520)
        db.log(con, gebruiker_id, pid, "aantal te verdelen zetels aangepast",
               {"was": oud, "wordt": zetels, "toelichting": toelichting.strip()})
    return meldingen


def controleer_opgeslagen_520(con, pid) -> list[str]:
    """Vóór 1.15.0 las de app CandidateIdentifier Id in de 520 als nummer op de lijst. Bij een 520 van Abacus of
    OSV2020 is dat de volgorde van verkiezing. Vergelijkt de opgeslagen 520 opnieuw met de gekozen kandidaten."""
    rij520 = con.execute("SELECT inhoud FROM bestand WHERE periode_id=? AND soort='520' ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
    # Alle kandidatenlijsten van de soort die is ingelezen (230c gaat voor 230b): bij meer kieskringen is er een 230b per
    # kieskring, en een lijst die alleen in een paar kieskringen meedoet staat niet in elk bestand.
    soort230 = con.execute("SELECT MAX(soort) FROM bestand WHERE periode_id=? AND soort IN ('230c','230b')", (pid,)).fetchone()[0]
    rijen230 = con.execute("SELECT inhoud FROM bestand WHERE periode_id=? AND soort=? ORDER BY id", (pid, soort230)).fetchall()
    if rij520 is None or not rijen230:
        return []
    try:
        u = eml.lees_520(rij520["inhoud"])
        if u.oud_formaat:
            return []
        groep_nrs = {r["nr"] for r in con.execute("SELECT DISTINCT nr FROM lijst WHERE periode_id=? AND groep=1", (pid,))}
        k230 = None
        for r in rijen230:
            k = eml.lees_230(r["inhoud"])
            k230 = eml.voeg_230_samen(k230, k) if k230 is not None else k
        koppel_520(u, k230, overslaan=groep_nrs)
    except (eml.EMLFout, RegisterFout) as e:
        return [f"De opgeslagen 520 kon niet opnieuw worden gecontroleerd: {e}"]
    nu = {(r["nr"], r["positie"]) for r in con.execute(
        "SELECT l.nr, k.positie FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE k.periode_id=? AND k.gekozen=1 "
        "AND l.groep=0", (pid,))}
    juist = set(u.gekozen)
    if nu == juist:
        return []
    te_veel = sorted(nu - juist)
    te_weinig = sorted(juist - nu)
    return [("Volgens de 520 zijn andere kandidaten gekozen dan de app bij het inlezen vastlegde (de app las de 520 vóór "
             "versie 1.15.0 verkeerd). Ten onrechte als gekozen gemarkeerd: "
             + ", ".join(f"lijst {a} nr {b}" for a, b in te_veel) + "; gekozen volgens de 520: "
             + ", ".join(f"lijst {a} nr {b}" for a, b in te_weinig)
             + ". Controleer de benoemingen. Is er nog niets benoemd, lees de uitslag dan opnieuw in.")]


def bereken_rangschikking(con, pid, u520: eml.Uitslag | None = None) -> list:
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    lijsten = con.execute("SELECT * FROM lijst WHERE periode_id=? ORDER BY nr", (pid,)).fetchall()
    totaal = sum(l["stemmen"] or 0 for l in lijsten)
    kd = kiesdeler(totaal, p["zetels"])
    dr = drempel(kd, p["drempel_pct"])
    meldingen = [("info", f"Kiesdeler {float(kd):.4f}; voorkeurdrempel {p['drempel_pct']}% = {float(dr):.4f} stemmen.")]
    for l in lijsten:
        if l["groep"]:
            continue  # zie verdeel_lijstengroepen
        ks = con.execute("SELECT id, positie, stemmen FROM kandidaat WHERE lijst_id=? ORDER BY positie", (l["id"],)).fetchall()
        volgorde, mm = rangschik([k["positie"] for k in ks], {k["positie"]: k["stemmen"] or 0 for k in ks}, dr,
                                 of_gelijk(p["categorie"]))
        meldingen += [("let_op", f"Lijst {l['nr']}: {x}") for x in mm]
        z = l["zetels"] or 0
        if u520 is not None and not u520.oud_formaat:
            gekozen520 = [pos for (nr, pos) in u520.gekozen if nr == l["nr"]]  # in volgorde van verkiezing
            if sorted(volgorde[:z]) != sorted(gekozen520):
                meldingen.append(("let_op", f"Lijst {l['nr']}: de gekozen kandidaten in de 520 ({', '.join(map(str, gekozen520))}) "
                                            f"wijken af van de berekening ({', '.join(map(str, volgorde[:z]))}). "
                                            "De app gebruikt de 520; controleer dit (overleden kandidaat, loting?)."))
            elif volgorde[:z] != gekozen520:
                meldingen.append(("info", f"Lijst {l['nr']}: de volgorde van verkiezing in de 520 wijkt af van de berekening "
                                          "(loting bij gelijke stemmen?). De app gebruikt de 520."))
            voorkeur520 = {pos for (nr, pos) in getattr(u520, "voorkeur", set()) if nr == l["nr"]}
            # zoals Abacus (P 19): eerst de gekozenen in volgorde van verkiezing, dan de overige kandidaten boven de
            # voorkeurdrempel, dan de rest in lijstvolgorde
            volgorde = gekozen520 + [x for x in volgorde if x not in gekozen520]
            berekend_voorkeur = {x for x in gekozen520 if boven(next((k["stemmen"] or 0 for k in ks if k["positie"] == x), 0), dr,
                                                                 of_gelijk(p["categorie"]))}
            if voorkeur520 != berekend_voorkeur:
                meldingen.append(("info", f"Lijst {l['nr']}: welke kandidaten met voorkeurstemmen gekozen zijn, wijkt af tussen "
                                          "de 520 en de berekening. Controleer de voorkeurdrempel."))
        elif u520 is not None:
            r520 = {pos: r for (nr, pos), r in u520.rangschikking.items() if nr == l["nr"]}
            if r520 and len(r520) == len(ks):
                volgorde520 = sorted(r520, key=lambda pos: r520[pos])
                if volgorde520 != volgorde:
                    meldingen.append(("let_op", f"Lijst {l['nr']}: de rangschikking in de 520 wijkt af van de berekening. "
                                                "De app gebruikt de 520."))
                volgorde = volgorde520
            gekozen520 = sorted(pos for (nr, pos) in u520.gekozen if nr == l["nr"])
            if sorted(volgorde[:z]) != gekozen520:
                meldingen.append(("let_op", f"Lijst {l['nr']}: de gekozen kandidaten in de 520 ({', '.join(map(str, gekozen520))}) "
                                            f"wijken af van de berekening ({', '.join(map(str, sorted(volgorde[:z])))}). "
                                            "De app gebruikt de 520; controleer dit (overleden kandidaat, loting?)."))
                # gekozenen uit de 520 vooraan, rest in berekende volgorde
                volgorde = [x for x in volgorde if x in gekozen520] + [x for x in volgorde if x not in gekozen520]
        for rang, pos in enumerate(volgorde, 1):
            con.execute("UPDATE kandidaat SET rang=?, gekozen=? WHERE lijst_id=? AND positie=?",
                        (rang, 1 if rang <= z else 0, l["id"], pos))
    return meldingen


def of_gelijk(categorie: str) -> bool:
    """Eerste Kamer: voorkeurstemmen tellen bij een aantal groter dan *of gelijk aan* de kiesdeler (U 15, derde lid)."""
    return categorie == "EK"


def drempel_periode(con, pid) -> Fraction:
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    totaal = con.execute("SELECT COALESCE(SUM(stemmen), 0) FROM lijst WHERE periode_id=?", (pid,)).fetchone()[0]
    return drempel(kiesdeler(totaal, p["zetels"]), p["drempel_pct"])


def kieskring_namen(p) -> dict:
    try:
        return {str(nr): naam for nr, naam in json.loads(p["kieskringen"] or "[]")}
    except (ValueError, TypeError):
        return {}


def lijst_label(l, kk_namen: dict | None = None) -> str:
    """'lijst 17 (JA21)', bij een lijstengroep met de kieskring(en): 'lijst 17 (JA21), kieskring 2 Tilburg'."""
    t = f"lijst {l['nr']} ({l['naam'] or 'blanco'})"
    if "groep" in l.keys() and l["groep"]:
        kks = [x for x in (l["kieskringen"] or "").split(",") if x]
        namen = kk_namen or {}
        t += (", kieskring " if len(kks) == 1 else ", kieskringen ") + ", ".join(
            f"{x} {namen[x]}" if namen.get(x) else x for x in kks)
    return t


GETOETST_LIJSTENGROEPEN = (
    "Lijstengroepen: de verdeling van de zetels binnen een groep en de rangschikking per lijst (P 12 – P 19) zijn getoetst aan "
    "het proces-verbaal P 22 van PS2023 Noord-Brabant en kwamen volledig overeen.")
EXPERIMENTEEL_LIJSTENGROEPEN = (
    "Opvolging binnen een lijstengroep (artikel W 1, derde tot en met vijfde lid) is nog experimenteel: de app kiest de "
    "opvolger volgens haar eigen uitleg van de Kieswet. Controleer het voorstel voordat u benoemt.")


def verdeel_lijstengroepen(con, pid, zetels_per_lijst: dict, u520: eml.Uitslag | None = None) -> list:
    """Verdeelt de zetels van elke lijstengroep over de lijsten van de groep en wijst de gekozenen aan (P 12 – P 19).
    De 520 noemt bij een lijstengroep alleen namen per groep; die worden vergeleken met de berekening."""
    from . import lijstengroep as lg
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    kk_namen = kieskring_namen(p)
    dr = drempel_periode(con, pid)
    meldingen = []
    nrs = [r["nr"] for r in con.execute("SELECT DISTINCT nr FROM lijst WHERE periode_id=? AND groep=1 ORDER BY nr", (pid,))]
    for nr in nrs:
        rijen = con.execute("SELECT * FROM lijst WHERE periode_id=? AND nr=? AND groep=1", (pid, nr)).fetchall()
        lijsten, kand = [], {}
        for l in rijen:
            ks = con.execute("SELECT * FROM kandidaat WHERE lijst_id=? ORDER BY positie", (l["id"],)).fetchall()
            kand[l["id"]] = {k["positie"]: k for k in ks}
            kk = min((int(x) for x in (l["kieskringen"] or "").split(",") if x.isdigit()), default=0)
            lijsten.append(lg.Lijst(l["id"], kk, l["stemmen"] or 0,
                                    [lg.Kand(k["positie"], k["persoon"] or f"id{k['id']}", k["stemmen"] or 0) for k in ks],
                                    lijst_label(l, kk_namen)))
        G = int(zetels_per_lijst.get(nr, 0) or 0)
        r = lg.verdeel(G, lijsten, dr, of_gelijk(p["categorie"]))
        meldingen.append(("info", f"Lijstengroep {nr} ({rijen[0]['naam'] or 'blanco'}): {G} zetels, groepskiesdeler "
                                  f"{float(r.groepskiesdeler):.4f}. " + "; ".join(
            f"{next(x.naam for x in lijsten if x.sleutel == q['sleutel'])}: {q['stemcijfer']} stemmen, {q['volle']} volle zetel(s)"
            + (f" + {q['rest']} restzetel" if q["rest"] else "") for q in r.p12) + " (P 12)."))
        meldingen += [(niveau, f"Lijstengroep {nr}: {t}") for niveau, t in r.meldingen]
        if r.p18:
            naam_van = {}
            for _lid, per_pos in kand.items():
                for k in per_pos.values():
                    naam_van.setdefault(k["persoon"] or f"id{k['id']}", _naam(k))
            label = {x.sleutel: x.naam for x in lijsten}
            meldingen.append(("info", f"Lijstengroep {nr}: P 18 – {len(r.p18)} kandida{'at stond' if len(r.p18) == 1 else 'ten stonden'} "
                                      "op meer lijsten van de groep op een plaats die op lijstvolgorde gekozen werd, en tel"
                                      f"{'t' if len(r.p18) == 1 else 'len'} op de lijst met de meeste stemmen; op de andere lijst "
                                      "schoof de volgende kandidaat door: "
                                      + "; ".join(f"{naam_van.get(p, p)} op {label[best].split('), ', 1)[-1]}" for p, best, _ in r.p18)
                                      + "."))
        for l in rijen:
            lid = l["id"]
            con.execute("UPDATE lijst SET zetels=? WHERE id=?", (r.zetels.get(lid, 0), lid))
            gekozen = {pos for pos, _ in r.gekozen[lid]}
            for rang, pos in enumerate(r.rangschikking[lid], 1):
                k = kand[lid][pos]
                con.execute("UPDATE kandidaat SET rang=?, gekozen=?, stemmen_groep=? WHERE id=?",
                            (rang, 1 if pos in gekozen else 0, r.groepsstemmen.get(k["persoon"] or f"id{k['id']}", k["stemmen"] or 0),
                             k["id"]))
        for persoon, kreeg, weg in r.onthouden:
            pos = next(pos for pos, _ in r.gekozen[kreeg] if (kand[kreeg][pos]["persoon"] or f"id{kand[kreeg][pos]['id']}") == persoon)
            con.execute("UPDATE kandidaat SET p16_onthouden_lijst_id=? WHERE id=?", (weg, kand[kreeg][pos]["id"]))
        if u520 is not None and not u520.oud_formaat and nr in u520.per_lijst:
            def zelfde(g, k):
                if g.korte_code and k["korte_code"]:
                    return g.korte_code == k["korte_code"]
                return _sleutel_naam(g.voorletters, g.tussenvoegsel, g.achternaam) == \
                    _sleutel_naam(k["voorletters"], k["tussenvoegsel"], k["achternaam"])
            berekend = [(kand[lid][pos], lid) for lid, gk in r.gekozen.items() for pos, _ in gk]
            alleen_520 = [g for g in u520.per_lijst[nr] if not any(zelfde(g, k) for k, _ in berekend)]
            alleen_app = [(k, lid) for k, lid in berekend if not any(zelfde(g, k) for g in u520.per_lijst[nr])]
            if alleen_520 or alleen_app:
                meldingen.append(("let_op", f"Lijstengroep {nr}: de 520 noemt andere gekozenen dan de berekening per lijst. "
                                            "Volgens de berekening gekozen: "
                                            + ", ".join(f"{_naam(k)} ({next(x.naam for x in lijsten if x.sleutel == lid)})"
                                                        for k, lid in alleen_app)
                                            + f"; volgens de 520: {', '.join(g.naam for g in alleen_520)}. De app gebruikt de berekening, omdat de 520 "
                                            "niet zegt op welke lijst van de groep iemand gekozen is. Controleer dit aan de hand "
                                            "van het proces-verbaal (model P 22-1)."))
        if sum(r.zetels.values()) != G:
            meldingen.append(("let_op", f"Lijstengroep {nr}: de verdeling over de lijsten komt uit op {sum(r.zetels.values())} "
                                        f"zetels in plaats van {G}."))
    return meldingen


# ------------------------------------------------------------------ adressen

def huidig_adres(con, kandidaat_id: int, op_datum: str | None = None):
    q = "SELECT * FROM adres WHERE kandidaat_id=?"
    args = [kandidaat_id]
    if op_datum:
        q += " AND ingangsdatum<=?"
        args.append(op_datum)
    return con.execute(q + " ORDER BY ingangsdatum DESC, id DESC LIMIT 1", args).fetchone()


def adres_regels(a) -> list[str]:
    """Adresblok voor de envelop, zonder naam van de kandidaat."""
    if a is None:
        return []
    out = json.loads(a["regels"] or "[]")
    pcp = " ".join(x for x in (a["postcode"], a["plaats"]) if x)
    if pcp:
        out.append(pcp)
    if a["land"] and a["land"].upper() not in ("NL", "NLD"):
        out.append(LANDEN.get(a["land"].upper(), a["land"]).upper())
    return out


LANDEN = {"BE": "België", "DE": "Duitsland", "GB": "Verenigd Koninkrijk", "FR": "Frankrijk", "ES": "Spanje",
          "US": "Verenigde Staten", "LU": "Luxemburg", "IT": "Italië", "PT": "Portugal", "CH": "Zwitserland"}


# ------------------------------------------------------------------ benoemingen

def termijn_voor(vacature_na_eerste_vergadering: bool, tijdelijk: bool = False) -> int:
    """V 2: 10 dagen, of 28 bij een plaats die na de eerste samenkomst openviel.
    X 12, eerste lid: een tijdelijke vervanger heeft altijd 10 dagen."""
    if tijdelijk:
        return TERMIJN_UITSLAG
    return TERMIJN_VACATURE_NA_EERSTE_VERGADERING if vacature_na_eerste_vergadering else TERMIJN_UITSLAG


def benoem_na_uitslag(con, pid: int, datum: str, gebruiker_id: int) -> list[int]:
    with db.transactie(con):
        if con.execute("SELECT 1 FROM benoeming WHERE periode_id=? AND soort='uitslag'", (pid,)).fetchone():
            raise RegisterFout("De benoemingen na de uitslag zijn al vastgelegd.")
        ids = []
        for k in con.execute("SELECT k.id FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE k.periode_id=? AND k.gekozen=1"
                             " ORDER BY l.nr, k.rang", (pid,)):
            ids.append(_nieuwe_benoeming(con, pid, k["id"], "uitslag", None, datum, TERMIJN_UITSLAG, [], gebruiker_id))
        con.execute("UPDATE periode SET uitslag_datum=? WHERE id=?", (datum, pid))
        db.log(con, gebruiker_id, pid, "benoemingen na de uitslag", {"datum": datum, "aantal": len(ids)})
    return ids


def _nieuwe_benoeming(con, pid, kid, soort, vacature_id, datum, termijn, uitgesloten, gebruiker_id):
    bid = con.execute(
        "INSERT INTO benoeming (periode_id, kandidaat_id, soort, vacature_id, datum, termijn_dagen, uiterste_datum, uitgesloten, door, op)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (pid, kid, soort, vacature_id, datum, termijn, termijnen.einde(datum, termijn, con)[0],
         json.dumps(uitgesloten, ensure_ascii=False), gebruiker_id, db.nu())).lastrowid
    # Een zittende tijdelijke vervanger die in een vaste plaats wordt benoemd, blijft lid tot hij daar is toegelaten.
    con.execute("UPDATE kandidaat SET status='benoemd' WHERE id=? AND status<>'lid'", (kid,))
    return bid


def _vacature_van(con, benoeming):
    return con.execute("SELECT * FROM vacature WHERE id=?", (benoeming["vacature_id"],)).fetchone() if benoeming["vacature_id"] else None


def registreer_besluit_benoemde(con, benoeming_id: int, uitkomst: str, datum: str, gebruiker_id: int, toelichting=""):
    """uitkomst: aangenomen, niet_aangenomen, toegelaten, niet_toegelaten."""
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (benoeming_id,)).fetchone()
    if b is None:
        raise RegisterFout("Benoeming niet gevonden.")
    toegestaan = {"open": {"aangenomen", "niet_aangenomen", "geacht_niet_aangenomen"},
                  "aangenomen": {"toegelaten", "niet_toegelaten", "niet_aangenomen"}}
    if uitkomst not in toegestaan.get(b["status"], set()):
        raise RegisterFout(f"Deze stap kan niet bij een benoeming met status '{b['status']}'.")
    reden = uitkomst
    if uitkomst == "geacht_niet_aangenomen":  # Model W 1-1, tekstblok 1b; als benoeming gewoon 'niet aangenomen'
        uitkomst = "niet_aangenomen"
    v = _vacature_van(con, b)
    tijdelijk = v is not None and v["soort"] == "tijdelijk"
    with db.transactie(con):
        con.execute("UPDATE benoeming SET status=?, status_datum=? WHERE id=?", (uitkomst, datum, benoeming_id))
        k = con.execute("SELECT * FROM kandidaat WHERE id=?", (b["kandidaat_id"],)).fetchone()
        zittende_vervanger = k["status"] == "lid" and k["vervanger_van"] is not None
        if uitkomst == "toegelaten":
            if tijdelijk:
                con.execute("UPDATE kandidaat SET status='lid', vervanger_van=? WHERE id=?", (v["tijdelijk_id"], k["id"]))
            else:
                if zittende_vervanger:
                    _einde_vervanger(con, k, datum, "is in een vaste plaats benoemd", gebruiker_id)
                con.execute("UPDATE kandidaat SET status='lid', vervanger_van=NULL WHERE id=?", (k["id"],))
                if v is not None:
                    _einde_lid_tot_opvolger(con, v, datum, gebruiker_id, f"opvolger {_naam(k)} toegelaten")
            if k["onverenigbaar"]:
                # De raad heeft toegelaten, dus heeft vastgesteld dat de functie is neergelegd (V 4, eerste lid).
                con.execute("UPDATE kandidaat SET onverenigbaar='', onverenigbaar_toelichting='' WHERE id=?", (k["id"],))
                db.log(con, gebruiker_id, b["periode_id"], "onverenigbare functie vervallen bij toelating",
                       {"kandidaat": _naam(k), "functie": onverenigbaar(k)})
        elif uitkomst in ("niet_aangenomen", "niet_toegelaten"):
            if not zittende_vervanger:
                con.execute("UPDATE kandidaat SET status=? WHERE id=?", (uitkomst, k["id"]))
            if tijdelijk:
                if v["einddatum"] > datum:
                    _nieuwe_vacature(con, b["periode_id"], k, reden, datum, gebruiker_id, toelichting,
                                     soort="tijdelijk", tijdelijk_id=v["tijdelijk_id"], einddatum=v["einddatum"],
                                     benoeming_id=benoeming_id)
            else:
                _nieuwe_vacature(con, b["periode_id"], k, reden, datum, gebruiker_id, toelichting, benoeming_id=benoeming_id)
        db.log(con, gebruiker_id, b["periode_id"], f"benoeming {uitkomst.replace('_', ' ')}",
               {"kandidaat": _naam(k), "datum": datum, "tijdelijk": tijdelijk, "toelichting": toelichting})


def _einde_vervanger(con, k, datum, waarom, gebruiker_id):
    """Een zittende vervanger houdt eerder op (ontslag, overlijden, vaste plaats): nieuwe vervanger voor de rest (X 12 lid 3)."""
    t = con.execute("SELECT * FROM tijdelijk_ontslag WHERE id=?", (k["vervanger_van"],)).fetchone()
    con.execute("UPDATE kandidaat SET vervanger_van=NULL WHERE id=?", (k["id"],))
    if t is not None and t["status"] == "lopend" and t["einddatum"] > datum:
        _nieuwe_vacature(con, k["periode_id"], k, "vervanger_weg", datum, gebruiker_id, f"de vervanger {waarom}",
                         soort="tijdelijk", tijdelijk_id=t["id"], einddatum=t["einddatum"])
        return True
    return False


def registreer_besluit_bulk(con, benoeming_ids: list[int], uitkomst: str, datum: str, gebruiker_id: int):
    """Dezelfde stap voor meerdere benoemingen. Geeft (aantal gelukt, [fouten per persoon])."""
    gelukt, fouten = 0, []
    for bid in benoeming_ids:
        try:
            registreer_besluit_benoemde(con, bid, uitkomst, datum, gebruiker_id)
            gelukt += 1
        except RegisterFout as e:
            k = con.execute("SELECT k.* FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id WHERE b.id=?", (bid,)).fetchone()
            fouten.append(f"{_naam(k) if k else bid}: {e}")
    return gelukt, fouten


def ontslag_wacht_op_herleving(con, k, reden: str):
    """Het lopende tijdelijk ontslag als een ontslag (of een functie die als ontslag geldt) van dit lid pas kan ingaan op
    de dag waarop het lidmaatschap herleeft, anders None. Tijdens het tijdelijk ontslag is het geen lid (X 10); artikel
    X 2 spreekt van een lid dat ontslag neemt. Overlijden en einde lidmaatschap (X 1) gaan wel meteen in."""
    if k is None or k["status"] != "tijdelijk_ontslag" or reden not in ("ontslag",) + REDENEN_BESTUURDER:
        return None
    return con.execute("SELECT * FROM tijdelijk_ontslag WHERE kandidaat_id=? AND status='lopend' ORDER BY id DESC LIMIT 1",
                       (k["id"],)).fetchone()


def plan_ontslag_bij_herleving(con, kandidaat_id: int, reden: str, gemeld: str, gebruiker_id: int, toelichting="") -> str:
    """Legt een ontslag vast dat ingaat op de dag waarop het lidmaatschap herleeft. Geeft die dag terug. Tot dan blijft
    de vervanger; op die dag maakt verwerk_einde_vervangingen de vacature."""
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kandidaat_id,)).fetchone()
    t = ontslag_wacht_op_herleving(con, k, reden)
    if t is None:
        raise RegisterFout("Dit lid heeft geen lopend tijdelijk ontslag.")
    with db.transactie(con):
        con.execute("UPDATE tijdelijk_ontslag SET ontslag_reden=?, ontslag_toelichting=?, ontslag_gemeld=? WHERE id=?",
                    (reden, toelichting, gemeld, t["id"]))
        db.log(con, gebruiker_id, k["periode_id"], "ontslag tijdens tijdelijk ontslag, gaat in bij herleving",
               {"kandidaat": _naam(k), "reden": reden, "gemeld": gemeld, "ingang": t["einddatum"]})
    return t["einddatum"]


def registreer_vertrek(con, kandidaat_id: int, reden: str, datum: str, gebruiker_id: int, toelichting=""):
    """Een lid (ook een vervanger, of een lid met tijdelijk ontslag) houdt op lid te zijn.
    Geeft het id van de nieuwe vacature terug, of None als er geen plaats te vervullen is."""
    if reden not in ("ontslag", "overlijden", "einde_lidmaatschap") + REDENEN_BESTUURDER:
        raise RegisterFout("Onbekende reden.")
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kandidaat_id,)).fetchone()
    if k is None or k["status"] not in ("lid", "tijdelijk_ontslag"):
        raise RegisterFout("Alleen een lid kan vertrekken.")
    if k["lid_tot_opvolger"] is not None:
        # Wethouder of gedeputeerde die nog lid is tot de toelating van de opvolger: de plaats heeft al een vacature.
        if reden in REDENEN_BESTUURDER:
            raise RegisterFout("Voor dit lid is al een vacature; het blijft lid tot de toelating van de opvolger.")
        with db.transactie(con):
            con.execute("UPDATE kandidaat SET status='vertrokken', lid_tot_opvolger=NULL, overleden=? WHERE id=?",
                        (1 if reden == "overlijden" else k["overleden"], kandidaat_id))
            db.log(con, gebruiker_id, k["periode_id"], "lidmaatschap geëindigd vóór de toelating van de opvolger",
                   {"kandidaat": _naam(k), "reden": reden, "datum": datum})
        return None
    blijft = (reden in BLIJFT_LID and k["status"] == "lid" and k["vervanger_van"] is None
              and _categorie(con, k["periode_id"]) == {"wethouder": "GR", "gedeputeerde": "PS", "eilandgedeputeerde": "ER"}[reden])
    with db.transactie(con):
        if not blijft:
            con.execute("UPDATE kandidaat SET status='vertrokken', overleden=? WHERE id=?",
                        (1 if reden == "overlijden" else k["overleden"], kandidaat_id))
        if reden in REDENEN_BESTUURDER:
            con.execute("UPDATE kandidaat SET onverenigbaar=?, onverenigbaar_toelichting=? WHERE id=?",
                        (reden, f"benoemd tot {ONVERENIGBAAR[reden]}; vacature per {d(datum):%d-%m-%Y}", kandidaat_id))
        vid = None
        if k["vervanger_van"] is not None:
            t = con.execute("SELECT * FROM tijdelijk_ontslag WHERE id=?", (k["vervanger_van"],)).fetchone()
            con.execute("UPDATE kandidaat SET vervanger_van=NULL WHERE id=?", (kandidaat_id,))
            if t["status"] == "lopend" and t["einddatum"] > datum:
                vid = _nieuwe_vacature(con, k["periode_id"], k, reden, datum, gebruiker_id, toelichting,
                                       soort="tijdelijk", tijdelijk_id=t["id"], einddatum=t["einddatum"])
        else:
            vid = _nieuwe_vacature(con, k["periode_id"], k, reden, datum, gebruiker_id, toelichting)
        if blijft:
            con.execute("UPDATE kandidaat SET lid_tot_opvolger=?, onverenigbaar_toelichting=? WHERE id=?",
                        (vid, f"benoemd tot {ONVERENIGBAAR[reden]}; blijft lid tot de toelating van de opvolger "
                              f"({BLIJFT_LID[reden]})", kandidaat_id))
        db.log(con, gebruiker_id, k["periode_id"], "vacature",
               {"kandidaat": _naam(k), "reden": reden, "datum": datum, "was_vervanger": k["vervanger_van"] is not None,
                "had_tijdelijk_ontslag": k["status"] == "tijdelijk_ontslag", "blijft_lid_tot_opvolger": blijft})
    return vid


def _categorie(con, pid) -> str:
    r = con.execute("SELECT categorie FROM periode WHERE id=?", (pid,)).fetchone()
    return r["categorie"] if r else ""


def _einde_lid_tot_opvolger(con, v, datum, gebruiker_id, waarom):
    """De plaats van vacature v is vervuld (opvolger toegelaten) of blijft onbezet (geen opvolger): een wethouder of
    gedeputeerde die tot dan lid bleef, is nu geen lid meer."""
    sleutel = plaats_sleutel(con, v)
    if sleutel[0] != "vacature":
        return
    for k in con.execute("SELECT * FROM kandidaat WHERE lid_tot_opvolger=?", (sleutel[1],)).fetchall():
        con.execute("UPDATE kandidaat SET status=CASE WHEN status='lid' THEN 'vertrokken' ELSE status END, "
                    "lid_tot_opvolger=NULL WHERE id=?", (k["id"],))
        db.log(con, gebruiker_id, k["periode_id"], "lidmaatschap geëindigd", {"kandidaat": _naam(k), "datum": datum,
                                                                               "waarom": waarom})


def _nieuwe_vacature(con, pid, k, reden, datum, gebruiker_id, toelichting="", soort="vast", tijdelijk_id=None, einddatum="",
                     benoeming_id=None):
    p = con.execute("SELECT eerste_vergadering FROM periode WHERE id=?", (pid,)).fetchone()
    na = 1 if p["eerste_vergadering"] and datum > p["eerste_vergadering"] else 0
    return con.execute(
        "INSERT INTO vacature (periode_id, lijst_id, kandidaat_id, reden, datum, na_eerste_vergadering, toelichting, door, op,"
        " soort, tijdelijk_id, einddatum, benoeming_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, k["lijst_id"], k["id"], reden, datum, na, toelichting, gebruiker_id, db.nu(), soort, tijdelijk_id, einddatum,
         benoeming_id)).lastrowid


def _naam(k) -> str:
    return " ".join(x for x in (k["voorletters"], k["tussenvoegsel"], k["achternaam"]) if x)


def _plaats_van_benoeming(con, b):
    if b["vacature_id"] is None:
        return ("uitslag", b["id"])
    v = con.execute("SELECT * FROM vacature WHERE id=?", (b["vacature_id"],)).fetchone()
    return plaats_sleutel(con, v) if v is not None else ("uitslag", b["id"])


def plaats_sleutel(con, v, _diepte: int = 0):
    """Identiteit van de plaats (zetel) die een vacature vervult. Een vacature door niet aannemen of niet toelaten
    vervult dezelfde plaats als de benoeming die niet doorging; anders begint de vacature een eigen plaats."""
    if v["reden"] not in ("niet_aangenomen", "geacht_niet_aangenomen", "niet_toegelaten") or _diepte > 50:
        return ("vacature", v["id"])
    b = None
    if v["benoeming_id"]:
        b = con.execute("SELECT * FROM benoeming WHERE id=?", (v["benoeming_id"],)).fetchone()
    if b is None:  # vacatures van vóór 1.13.0: de laatste afgewezen benoeming van deze kandidaat vóór de vacature
        b = con.execute("SELECT * FROM benoeming WHERE kandidaat_id=? AND status IN ('niet_aangenomen','niet_toegelaten') "
                        "AND (status_datum IS NULL OR status_datum <= ?) ORDER BY id DESC LIMIT 1",
                        (v["kandidaat_id"], v["datum"])).fetchone()
    if b is None:
        return ("vacature", v["id"])
    if b["vacature_id"] is None:
        return ("uitslag", b["id"])
    ouder = con.execute("SELECT * FROM vacature WHERE id=?", (b["vacature_id"],)).fetchone()
    return plaats_sleutel(con, ouder, _diepte + 1) if ouder is not None else ("uitslag", b["id"])


def zelfde_persoon(con, k) -> list:
    """Dezelfde persoon op andere lijsten van een lijstengroep (andere rijen in kandidaat)."""
    if not k["persoon"]:
        return []
    return con.execute("SELECT k.* FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE k.periode_id=? AND k.persoon=? "
                       "AND k.id<>? AND l.groep=1", (k["periode_id"], k["persoon"], k["id"])).fetchall()


def uitsluitingsreden(con, k, vacature=None) -> str | None:
    """Reden waarom een kandidaat volgens W 2 buiten beschouwing blijft, of None. Bij een lijstengroep telt ook wat
    dezelfde persoon op een andere lijst van de groep is (lid, benoemd, verklaring, ...)."""
    r = _uitsluitingsreden_rij(con, k, vacature)
    if r is not None:
        return r
    for ander in zelfde_persoon(con, k):
        r = _uitsluitingsreden_rij(con, ander, vacature)
        if r is None and ander["gekozen"] and ander["status"] == "kandidaat":
            r = "is gekozen en wordt na de uitslag benoemd"
        if r is not None:
            l = con.execute("SELECT * FROM lijst WHERE id=?", (ander["lijst_id"],)).fetchone()
            p = con.execute("SELECT kieskringen FROM periode WHERE id=?", (ander["periode_id"],)).fetchone()
            return f"{r} (op {lijst_label(l, kieskring_namen(p))})"
    return None


def _uitsluitingsreden_rij(con, k, vacature=None) -> str | None:
    vast = vacature is None or vacature["soort"] == "vast"
    if k["overleden"]:
        return "is overleden (W 2, eerste lid, onder a)"
    if k["status"] == "tijdelijk_ontslag":
        return "heeft tijdelijk ontslag wegens zwangerschap en bevalling of ziekte (W 2, eerste lid, onder b)"
    # W 2, eerste lid, onder d geldt alleen voor de plaats ("de vacature") waarin de kandidaat eerder benoemd was en die
    # hij of zij niet aannam of waarvoor hij of zij niet werd toegelaten. Bij een andere plaats komt de kandidaat weer in
    # aanmerking; wie dat niet wil, dient een verklaring W 2 in (onder f).
    hier = plaats_sleutel(con, vacature) if vacature is not None else None
    for af in con.execute("SELECT * FROM benoeming WHERE kandidaat_id=? AND status IN ('niet_aangenomen','niet_toegelaten')"
                          " ORDER BY id DESC", (k["id"],)).fetchall():
        if hier is None or _plaats_van_benoeming(con, af) == hier:
            return ("heeft de benoeming in deze plaats niet aangenomen (W 2, eerste lid, onder d)"
                    if af["status"] == "niet_aangenomen" else "is in deze plaats niet als lid toegelaten (W 2, eerste lid, onder d)")
    if k["status"] == "benoemd" or con.execute(
            "SELECT 1 FROM benoeming WHERE kandidaat_id=? AND status IN ('open','aangenomen')", (k["id"],)).fetchone():
        return "is benoemd en over de toelating is nog niet beslist (W 2, eerste lid, onder e)"
    if k["status"] == "lid":
        if vast and k["vervanger_van"] is not None:
            pass  # uitzondering in W 2 onder e: een tijdelijke vervanger komt wel in aanmerking voor een vaste plaats
        else:
            return "is al lid (W 2, eerste lid, onder e)"
    if k["wil_niet"]:
        return "heeft verklaard niet in aanmerking te willen komen (W 2, eerste lid, onder f)"
    if vacature is not None and con.execute(
            "SELECT 1 FROM verklaring WHERE kandidaat_id=? AND reikwijdte='plaats' AND vacature_id=? AND ingetrokken_op IS NULL",
            (k["id"], vacature["id"])).fetchone():
        return "heeft verklaard niet in aanmerking te willen komen voor de vervulling van deze plaats (W 2, eerste lid, onder f)"
    if k["niet_benoembaar"]:
        return "is niet benoembaar (W 2, eerste lid, onder h)"
    if k["status"] == "vertrokken":
        open_vac = con.execute("SELECT 1 FROM vacature WHERE kandidaat_id=? AND status='open'", (k["id"],)).fetchone()
        if open_vac:
            return "was lid en zijn of haar plaats moet nog worden vervuld (W 2, eerste lid, onder g)"
    return None


def _eerste_beschikbare(con, lijst_id: int, v):
    """(eerste kandidaat op de lijst die in aanmerking komt of None, [(kandidaat, reden)] van hoger geplaatsten)."""
    uitgesloten = []
    for k in con.execute("SELECT * FROM kandidaat WHERE lijst_id=? ORDER BY rang", (lijst_id,)):
        if k["gekozen"] and k["status"] == "kandidaat":
            uitgesloten.append((k, "is gekozen en wordt na de uitslag benoemd"))
            continue
        r = uitsluitingsreden(con, k, v)
        if r is None:
            return k, uitgesloten
        uitgesloten.append((k, r))
    return None, uitgesloten


def _hoofd(t: str) -> str:
    return t[:1].upper() + t[1:]


def _getal(x) -> str:
    return f"{float(x):.2f}".replace(".", ",")


def _groepslijsten(con, l) -> list:
    return con.execute("SELECT * FROM lijst WHERE periode_id=? AND nr=? AND groep=1 AND id<>? ORDER BY kieskringen",
                       (l["periode_id"], l["nr"], l["id"])).fetchall()


def bijzondere_opvolging(con, v):
    """Opvolging bij een lijstengroep in afwijking van W 1, eerste lid. Geeft None of een dict met kandidaat, grond,
    toelichting en onthouden_lijst_id (de lijst waaraan de zetel wordt onthouden, voor W 1, vijfde lid).

    - W 1, derde lid: staan op een andere lijst van de groep kandidaten die op de gezamenlijke lijsten meer stemmen
      hebben dan de voorkeurdrempel en niet gekozen zijn, dan wordt van hen benoemd wie de meeste stemmen heeft.
    - W 1, tweede en vijfde lid: was de plaats vervuld door toepassing van P 16, tweede lid, of van het derde lid, dan
      gaat de plaats terug naar de lijst waaraan toen een zetel werd onthouden.
    """
    l = con.execute("SELECT * FROM lijst WHERE id=?", (v["lijst_id"],)).fetchone()
    if l is None or not l["groep"]:
        return None
    p = con.execute("SELECT * FROM periode WHERE id=?", (v["periode_id"],)).fetchone()
    kk_namen = kieskring_namen(p)
    dr = drempel_periode(con, v["periode_id"])
    andere = _groepslijsten(con, l)
    eigen_personen = {r["persoon"] for r in con.execute("SELECT persoon FROM kandidaat WHERE lijst_id=?", (l["id"],))}
    pool = {}
    for o in andere:
        for k in con.execute("SELECT * FROM kandidaat WHERE lijst_id=?", (o["id"],)):
            if k["persoon"] in eigen_personen:
                continue  # staat ook op de eigen lijst: daar volgens de rangschikking (W 1, eerste lid)
            if not boven(k["stemmen_groep"] or k["stemmen"] or 0, dr, of_gelijk(p["categorie"])):
                continue
            # "niet gekozen": wie bij de uitslag op een lijst van de groep gekozen is, valt erbuiten
            if k["gekozen"] or any(z["gekozen"] for z in zelfde_persoon(con, k)) or uitsluitingsreden(con, k, v) is not None:
                continue
            huidig = pool.get(k["persoon"])
            if huidig is None or (k["stemmen"] or 0) > (huidig["stemmen"] or 0):
                pool[k["persoon"]] = k
    if pool:
        k = sorted(pool.values(), key=lambda x: (-(x["stemmen_groep"] or 0), x["lijst_id"], x["positie"]))[0]
        gelijk = [x for x in pool.values() if x["stemmen_groep"] == k["stemmen_groep"] and x["id"] != k["id"]]
        ol = next(o for o in andere if o["id"] == k["lijst_id"])
        return {"kandidaat": k, "grond": "W 1, derde lid", "onthouden_lijst_id": l["id"],
                "toelichting": (f"{_hoofd(lijst_label(l, kk_namen))} maakt deel uit van een lijstengroep. Op {lijst_label(ol, kk_namen)} "
                                f"staat een kandidaat die niet gekozen is en op de gezamenlijke lijsten meer stemmen heeft dan de "
                                f"voorkeurdrempel ({k['stemmen_groep']} stemmen; drempel {_getal(dr)}). Volgens artikel W 1, "
                                "derde lid, wordt van zulke kandidaten benoemd wie de meeste stemmen heeft, in afwijking van "
                                "de eigen lijst." + (" Er zijn kandidaten met evenveel stemmen; ga na wat de wet dan bepaalt."
                                                    if gelijk else ""))}
    # W 1, tweede en vijfde lid
    weg = con.execute("SELECT * FROM kandidaat WHERE id=?", (v["kandidaat_id"],)).fetchone()
    if weg is None:
        return None
    b = con.execute("SELECT * FROM benoeming WHERE kandidaat_id=? AND status='toegelaten' ORDER BY id DESC LIMIT 1",
                    (weg["id"],)).fetchone()
    terug, grond = None, ""
    if b is not None and b["onthouden_lijst_id"]:
        terug, grond = b["onthouden_lijst_id"], "W 1, vijfde lid"
    elif (b is None or b["soort"] == "uitslag") and weg["p16_onthouden_lijst_id"]:
        terug, grond = weg["p16_onthouden_lijst_id"], "W 1, tweede lid"
    if terug and terug != l["id"]:
        tl = con.execute("SELECT * FROM lijst WHERE id=?", (terug,)).fetchone()
        k, _ = _eerste_beschikbare(con, terug, v)
        if k is not None:
            herkomst = "artikel P 16, tweede lid" if grond.endswith("tweede lid") else "artikel W 1, derde lid"
            return {"kandidaat": k, "grond": grond, "onthouden_lijst_id": None,
                    "toelichting": (f"Deze plaats was vervuld door toepassing van {herkomst}; daarbij werd een zetel onthouden "
                                    f"aan {lijst_label(tl, kk_namen)}. Volgens artikel {grond} wordt nu de kandidaat benoemd "
                                    "die op die lijst in aanmerking komt.")}
    return None


def zoek_opvolger(con, vacature_id: int):
    """Geeft (kandidaat of None, [(kandidaat, reden)] van hoger geplaatste uitgesloten kandidaten, melding).

    De eigen lijst (W 1, eerste lid), of bij een lijstengroep een andere lijst van de groep (W 1, tweede, derde en vijfde
    lid). Bij lijstuitputting: zie lijstuitputting() (W 3, W 4).
    """
    v = con.execute("SELECT * FROM vacature WHERE id=?", (vacature_id,)).fetchone()
    if v is None:
        raise RegisterFout("Vacature niet gevonden.")
    bijzonder = bijzondere_opvolging(con, v)
    if bijzonder is not None:
        return bijzonder["kandidaat"], [], bijzonder["toelichting"]
    k, uitgesloten = _eerste_beschikbare(con, v["lijst_id"], v)
    if k is not None:
        return k, uitgesloten, None
    return None, uitgesloten, "Op deze lijst komt niemand meer voor benoeming in aanmerking (lijstuitputting)."


# ------------------------------------------------------------------ lijstuitputting (W 3, W 4, W 5)

W4_GRENS = 19  # W 4, eerste lid: alleen bij een orgaan met minder dan negentien leden gaat de plaats naar een andere lijst


def _telt_mee(con, o) -> bool:
    """Telt een eerdere zetelovergang mee? Vast: altijd; tijdelijk: zolang de vervanging loopt."""
    v = con.execute("SELECT soort, einddatum FROM vacature WHERE id=?", (o["vacature_id"],)).fetchone()
    return v is None or v["soort"] != "tijdelijk" or (v["einddatum"] or "9999") > date.today().isoformat()


def lijstuitputting(con, vacature_id: int) -> dict:
    """Analyse bij lijstuitputting volgens W 4 (gemeenteraad met één kieskring, dus geen lijstengroep: W 3 speelt niet).

    Bij minder dan 19 zetels gaat de plaats door voortgezette toepassing van de restzetelverdeling (P 10, P 8) naar een
    andere lijst: eerst de grootste overschotten (lijsten met ten minste 75% van de kiesdeler die nog geen restzetel op
    overschot kregen), daarna de grootste gemiddelden (P 7). Bij een gelijke stand beslist het lot (W 5).
    Bij 19 of meer zetels, of als geen lijst meer een kandidaat heeft: geen opvolger (W 4, tweede lid).
    De uitkomst is een voorstel; het centraal stembureau beslist.
    """
    v = con.execute("SELECT * FROM vacature WHERE id=?", (vacature_id,)).fetchone()
    p = con.execute("SELECT * FROM periode WHERE id=?", (v["periode_id"],)).fetchone()
    lijsten = con.execute("SELECT * FROM lijst WHERE periode_id=? ORDER BY nr", (p["id"],)).fetchall()
    besluit = con.execute("SELECT * FROM zetel_overgang WHERE vacature_id=?", (vacature_id,)).fetchone()
    uit = {"vacature": v, "periode": p, "zetels": p["zetels"], "besluit": besluit, "rijen": [], "stap": "",
           "winnaar": None, "gelijk": [], "methode": "", "toelichting": "", "kiesdeler": None}
    eigen, _ = _eerste_beschikbare(con, v["lijst_id"], v)
    if eigen is not None:
        uit["methode"] = "eigen_lijst"
        return uit
    overgangen = [o for o in con.execute("SELECT * FROM zetel_overgang WHERE periode_id=? AND naar_lijst_id IS NOT NULL "
                                         "AND vacature_id<>?", (p["id"], vacature_id)) if _telt_mee(con, o)]
    eigen_lijst = con.execute("SELECT * FROM lijst WHERE id=?", (v["lijst_id"],)).fetchone()
    if eigen_lijst["groep"]:
        w3 = _w3(con, v, eigen_lijst, overgangen, uit)
        if w3:
            return uit
    if p["zetels"] >= W4_GRENS:
        uit["methode"] = "w4_lid2"
        uit["toelichting"] = (f"{p['zetels']} zetels: artikel W 4, eerste lid, geldt alleen voor een orgaan met minder dan "
                              "negentien leden. De plaats gaat niet over op een andere lijst; het centraal stembureau beslist "
                              "dat geen opvolger kan worden benoemd (artikel W 4, tweede lid).")
        return uit
    totaal = sum(l["stemmen"] or 0 for l in lijsten)
    if not totaal or any(l["stemmen"] is None for l in lijsten) or not p["zetels"]:
        uit["methode"] = "handmatig"
        uit["toelichting"] = "De stemcijfers ontbreken, zodat de app de lijst niet kan berekenen. Kies de lijst zelf."
    kd = Fraction(totaal, p["zetels"]) if totaal and p["zetels"] else None
    uit["kiesdeler"] = kd
    for l in lijsten:
        st = l["stemmen"] or 0
        nu = (l["zetels"] or 0) + sum(1 for o in overgangen if o["naar_lijst_id"] == l["id"]) \
            - sum(1 for o in overgangen if o["van_lijst_id"] == l["id"])
        volle = int(st // kd) if kd else 0
        overschot = Fraction(st) - volle * kd if kd else Fraction(0)
        drempel = bool(kd) and st >= Fraction(3, 4) * kd
        rest_overschot = ((l["zetels"] or 0) > volle and drempel) or any(
            o["naar_lijst_id"] == l["id"] and o["stap"] == "overschot" for o in overgangen)
        k, _ = _eerste_beschikbare(con, l["id"], v) if l["id"] != v["lijst_id"] else (None, [])
        uit["rijen"].append({"lijst": l, "stemmen": st, "zetels_nu": nu, "volle": volle, "overschot": overschot,
                             "drempel": drempel, "rest_overschot": rest_overschot,
                             "gemiddelde": Fraction(st, nu + 1) if st else Fraction(0), "kandidaat": k,
                             "uitgeput": l["id"] == v["lijst_id"]})
    if uit["methode"] == "handmatig":
        return uit
    kandidaten = [r for r in uit["rijen"] if not r["uitgeput"] and r["kandidaat"] is not None]
    if not kandidaten:
        uit["methode"] = "w4_lid2"
        uit["toelichting"] = ("Op geen van de lijsten komt nog een kandidaat voor benoeming in aanmerking. Het centraal "
                              "stembureau beslist dat geen opvolger kan worden benoemd (artikel W 4, tweede lid).")
        return uit
    uit["methode"] = "w4_lid1"
    ronde1 = [r for r in kandidaten if r["drempel"] and not r["rest_overschot"]]
    if ronde1:
        uit["stap"], sleutel = "overschot", "overschot"
        pool = ronde1
    else:
        uit["stap"], sleutel = "gemiddelde", "gemiddelde"
        pool = kandidaten
    pool = sorted(pool, key=lambda r: r[sleutel], reverse=True)
    for i, r in enumerate(sorted(kandidaten, key=lambda r: r[sleutel], reverse=True)):
        r["volgorde"] = i + 1
    hoogste = pool[0][sleutel]
    gelijk = [r for r in pool if r[sleutel] == hoogste]
    if len(gelijk) > 1:
        uit["gelijk"] = gelijk
    else:
        uit["winnaar"] = pool[0]
    for r in uit["rijen"]:
        r["in_aanmerking"] = r in pool
    uit["toelichting"] = (
        f"{p['zetels']} zetels: de plaats gaat volgens artikel W 4, eerste lid, en artikel P 10 van de Kieswet over op een "
        "andere lijst, door voortgezette toepassing van de restzetelverdeling. "
        + ("Eerst komen de lijsten in aanmerking met een stemcijfer van ten minste 75% van de kiesdeler die nog geen restzetel "
           "op grond van het grootste overschot kregen (artikel P 8); het grootste overschot geeft de doorslag."
           if uit["stap"] == "overschot" else
           "Alle lijsten met een overschot-restzetel zijn al aan de beurt geweest; nu geeft het grootste gemiddelde aantal "
           "stemmen per zetel de doorslag (artikel P 8, derde lid, en P 7).")
        + (" Er is een gelijke stand: het lot beslist in een openbare zitting van het centraal stembureau (artikel W 5)."
           if uit["gelijk"] else ""))
    return uit


def _w3(con, v, eigen, overgangen, uit) -> bool:
    """W 3: de lijst maakt deel uit van een lijstengroep. De zetel gaat door voortgezette toepassing van P 12 (via P 13)
    over op een andere lijst van de groep: de lijsten die bij P 12 nog geen restzetel kregen, op volgorde van het grootste
    overschot, daarna de overige. Eerdere overgangen binnen de groep tellen als restzetel. Geeft False als geen andere
    lijst van de groep nog een kandidaat heeft (dan W 4)."""
    groep = [eigen] + _groepslijsten(con, eigen)
    totaal = sum(l["stemmen"] or 0 for l in groep)
    G = sum(l["zetels"] or 0 for l in groep)
    if not totaal or not G:
        return False
    gkd = Fraction(totaal, G)
    rijen = []
    for l in groep:
        st = l["stemmen"] or 0
        volle = int(Fraction(st) // gkd)
        rest = max((l["zetels"] or 0) - volle, 0) + sum(1 for o in overgangen if o["naar_lijst_id"] == l["id"] and o["stap"] == "w3")
        nu = (l["zetels"] or 0) + sum(1 for o in overgangen if o["naar_lijst_id"] == l["id"]) \
            - sum(1 for o in overgangen if o["van_lijst_id"] == l["id"])
        k, _ = _eerste_beschikbare(con, l["id"], v) if l["id"] != eigen["id"] else (None, [])
        rijen.append({"lijst": l, "stemmen": st, "zetels_nu": nu, "volle": volle, "overschot": Fraction(st) - volle * gkd,
                      "rest_overschot": rest > 0, "rest": rest, "gemiddelde": Fraction(0), "drempel": True,
                      "kandidaat": k, "uitgeput": l["id"] == eigen["id"]})
    kandidaten = [r for r in rijen if not r["uitgeput"] and r["kandidaat"] is not None]
    if not kandidaten:
        return False
    volgorde = sorted(kandidaten, key=lambda r: (r["rest"], -r["overschot"]))
    for i, r in enumerate(volgorde):
        r["volgorde"] = i + 1
    for r in rijen:
        r["in_aanmerking"] = r in kandidaten
    eerste = volgorde[0]
    gelijk = [r for r in volgorde if (r["rest"], r["overschot"]) == (eerste["rest"], eerste["overschot"])]
    kk_namen = kieskring_namen(uit["periode"])
    uit.update({"methode": "w3", "stap": "w3", "rijen": rijen, "kiesdeler": gkd, "groepskiesdeler": gkd,
                "winnaar": None if len(gelijk) > 1 else eerste, "gelijk": gelijk if len(gelijk) > 1 else [],
                "toelichting": (f"{_hoofd(lijst_label(eigen, kk_namen))} maakt deel uit van een lijstengroep. Volgens artikel W 3 gaat "
                                "de zetel door toepassing van artikel P 13 over op een andere lijst van de groep: door "
                                "voortgezette toepassing van artikel P 12 gaat hij naar de lijst met het grootste overschot "
                                "die nog geen restzetel kreeg (groepskiesdeler "
                                f"{_getal(gkd)}). Daar wordt de kandidaat benoemd die volgens artikel P 19 in aanmerking komt."
                                + (" Er is een gelijke stand: het lot beslist (artikel W 5)." if len(gelijk) > 1 else ""))})
    return True


def _lijst_naam(l) -> str:
    return lijst_label(l)


def leg_loting_vast(con, vacature_id: int, naar_lijst_id: int, datum: str, tijd: str, aanwezig: str, toelichting: str,
                    gebruiker_id: int):
    a = lijstuitputting(con, vacature_id)
    if not a["gelijk"]:
        raise RegisterFout("Bij deze vacature is geen loting nodig.")
    if a["besluit"] is not None:
        raise RegisterFout("Voor deze vacature is de lijst al bepaald.")
    if naar_lijst_id not in [r["lijst"]["id"] for r in a["gelijk"]]:
        raise RegisterFout("Kies een van de lijsten die gelijk stonden.")
    if not datum:
        raise RegisterFout("Vul de datum van de zitting in.")
    v = a["vacature"]
    naar = next(r for r in a["gelijk"] if r["lijst"]["id"] == naar_lijst_id)
    with db.transactie(con):
        con.execute("INSERT INTO zetel_overgang (periode_id, vacature_id, van_lijst_id, naar_lijst_id, stap, loting, loting_datum, "
                    "loting_tijd, loting_lijsten, loting_aanwezig, toelichting, door, op) VALUES (?,?,?,?,?,1,?,?,?,?,?,?,?)",
                    (v["periode_id"], vacature_id, v["lijst_id"], naar_lijst_id, a["stap"], datum, tijd,
                     json.dumps([r["lijst"]["id"] for r in a["gelijk"]]), aanwezig, toelichting, gebruiker_id, db.nu()))
        db.log(con, gebruiker_id, v["periode_id"], "loting gehouden (W 5)",
               {"lijsten": [_lijst_naam(r["lijst"]) for r in a["gelijk"]], "uitkomst": _lijst_naam(naar["lijst"]),
                "datum": datum, "tijd": tijd})


def geen_opvolger(con, vacature_id: int, datum: str, gebruiker_id: int, toelichting: str = ""):
    """Besluit W 4, tweede lid: geen opvolger. De plaats blijft onbezet."""
    a = lijstuitputting(con, vacature_id)
    v = a["vacature"]
    if v["status"] != "open":
        raise RegisterFout("Deze vacature is niet (meer) open.")
    if a["methode"] == "eigen_lijst":
        raise RegisterFout("Op de eigen lijst komt nog een kandidaat in aanmerking; benoem die.")
    if a["methode"] in ("w4_lid1", "w3"):
        raise RegisterFout("Er is nog een lijst met een kandidaat die in aanmerking komt (artikel "
                           + ("W 3" if a["methode"] == "w3" else "W 4, eerste lid") + ").")
    with db.transactie(con):
        con.execute("INSERT INTO zetel_overgang (periode_id, vacature_id, van_lijst_id, naar_lijst_id, stap, toelichting, "
                    "besluit_datum, door, op) VALUES (?,?,?,NULL,'geen',?,?,?,?)",
                    (v["periode_id"], vacature_id, v["lijst_id"], toelichting or a["toelichting"], datum, gebruiker_id, db.nu()))
        con.execute("UPDATE vacature SET status='geen_opvolger' WHERE id=?", (vacature_id,))
        _einde_lid_tot_opvolger(con, v, datum, gebruiker_id, "besluit dat geen opvolger kan worden benoemd")
        db.log(con, gebruiker_id, v["periode_id"], "besluit geen opvolger (W 4, tweede lid)", {"datum": datum})


def benoem_opvolger(con, vacature_id: int, datum: str, gebruiker_id: int, handmatig_lijst_id: int | None = None,
                    toelichting_keuze: str = "") -> int:
    v = con.execute("SELECT * FROM vacature WHERE id=?", (vacature_id,)).fetchone()
    if v is None or v["status"] != "open":
        raise RegisterFout("Deze vacature is niet (meer) open.")
    tijdelijk = v["soort"] == "tijdelijk"
    if tijdelijk and v["einddatum"] <= datum:
        raise RegisterFout("De tijdelijke vervanging is op deze datum al afgelopen; er valt niemand meer te benoemen.")
    k, uitgesloten, melding = zoek_opvolger(con, vacature_id)
    bijzonder = bijzondere_opvolging(con, v) if k is not None else None
    overgang = None
    if k is None:
        # lijstuitputting: plaats naar een andere lijst (W 4, eerste lid)
        a = lijstuitputting(con, vacature_id)
        if a["methode"] == "w4_lid2":
            raise RegisterFout("Op geen lijst komt nog een kandidaat in aanmerking voor deze plaats. Leg het besluit vast dat "
                               "geen opvolger kan worden benoemd (artikel W 4, tweede lid).")
        if a["besluit"] is not None and a["besluit"]["naar_lijst_id"]:
            naar_id = a["besluit"]["naar_lijst_id"]
        elif handmatig_lijst_id:
            naar_id = handmatig_lijst_id
        elif a["winnaar"] is not None:
            naar_id = a["winnaar"]["lijst"]["id"]
        elif a["gelijk"]:
            raise RegisterFout("De lijsten " + ", ".join(_lijst_naam(r["lijst"]) for r in a["gelijk"]) + " staan gelijk. "
                               "Leg eerst de uitkomst van de loting vast (artikel W 5).")
        else:
            raise RegisterFout(a["toelichting"] or "Kies de lijst waaraan de plaats wordt toegekend.")
        if a["methode"] == "handmatig" and not handmatig_lijst_id and a["besluit"] is None:
            raise RegisterFout("Kies de lijst waaraan de plaats wordt toegekend.")
        rij = next((r for r in a["rijen"] if r["lijst"]["id"] == naar_id), None)
        if rij is None or rij["uitgeput"]:
            raise RegisterFout("Deze lijst kan de plaats niet krijgen.")
        k, uitgesloten = _eerste_beschikbare(con, naar_id, v)
        if k is None:
            raise RegisterFout("Op die lijst komt ook geen kandidaat meer in aanmerking.")
        if handmatig_lijst_id and a["winnaar"] is not None and a["winnaar"]["lijst"]["id"] != handmatig_lijst_id \
                and not toelichting_keuze:
            raise RegisterFout("U kiest een andere lijst dan de berekening aangeeft. Geef een toelichting.")
        overgang = {"naar": naar_id, "stap": a["stap"] or "handmatig", "bestaand": a["besluit"],
                    "toelichting": toelichting_keuze or "", "berekening": {
                        "kiesdeler": str(a["kiesdeler"]) if a["kiesdeler"] else "",
                        "lijsten": [{"nr": r["lijst"]["nr"], "overschot": str(r["overschot"]), "gemiddelde": str(r["gemiddelde"]),
                                     "zetels": r["zetels_nu"]} for r in a["rijen"]]}}
    # Alle hoger geplaatste kandidaten die buiten beschouwing blijven, met hun plaats op de lijst. Het besluit laat de
    # zittende (of benoemde) leden en wie de plaats openliet standaard weg (brieven.uitgesloten_in_besluit).
    lijst_uit = [{"positie": x["positie"], "naam": _naam(x), "woonplaats": x["woonplaats_kandidatenlijst"], "reden": r,
                  "soort": ("opengevallen" if x["id"] == v["kandidaat_id"]
                            else "lid" if x["status"] in ("lid", "benoemd") or "onder e" in r else "overig")}
                 for x, r in uitgesloten]
    with db.transactie(con):
        bid = _nieuwe_benoeming(con, v["periode_id"], k["id"], "vacature", vacature_id, datum,
                                termijn_voor(bool(v["na_eerste_vergadering"]), tijdelijk), lijst_uit, gebruiker_id)
        con.execute("UPDATE vacature SET status='vervuld' WHERE id=?", (vacature_id,))
        if bijzonder is not None:
            con.execute("UPDATE benoeming SET onthouden_lijst_id=? WHERE id=?", (bijzonder["onthouden_lijst_id"], bid))
            db.log(con, gebruiker_id, v["periode_id"], f"opvolging lijstengroep ({bijzonder['grond']})",
                   {"kandidaat": _naam(k), "toelichting": bijzonder["toelichting"]})
        if overgang is not None:
            if overgang["bestaand"] is None:
                con.execute("INSERT INTO zetel_overgang (periode_id, vacature_id, van_lijst_id, naar_lijst_id, stap, berekening, "
                            "toelichting, besluit_datum, door, op) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (v["periode_id"], vacature_id, v["lijst_id"], overgang["naar"], overgang["stap"],
                             json.dumps(overgang["berekening"]), overgang["toelichting"], datum, gebruiker_id, db.nu()))
            else:
                con.execute("UPDATE zetel_overgang SET besluit_datum=?, berekening=? WHERE id=?",
                            (datum, json.dumps(overgang["berekening"]), overgang["bestaand"]["id"]))
            naar = con.execute("SELECT * FROM lijst WHERE id=?", (overgang["naar"],)).fetchone()
            db.log(con, gebruiker_id, v["periode_id"], "plaats overgegaan naar andere lijst ("
                   + ("W 3" if overgang["stap"] == "w3" else "W 4") + ")",
                   {"naar": _lijst_naam(naar), "stap": overgang["stap"], "toelichting": overgang["toelichting"]})
        db.log(con, gebruiker_id, v["periode_id"], "vervanger benoemd" if tijdelijk else "opvolger benoemd",
               {"kandidaat": _naam(k), "datum": datum})
    return bid


# ------------------------------------------------------------------ tijdelijke vervanging (X 10 – X 12)

REDENEN_TIJDELIJK = {
    # code: (omschrijving, duur in weken). Instelbaar, zodat nieuwe gronden later kunnen worden toegevoegd.
    "zwangerschap": ("zwangerschap en bevalling", 16),
    "ziekte": ("ziekte", 16),
}
MAX_TIJDELIJK_PER_PERIODE = 3


def verleen_tijdelijk_ontslag(con, kandidaat_id: int, reden: str, besluit_datum: str, ingangsdatum: str,
                              gebruiker_id: int, bevallingsdatum: str = "", toelichting: str = "") -> int:
    """Legt het tijdelijk ontslag vast dat de voorzitter van het orgaan heeft verleend (X 10, X 11),
    en maakt een tijdelijke vacature voor de vervanger (X 12). Geeft het id van die vacature terug."""
    if reden not in REDENEN_TIJDELIJK:
        raise RegisterFout("Kies de reden van het tijdelijk ontslag.")
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kandidaat_id,)).fetchone()
    if k is None or k["status"] != "lid":
        raise RegisterFout("Alleen een lid kan tijdelijk ontslag krijgen.")
    cat = con.execute("SELECT categorie FROM periode WHERE id=?", (k["periode_id"],)).fetchone()["categorie"]
    if cat == "KC":
        raise RegisterFout("Tijdelijke vervanging (artikel X 10) geldt niet voor een kiescollege.")
    if k["vervanger_van"] is not None:
        raise RegisterFout("Dit lid is zelf tijdelijk vervanger. Tijdelijk ontslag voor een vervanger zit niet in deze versie; "
                           "handel dit met de hand af.")
    eerder = con.execute("SELECT COUNT(*) FROM tijdelijk_ontslag WHERE kandidaat_id=?", (kandidaat_id,)).fetchone()[0]
    if eerder >= MAX_TIJDELIJK_PER_PERIODE:
        raise RegisterFout(f"Dit lid heeft in deze zittingsperiode al {eerder} keer tijdelijk ontslag gehad. Meer dan "
                           f"{MAX_TIJDELIJK_PER_PERIODE} keer kan niet (artikel X 10).")
    if reden == "zwangerschap":
        if not bevallingsdatum:
            raise RegisterFout("Vul de vermoedelijke bevallingsdatum in.")
        vroegst, laatst = plus_dagen(bevallingsdatum, -42), plus_dagen(bevallingsdatum, -28)
        if not (vroegst <= ingangsdatum <= laatst):
            raise RegisterFout(f"Bij zwangerschap gaat het tijdelijk ontslag in tussen zes en vier weken vóór de vermoedelijke "
                               f"bevallingsdatum: tussen {vroegst} en {laatst} (artikel X 10).")
    if ingangsdatum < besluit_datum:
        raise RegisterFout("De ingangsdatum ligt vóór de datum van het besluit van de voorzitter.")
    einddatum = plus_dagen(ingangsdatum, 7 * REDENEN_TIJDELIJK[reden][1])
    with db.transactie(con):
        tid = con.execute(
            "INSERT INTO tijdelijk_ontslag (periode_id, kandidaat_id, reden, besluit_datum, ingangsdatum, einddatum, bevallingsdatum,"
            " door, op) VALUES (?,?,?,?,?,?,?,?,?)",
            (k["periode_id"], kandidaat_id, reden, besluit_datum, ingangsdatum, einddatum, bevallingsdatum, gebruiker_id, db.nu())).lastrowid
        con.execute("UPDATE kandidaat SET status='tijdelijk_ontslag' WHERE id=?", (kandidaat_id,))
        vid = _nieuwe_vacature(con, k["periode_id"], k, "tijdelijk_ontslag", ingangsdatum, gebruiker_id, toelichting,
                               soort="tijdelijk", tijdelijk_id=tid, einddatum=einddatum)
        db.log(con, gebruiker_id, k["periode_id"], "tijdelijk ontslag",
               {"kandidaat": _naam(k), "reden": reden, "ingang": ingangsdatum, "einde": einddatum, "keer": eerder + 1})
    return vid


def verwerk_einde_vervangingen(con, pid: int, vandaag: str, gebruiker_id: int | None = None) -> list[str]:
    """Na 16 weken herleeft het lidmaatschap van rechtswege (X 10) en houdt de vervanger op lid te zijn (X 12 lid 2)."""
    meldingen = []
    later = []  # ontslagen die ingaan bij het herleven: na de transactie, via registreer_vertrek
    for t in con.execute("SELECT * FROM tijdelijk_ontslag WHERE periode_id=? AND status='lopend' AND einddatum<=?",
                         (pid, vandaag)).fetchall():
        with db.transactie(con):
            lid = con.execute("SELECT * FROM kandidaat WHERE id=?", (t["kandidaat_id"],)).fetchone()
            if lid["status"] == "tijdelijk_ontslag":
                con.execute("UPDATE kandidaat SET status='lid' WHERE id=?", (lid["id"],))
            for vv in con.execute("SELECT * FROM kandidaat WHERE vervanger_van=?", (t["id"],)).fetchall():
                con.execute("UPDATE kandidaat SET status='vertrokken', vervanger_van=NULL WHERE id=?", (vv["id"],))
                meldingen.append(f"{_naam(vv)} is met ingang van {_nl(t['einddatum'])} geen lid meer (einde tijdelijke vervanging).")
            con.execute("UPDATE vacature SET status='vervallen' WHERE tijdelijk_id=? AND status='open'", (t["id"],))
            con.execute("UPDATE tijdelijk_ontslag SET status='afgelopen' WHERE id=?", (t["id"],))
            db.log(con, gebruiker_id, pid, "einde tijdelijke vervanging (van rechtswege)",
                   {"lid": _naam(lid), "einddatum": t["einddatum"]})
            if lid["status"] == "tijdelijk_ontslag":
                if t["ontslag_reden"]:
                    later.append((lid, t))
                else:
                    meldingen.append(f"Het lidmaatschap van {_naam(lid)} is met ingang van {_nl(t['einddatum'])} herleefd.")
    for lid, t in later:
        registreer_vertrek(con, lid["id"], t["ontslag_reden"], t["einddatum"], gebruiker_id,
                           t["ontslag_toelichting"] or f"ontslag ingediend op {_nl(t['ontslag_gemeld'])}, tijdens tijdelijk ontslag")
        meldingen.append(f"Het lidmaatschap van {_naam(lid)} herleefde met ingang van {_nl(t['einddatum'])}, en daarmee ging het "
                         "ontslag in dat tijdens het tijdelijk ontslag was ingediend. De plaats is opengevallen; benoem de opvolger.")
    return meldingen


def _nl(datum: str) -> str:
    return f"{datum[8:10]}-{datum[5:7]}-{datum[0:4]}" if datum else ""


def lopende_vervangingen(con, pid: int):
    """Lopende tijdelijke ontslagen met het lid, de vervanger (als die er is) en de einddatum."""
    out = []
    for t in con.execute("SELECT * FROM tijdelijk_ontslag WHERE periode_id=? AND status='lopend' ORDER BY einddatum", (pid,)).fetchall():
        lid = con.execute("SELECT * FROM kandidaat WHERE id=?", (t["kandidaat_id"],)).fetchone()
        vv = con.execute("SELECT * FROM kandidaat WHERE vervanger_van=?", (t["id"],)).fetchone()
        bezig = con.execute("SELECT b.*, k.voorletters, k.tussenvoegsel, k.achternaam FROM benoeming b "
                            "JOIN vacature v ON v.id=b.vacature_id JOIN kandidaat k ON k.id=b.kandidaat_id "
                            "WHERE v.tijdelijk_id=? AND b.status IN ('open','aangenomen') ORDER BY b.id DESC LIMIT 1", (t["id"],)).fetchone()
        vac = con.execute("SELECT * FROM vacature WHERE tijdelijk_id=? AND status='open' ORDER BY id DESC LIMIT 1", (t["id"],)).fetchone()
        out.append({"t": t, "lid": lid, "vervanger": vv, "benoemd": bezig, "vacature": vac,
                    "reden": REDENEN_TIJDELIJK.get(t["reden"], (t["reden"],))[0]})
    return out


AMBTENAAR = {
    "PS": "ambtenaar in dienst van de provincie of werkzaam ten behoeve van de provincie",
    "AB": "ambtenaar in dienst van het waterschap of werkzaam ten behoeve van het waterschap",
    "TK": "ambtenaar met een functie die onverenigbaar is met het Kamerlidmaatschap",
    "EK": "ambtenaar met een functie die onverenigbaar is met het lidmaatschap van de Eerste Kamer",
    "EP": "ambtenaar met een functie die onverenigbaar is met het lidmaatschap van het Europees Parlement",
    "KC": "ambtenaar met een functie die onverenigbaar is met het lidmaatschap van het kiescollege",
    "ER": "ambtenaar in dienst van het openbaar lichaam of werkzaam ten behoeve van het openbaar lichaam",
}


def onverenigbaar(k, categorie: str | None = None) -> str:
    """Omschrijving van de onverenigbare functie van een kandidaat, of een lege tekst."""
    if not k["onverenigbaar"]:
        return ""
    if k["onverenigbaar"] == "anders":
        return k["onverenigbaar_toelichting"] or ONVERENIGBAAR["anders"]
    if k["onverenigbaar"] == "ambtenaar" and categorie in AMBTENAAR:
        return AMBTENAAR[categorie]
    return ONVERENIGBAAR.get(k["onverenigbaar"], k["onverenigbaar"])


# Per soort orgaan: de wet met de onverenigbare functies, de bestuurder die niet tevens lid mag zijn, het orgaan.
ORGAANWET = {
    "GR": {"wet": "Gemeentewet", "bestuurder": "wethouder", "bestuurders": "wethouders", "orgaan": "de raad",
           "lid": "raadslid", "college": "het nieuwe college", "aftreden": "artikel 42 Gemeentewet",
           "onverenigbaar_art": "artikel 13, eerste lid, Gemeentewet",
           "onverenigbaar_bron": "artikel 13, eerste lid, van de Gemeentewet",
           "tijdelijk_tot": "tot de wethouders aftreden (artikel 13, tweede lid, onder a, van de Gemeentewet)",
           "na_uitslag": ("Na de verkiezing mag een raadslid tijdelijk ook wethouder zijn: tot de wethouders aftreden bij de "
                          "benoeming van het nieuwe college (artikel 13, tweede lid, onder a, Gemeentewet)."),
           "ontslag": "Een wethouder kan met onmiddellijke ingang ontslag nemen (artikel 43, tweede lid, Gemeentewet)."},
    "PS": {"wet": "Provinciewet", "bestuurder": "gedeputeerde", "bestuurders": "gedeputeerden", "orgaan": "provinciale staten",
           "lid": "statenlid", "college": "het nieuwe college van gedeputeerde staten", "aftreden": "de Provinciewet",
           "onverenigbaar_art": "artikel 13, eerste lid, Provinciewet",
           "onverenigbaar_bron": "artikel 13, eerste lid, van de Provinciewet",
           "tijdelijk_tot": "tot de gedeputeerden aftreden (artikel 13, tweede lid, onder a, van de Provinciewet)",
           "na_uitslag": ("Na de verkiezing mag een statenlid tijdelijk ook gedeputeerde zijn: tot de gedeputeerden aftreden "
                          "bij de benoeming van het nieuwe college van gedeputeerde staten (artikel 13, tweede lid, onder a, "
                          "Provinciewet)."),
           "ontslag": "Een gedeputeerde kan ontslag nemen; dat gaat zo nodig direct in (Provinciewet)."},
    "TK": {"wet": "Grondwet", "bestuurder": "minister", "bestuurders": "ministers en staatssecretarissen",
           "orgaan": "de Tweede Kamer", "lid": "Kamerlid", "college": "het nieuwe kabinet", "aftreden": "artikel 57 Grondwet",
           "onverenigbaar_art": "artikel 57, tweede lid, Grondwet",
           "onverenigbaar_bron": "artikel 57, tweede lid, van de Grondwet",
           "tijdelijk_tot": ("zolang het ambt ter beschikking is gesteld en nog niet over het ontslag is beslist (artikel 57, "
                             "derde lid, van de Grondwet)"),
           "na_uitslag": ("Een minister of staatssecretaris die zijn of haar ambt ter beschikking heeft gesteld, mag dat ambt "
                          "na de verkiezing combineren met het Kamerlidmaatschap tot over het ontslag is beslist (artikel 57, "
                          "derde lid, Grondwet)."),
           "ontslag": "Ontslag als minister of staatssecretaris gaat bij koninklijk besluit (artikel 43 en 48 Grondwet)."},
    "EK": {"wet": "Grondwet", "bestuurder": "minister", "bestuurders": "ministers en staatssecretarissen",
           "orgaan": "de Eerste Kamer", "lid": "lid van de Eerste Kamer", "college": "het nieuwe kabinet",
           "aftreden": "artikel 57 Grondwet",
           "onverenigbaar_art": "artikel 57, tweede lid, Grondwet",
           "onverenigbaar_bron": "artikel 57, tweede lid, van de Grondwet",
           "tijdelijk_tot": ("zolang het ambt ter beschikking is gesteld en nog niet over het ontslag is beslist (artikel 57, "
                             "derde lid, van de Grondwet)"),
           "na_uitslag": ("Een minister of staatssecretaris die zijn of haar ambt ter beschikking heeft gesteld, mag dat ambt "
                          "na de verkiezing combineren met het lidmaatschap tot over het ontslag is beslist (artikel 57, "
                          "derde lid, Grondwet)."),
           "ontslag": "Ontslag als minister of staatssecretaris gaat bij koninklijk besluit (artikel 43 en 48 Grondwet)."},
    "EP": {"wet": "Wet incompatibiliteiten Staten-Generaal en Europees Parlement", "bestuurder": "minister",
           "bestuurders": "ministers en staatssecretarissen", "orgaan": "het Europees Parlement",
           "lid": "lid van het Europees Parlement", "college": "het nieuwe kabinet",
           "aftreden": "artikel 2 Wet incompatibiliteiten Staten-Generaal en Europees Parlement",
           "onverenigbaar_art": "artikel 2, eerste lid, Wet incompatibiliteiten Staten-Generaal en Europees Parlement",
           "onverenigbaar_bron": "artikel 2, eerste lid, van de Wet incompatibiliteiten Staten-Generaal en Europees Parlement",
           "tijdelijk_tot": None, "na_uitslag": None,
           "ontslag": "Ontslag als minister of staatssecretaris gaat bij koninklijk besluit (artikel 43 en 48 Grondwet)."},
    "ER": {"wet": "Wet openbare lichamen Bonaire, Sint Eustatius en Saba", "bestuurder": "eilandgedeputeerde",
           "bestuurders": "eilandgedeputeerden", "orgaan": "de eilandsraad", "lid": "lid van de eilandsraad",
           "college": "het nieuwe bestuurscollege", "aftreden": "artikel 54 van de Wet openbare lichamen Bonaire, Sint Eustatius en Saba",
           "onverenigbaar_art": "artikel 14, eerste lid, Wet openbare lichamen Bonaire, Sint Eustatius en Saba",
           "onverenigbaar_bron": "artikel 14, eerste lid, van de Wet openbare lichamen Bonaire, Sint Eustatius en Saba",
           "tijdelijk_tot": ("tot de eilandgedeputeerden aftreden (artikel 14, tweede lid, onder a, van de Wet openbare lichamen "
                             "Bonaire, Sint Eustatius en Saba)"),
           "na_uitslag": ("Na de verkiezing mag een lid van de eilandsraad tijdelijk ook eilandgedeputeerde zijn: tot de "
                          "eilandgedeputeerden aftreden (artikel 14, tweede lid, onder a, Wet openbare lichamen Bonaire, "
                          "Sint Eustatius en Saba)."),
           "ontslag": "Een eilandgedeputeerde kan ontslag nemen (Wet openbare lichamen Bonaire, Sint Eustatius en Saba)."},
    # Het kiescollege kiest alleen de leden van de Eerste Kamer; er is geen bestuurder die moet aftreden.
    "KC": {"wet": "Kieswet", "bestuurder": None, "bestuurders": None, "orgaan": "het kiescollege",
           "lid": "lid van het kiescollege", "college": None, "aftreden": "de Kieswet",
           "onverenigbaar_art": "de Kieswet en de Wet kiescollege niet-ingezetenen",
           "onverenigbaar_bron": "de Kieswet en de Wet kiescollege niet-ingezetenen",
           "tijdelijk_tot": None, "na_uitslag": None, "ontslag": ""},
    # Leden van het dagelijks bestuur komen uit het algemeen bestuur en blijven lid: er is geen bestuurder die moet aftreden.
    "AB": {"wet": "Waterschapswet", "bestuurder": None, "bestuurders": None, "orgaan": "het algemeen bestuur",
           "lid": "lid van het algemeen bestuur", "college": None, "aftreden": "artikel 14 Waterschapswet",
           "onverenigbaar_art": "artikel 31, tweede lid, Waterschapswet",
           "onverenigbaar_bron": "artikel 31, tweede lid, van de Waterschapswet",
           "tijdelijk_tot": None, "na_uitslag": None, "ontslag": ""},
}


def is_bestuurder(k, w: dict) -> bool:
    """Is de onverenigbare functie die van de bestuurder van dit orgaan (wethouder, gedeputeerde, minister)?"""
    return bool(w["bestuurder"]) and k["onverenigbaar"] == w["bestuurder"]


def orgaanwet(categorie: str) -> dict:
    return ORGAANWET.get(categorie or "GR", ORGAANWET["GR"])


def onverenigbaar_melding(k, uitslag: bool = False, categorie: str = "GR") -> str:
    """Waarschuwing bij benoemen en toelaten. Blokkeert niets. uitslag: benoeming na de verkiezingsuitslag."""
    f = onverenigbaar(k, categorie)
    if not f:
        return ""
    w = orgaanwet(categorie)
    if uitslag and is_bestuurder(k, w) and w["na_uitslag"]:
        return f"Deze kandidaat is {f}. {w['na_uitslag']}"
    tekst = (f"Deze kandidaat is {f}. Dat is onverenigbaar met het lidmaatschap van {w['orgaan']} ({w['onverenigbaar_art']}). Het is geen reden om de kandidaat over te slaan: benoemen moet wel (artikel W 2 noemt het niet). "
             f"Neemt de kandidaat de benoeming aan, dan moet hij of zij de functie neerleggen voordat {w['orgaan']} over de "
             "toelating beslist (artikel V 4, eerste lid, Kieswet).")
    if is_bestuurder(k, w):
        tekst += " " + w["ontslag"]
    return tekst


NAAMVELDEN = ("voorletters", "voornaam", "tussenvoegsel", "achternaam")


def corrigeer_naam(con, kandidaat_id: int, nieuw: dict, bron: str, gebruiker_id: int) -> int:
    """Corrigeert de naam van een kandidaat, bijvoorbeeld voorletters volgens de BRP ("F.d.C." in plaats van "F.D.C.").
    Geldt ook voor dezelfde persoon op de andere lijsten van een lijstengroep. Geeft het aantal gewijzigde kandidaten.
    Wijzigt niets aan de rangschikking: die gaat op lijst en positie."""
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kandidaat_id,)).fetchone()
    if k is None:
        raise RegisterFout("Onbekende kandidaat.")
    nieuw = {v: " ".join(str(nieuw.get(v, "")).split()) for v in NAAMVELDEN}
    if not nieuw["achternaam"] or not nieuw["voorletters"]:
        raise RegisterFout("Vul ten minste de voorletters en de achternaam in.")
    if not bron.strip():
        raise RegisterFout("Vul de bron van de correctie in (bijvoorbeeld: uittreksel BRP van 2 april).")
    oud = {v: k[v] for v in NAAMVELDEN}
    if oud == nieuw:
        raise RegisterFout("De naam is niet veranderd.")
    ids = [k["id"]]
    if k["persoon"]:
        ids = [r["id"] for r in con.execute("SELECT id FROM kandidaat WHERE periode_id=? AND persoon=?",
                                            (k["periode_id"], k["persoon"]))]
    with db.transactie(con):
        for kid in ids:
            con.execute("UPDATE kandidaat SET voorletters=?, voornaam=?, tussenvoegsel=?, achternaam=? WHERE id=?",
                        (*[nieuw[v] for v in NAAMVELDEN], kid))
            con.execute("INSERT INTO naamcorrectie (kandidaat_id, oud, nieuw, bron, gebruiker_id, aangemaakt) "
                        "VALUES (?,?,?,?,?,datetime('now'))",
                        (kid, json.dumps(oud, ensure_ascii=False), json.dumps(nieuw, ensure_ascii=False), bron.strip(),
                         gebruiker_id))
        db.log(con, gebruiker_id, k["periode_id"], "naam gecorrigeerd",
               {"was": _naam(k), "wordt": _naam({**dict(k), **nieuw}), "bron": bron.strip(), "kandidaten": len(ids)})
    return len(ids)


def naamcorrecties(con, kandidaat_id: int) -> list[dict]:
    uit = []
    for r in con.execute("SELECT n.*, g.naam AS door FROM naamcorrectie n LEFT JOIN gebruiker g ON g.id=n.gebruiker_id "
                         "WHERE n.kandidaat_id=? ORDER BY n.id", (kandidaat_id,)):
        d = dict(r)
        d["oud"], d["nieuw"] = json.loads(r["oud"]), json.loads(r["nieuw"])
        uit.append(d)
    return uit


def zet_onverenigbaar(con, kandidaat_id: int, functie: str, toelichting: str, gebruiker_id: int):
    functie = (functie or "").strip()
    if functie and functie not in ONVERENIGBAAR:
        raise RegisterFout("Onbekende functie.")
    if functie == "anders" and not toelichting.strip():
        raise RegisterFout("Omschrijf de functie bij 'anders'.")
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kandidaat_id,)).fetchone()
    if k is None:
        raise RegisterFout("Onbekende kandidaat.")
    with db.transactie(con):
        con.execute("UPDATE kandidaat SET onverenigbaar=?, onverenigbaar_toelichting=? WHERE id=?",
                    (functie, toelichting.strip() if functie else "", kandidaat_id))
        db.log(con, gebruiker_id, k["periode_id"], "onverenigbare functie " + ("vastgelegd" if functie else "vervallen"),
               {"kandidaat": _naam(k), "functie": ONVERENIGBAAR.get(functie, ""), "toelichting": toelichting.strip()})


def zet_vlag(con, kandidaat_id: int, vlag: str, waarde: bool, gebruiker_id: int, toelichting=""):
    if vlag not in ("wil_niet", "niet_benoembaar", "overleden"):
        raise RegisterFout("Onbekende vlag.")
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kandidaat_id,)).fetchone()
    if vlag == "wil_niet" and not waarde and con.execute(
            "SELECT 1 FROM verklaring WHERE kandidaat_id=? AND reikwijdte='alle' AND ingetrokken_op IS NULL", (kandidaat_id,)).fetchone():
        raise RegisterFout("Er is een ondertekende verklaring W 2 voor alle plaatsen vastgelegd. Trek die verklaring in; "
                           "dan vervalt ook deze vlag.")
    with db.transactie(con):
        con.execute(f"UPDATE kandidaat SET {vlag}=? WHERE id=?", (1 if waarde else 0, kandidaat_id))
        db.log(con, gebruiker_id, k["periode_id"], f"{vlag} {'aan' if waarde else 'uit'}",
               {"kandidaat": _naam(k), "toelichting": toelichting})


# ------------------------------------------------------------------ verklaring W 2 (ondertekend)

VERKLARING_TYPES = {  # magische bytes -> (mime, extensie)
    b"%PDF": ("application/pdf", "pdf"),
    b"\xff\xd8\xff": ("image/jpeg", "jpg"),
    b"\x89PNG": ("image/png", "png"),
    b"PK\x03\x04": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
}
VERKLARING_MAX = 15 * 1024 * 1024


def _verklaring_type(data: bytes, naam: str):
    for kop, (mime, ext) in VERKLARING_TYPES.items():
        if data.startswith(kop):
            if ext == "docx" and not naam.lower().endswith(".docx"):
                break
            return mime, ext
    raise RegisterFout("Upload de ondertekende verklaring als PDF, foto (JPG of PNG) of Word-bestand.")


def registreer_verklaring(con, kandidaat_id: int, reikwijdte: str, vacature_id, datum: str, bestandsnaam: str, data: bytes,
                          gebruiker_id: int, toelichting: str = "") -> int:
    """Legt een ondertekende verklaring W 2 vast. Voor alle plaatsen: de kandidaat blijft buiten beschouwing
    (vlag wil_niet). Voor één plaats: alleen bij de opvolging in die plaats."""
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kandidaat_id,)).fetchone()
    if k is None:
        raise RegisterFout("Kandidaat niet gevonden.")
    if reikwijdte not in ("alle", "plaats"):
        raise RegisterFout("Kies waarvoor de verklaring geldt.")
    if not data:
        raise RegisterFout("Kies het bestand met de ondertekende verklaring.")
    if len(data) > VERKLARING_MAX:
        raise RegisterFout("Het bestand is groter dan 15 MB.")
    mime, ext = _verklaring_type(data, bestandsnaam or "")
    v = None
    if reikwijdte == "plaats":
        v = con.execute("SELECT * FROM vacature WHERE id=? AND periode_id=?", (vacature_id or 0, k["periode_id"])).fetchone()
        if v is None:
            raise RegisterFout("Kies de opengevallen plaats waarvoor de verklaring geldt.")
    naam = os.path.basename(bestandsnaam or "") or f"verklaring_w2.{ext}"
    with db.transactie(con):
        vid = con.execute(
            "INSERT INTO verklaring (periode_id, kandidaat_id, reikwijdte, vacature_id, datum, bestandsnaam, mime, sha256, inhoud,"
            " toelichting, door, op) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (k["periode_id"], kandidaat_id, reikwijdte, v["id"] if v else None, datum, naam, mime,
             hashlib.sha256(data).hexdigest(), data, toelichting, gebruiker_id, db.nu())).lastrowid
        if reikwijdte == "alle":
            con.execute("UPDATE kandidaat SET wil_niet=1 WHERE id=?", (kandidaat_id,))
        weg = con.execute("SELECT * FROM kandidaat WHERE id=?", (v["kandidaat_id"],)).fetchone() if v else None
        db.log(con, gebruiker_id, k["periode_id"], "verklaring W 2 vastgelegd",
               {"kandidaat": _naam(k), "geldt voor": "alle plaatsen" if reikwijdte == "alle" else f"plaats van {_naam(weg)}",
                "datum": datum, "bestand": naam, "sha256": hashlib.sha256(data).hexdigest()})
    return vid


def trek_verklaring_in(con, verklaring_id: int, datum: str, gebruiker_id: int, toelichting: str = ""):
    r = con.execute("SELECT * FROM verklaring WHERE id=?", (verklaring_id,)).fetchone()
    if r is None or r["ingetrokken_op"]:
        raise RegisterFout("Deze verklaring is al ingetrokken of bestaat niet.")
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (r["kandidaat_id"],)).fetchone()
    with db.transactie(con):
        con.execute("UPDATE verklaring SET ingetrokken_op=? WHERE id=?", (datum, verklaring_id))
        if r["reikwijdte"] == "alle" and not con.execute(
                "SELECT 1 FROM verklaring WHERE kandidaat_id=? AND reikwijdte='alle' AND ingetrokken_op IS NULL",
                (r["kandidaat_id"],)).fetchone():
            con.execute("UPDATE kandidaat SET wil_niet=0 WHERE id=?", (r["kandidaat_id"],))
        db.log(con, gebruiker_id, r["periode_id"], "verklaring W 2 ingetrokken",
               {"kandidaat": _naam(k), "datum": datum, "toelichting": toelichting})


# ------------------------------------------------------------------ archiveren en vernietigen

def archiveer(con, pid: int, archief: bool, gebruiker_id: int):
    with db.transactie(con):
        con.execute("UPDATE periode SET status=? WHERE id=?", ("archief" if archief else "actief", pid))
        db.log(con, gebruiker_id, pid, "gearchiveerd" if archief else "weer actief gemaakt")


def vernietig_periode(con, pid: int, bevestiging: str, gebruiker_id: int) -> dict:
    """Verwijdert een gearchiveerde zittingsperiode met alle gegevens, bestanden, documenten en logregels.

    Er blijft één logregel over zonder persoonsgegevens: welke verkiezing, wanneer en door wie.
    De database overschrijft verwijderde gegevens (secure_delete); daarna wordt het WAL-bestand geleegd.
    """
    p = con.execute("SELECT * FROM periode WHERE id=?", (pid,)).fetchone()
    if p is None:
        raise RegisterFout("Zittingsperiode niet gevonden.")
    if p["status"] != "archief":
        raise RegisterFout("Archiveer de zittingsperiode eerst. Alleen een gearchiveerde periode kan worden vernietigd.")
    if (bevestiging or "").strip() != p["verkiezing_id"]:
        raise RegisterFout(f"Typ ter bevestiging precies de verkiezingscode: {p['verkiezing_id']}.")
    tellingen = {}
    with db.transactie(con):
        con.execute("UPDATE kandidaat SET vervanger_van=NULL WHERE periode_id=?", (pid,))
        for tabel, waar in [
            ("document", "periode_id=?"),
            ("verklaring", "periode_id=?"),
            ("zetel_overgang", "periode_id=?"),
            ("benoeming", "periode_id=?"),
            ("vacature", "periode_id=?"),
            ("adres", "kandidaat_id IN (SELECT id FROM kandidaat WHERE periode_id=?)"),
            ("tijdelijk_ontslag", "periode_id=?"),
            ("kandidaat", "periode_id=?"),
            ("lijst", "periode_id=?"),
            ("bestand", "periode_id=?"),
            ("logboek", "periode_id=?"),
        ]:
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabel,)).fetchone():
                tellingen[tabel] = con.execute(f"DELETE FROM {tabel} WHERE {waar}", (pid,)).rowcount
        con.execute("DELETE FROM periode WHERE id=?", (pid,))
        db.log(con, gebruiker_id, None, "zittingsperiode vernietigd",
               {"verkiezing": p["verkiezing_id"], "orgaan_id": p["orgaan_id"], "voorbeeld": bool(p["voorbeeld"]),
                "verwijderd": tellingen})
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return tellingen


def leg_mededeling_vast(con, benoeming_id: int, mededeling_datum: str, vindplaats: str, afschrift_datum: str,
                        gebruiker_id: int):
    """W 7: mededeling in het blad (eerste lid) en afschrift van het besluit aan het orgaan (tweede lid)."""
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (benoeming_id,)).fetchone()
    if b is None:
        raise RegisterFout("Benoeming niet gevonden.")
    if b["soort"] != "vacature":
        raise RegisterFout("Artikel W 7 geldt alleen voor benoemingen in een opengevallen plaats.")
    for x in (mededeling_datum, afschrift_datum):
        if x:
            try:
                d(x)
            except ValueError:
                raise RegisterFout("Ongeldige datum.") from None
    with db.transactie(con):
        con.execute("UPDATE benoeming SET mededeling_datum=?, mededeling_vindplaats=?, afschrift_datum=? WHERE id=?",
                    (mededeling_datum or None, (vindplaats or "").strip(), afschrift_datum or None, benoeming_id))
        k = con.execute("SELECT * FROM kandidaat WHERE id=?", (b["kandidaat_id"],)).fetchone()
        db.log(con, gebruiker_id, b["periode_id"], "mededeling en afschrift (W 7) vastgelegd",
               {"kandidaat": _naam(k), "mededeling": mededeling_datum, "vindplaats": vindplaats, "afschrift": afschrift_datum})
