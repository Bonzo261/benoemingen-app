"""Inlezen van EML_NL-bestanden: 110a, 230b, 230c, 510d en 520.

De parsers zijn ruim: ze lezen zowel de bestanden van OSV2020 als die van e-KS,
Abacus en de testapps in dit project. Onbekende elementen worden genegeerd.

Belangrijk bij de 230c:
- het correspondentieadres staat in Candidate/Contact/MailingAddress;
- QualifyingAddress is de woonplaats van de kandidatenlijst en is GEEN postadres;
- een kandidaat in het buitenland heeft (bij e-KS) geen eigen Contact, maar een
  gemachtigde: Agent Role="H10" met naam en Contact/MailingAddress;
- staat dezelfde persoon in een volgende kieskring, dan staat hij er alleen met
  zijn korte code (ShortCode) in.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from lxml import etree

NS = {
    "eml": "urn:oasis:names:tc:evs:schema:eml",
    "kr": "http://www.kiesraad.nl/extensions",
    "xal": "urn:oasis:names:tc:ciq:xsdschema:xAL:2.0",
    "xnl": "urn:oasis:names:tc:ciq:xsdschema:xNL:2.0",
}
E = "{%s}" % NS["eml"]
KR = "{%s}" % NS["kr"]
XAL = "{%s}" % NS["xal"]
XNL = "{%s}" % NS["xnl"]


class EMLFout(ValueError):
    """Het bestand kan niet worden ingelezen."""


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_groepen(h: str) -> str:
    return " ".join(h.upper()[i:i + 4] for i in range(0, len(h), 4))


def _parse(data: bytes):
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError as e:
        raise EMLFout(f"Het bestand is geen geldige XML ({e}).") from None
    if root.tag != E + "EML":
        raise EMLFout("Dit is geen EML-bestand (het hoofdelement is geen <EML>).")
    return root


def soort(data: bytes) -> str:
    """Geeft het EML-Id terug, bijvoorbeeld '230c'."""
    return _parse(data).get("Id", "")


def _t(el) -> str:
    return (el.text or "").strip() if el is not None else ""


def _first(el, path):
    r = el.find(path, NS)
    return r


# ---------------------------------------------------------------- verkiezing

@dataclass
class Verkiezing:
    id: str = ""
    naam: str = ""
    categorie: str = ""
    subcategorie: str = ""
    domein_id: str = ""
    domein_naam: str = ""
    datum: str = ""
    kandidaatstelling: str = ""


def _verkiezing(root) -> Verkiezing:
    ei = root.find(".//eml:ElectionIdentifier", NS)
    if ei is None:
        raise EMLFout("Geen ElectionIdentifier gevonden.")
    dom = ei.find("kr:ElectionDomain", NS)
    return Verkiezing(
        id=ei.get("Id", ""),
        naam=_t(ei.find("eml:ElectionName", NS)),
        categorie=_t(ei.find("eml:ElectionCategory", NS)),
        subcategorie=_t(ei.find("kr:ElectionSubcategory", NS)),
        domein_id=(dom.get("Id") or "") if dom is not None else "",
        domein_naam=_t(dom),
        datum=_t(ei.find("kr:ElectionDate", NS)),
        kandidaatstelling=_t(ei.find("kr:NominationDate", NS)),
    )


def _autoriteit(root):
    ai = root.find("eml:ManagingAuthority/eml:AuthorityIdentifier", NS)
    if ai is None:
        return "", ""
    return ai.get("Id", ""), _t(ai)


# ---------------------------------------------------------------- 110a

@dataclass
class Definitie:
    verkiezing: Verkiezing
    zetels: int
    voorkeurdrempel: int | None
    kieskringen: list
    autoriteit: tuple
    partijen: list


def lees_110a(data: bytes) -> Definitie:
    root = _parse(data)
    if root.get("Id") != "110a":
        raise EMLFout(f"Dit is geen 110a (Id={root.get('Id')!r}).")
    v = _verkiezing(root)
    zetels = _t(root.find(".//kr:NumberOfSeats", NS))
    drempel = _t(root.find(".//kr:PreferenceThreshold", NS))
    kks = []
    for r in root.iter(KR + "Region"):
        if r.get("RegionCategory") == "KIESKRING":
            kks.append((r.get("RegionNumber", ""), _t(r.find("kr:RegionName", NS))))
    if not kks and v.categorie == "EK":
        # Eerste Kamer: de kandidatenlijsten gelden per provincie (en per kiescollege: Bonaire, Sint Eustatius, Saba,
        # Buitenland), als RegionCategory PROVINCIE met een provinciaal stembureau (PROV_SB); zo maakt e-KS de 110a.
        for r in root.iter(KR + "Region"):
            if r.get("RegionCategory") == "PROVINCIE" and r.get("RegionNumber"):
                kks.append((r.get("RegionNumber", ""), _t(r.find("kr:RegionName", NS))))
    partijen = [_t(x) for x in root.iter(KR + "RegisteredAppellation") if _t(x)]
    return Definitie(v, int(zetels) if zetels.isdigit() else 0,
                     int(drempel) if drempel.isdigit() else None, kks, _autoriteit(root), partijen)


# ---------------------------------------------------------------- 230b / 230c

@dataclass
class Adres:
    regels: list = field(default_factory=list)
    postcode: str = ""
    plaats: str = ""
    land: str = ""

    @property
    def leeg(self) -> bool:
        return not (self.regels or self.postcode or self.plaats)


@dataclass
class Kandidaat:
    kieskring: str
    lijst: int
    positie: int
    voorletters: str = ""
    voornaam: str = ""
    tussenvoegsel: str = ""
    achternaam: str = ""
    geboortedatum: str = ""
    geslacht: str = ""
    woonplaats: str = ""          # QualifyingAddress: alleen voor "te <woonplaats>"
    woonland: str = ""            # CountryNameCode bij buitenland
    korte_code: str = ""
    correspondentieadres: Adres | None = None   # Contact/MailingAddress
    gemachtigde_naam: str = ""    # Agent Role="H10"
    gemachtigde_adres: Adres | None = None
    verwijzing: bool = False      # alleen ShortCode: persoon staat eerder volledig in het bestand

    @property
    def naam(self) -> str:
        return " ".join(x for x in (self.voorletters, self.tussenvoegsel, self.achternaam) if x)


@dataclass
class Lijst:
    kieskring: str
    nr: int
    naam: str
    type: str
    stel: str = ""
    kandidaten: list = field(default_factory=list)


@dataclass
class Kandidatenlijsten:
    soort: str
    verkiezing: Verkiezing
    autoriteit: tuple
    lijsten: list
    meldingen: list


ROMEINS = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100}


def kieskring_nr(x: str) -> str:
    """Kieskringnummer als gewoon getal. Abacus schrijft de kieskringen van Limburg met Romeinse cijfers ("II")."""
    x = (x or "").strip()
    if x and re.fullmatch(r"[IVXLC]+", x):
        n, vorig = 0, 0
        for ch in reversed(x):
            w = ROMEINS[ch]
            n, vorig = (n - w, vorig) if w < vorig else (n + w, w)
        return str(n)
    return x


def voeg_230_samen(a: Kandidatenlijsten, b: Kandidatenlijsten) -> Kandidatenlijsten:
    """Twee 230-bestanden van dezelfde verkiezing (bijvoorbeeld een 230b per kieskring, zoals OSV2020 die publiceert)
    samen; een lijst (lijstnummer, kieskring) die in beide staat, telt één keer."""
    if a.verkiezing.id != b.verkiezing.id:
        raise EMLFout(f"De kandidatenlijsten horen bij verschillende verkiezingen ({a.verkiezing.id}, {b.verkiezing.id}).")
    gezien = {(l.nr, str(l.kieskring)) for l in a.lijsten}
    return Kandidatenlijsten(a.soort, a.verkiezing, a.autoriteit,
                             a.lijsten + [l for l in b.lijsten if (l.nr, str(l.kieskring)) not in gezien],
                             a.meldingen + b.meldingen)


def _naam(pn):
    out = {"voorletters": "", "voornaam": "", "tussenvoegsel": "", "achternaam": ""}
    if pn is None:
        return out
    for nl in pn.findall("xnl:NameLine", NS):
        if nl.get("NameType") == "Initials":
            out["voorletters"] = _t(nl)
    out["voornaam"] = _t(pn.find("xnl:FirstName", NS))
    out["tussenvoegsel"] = _t(pn.find("xnl:NamePrefix", NS))
    out["achternaam"] = _t(pn.find("xnl:LastName", NS))
    return out


def _postadres(contact) -> Adres | None:
    """Leest Contact/MailingAddress. Geeft None als er geen postadres is."""
    if contact is None:
        return None
    ma = contact.find("eml:MailingAddress", NS)
    if ma is None:
        return None
    a = Adres()
    land = ma.find("xal:Country", NS)
    base = ma
    if land is not None:
        a.land = _t(land.find("xal:CountryNameCode", NS)) or _t(land.find("xal:CountryName", NS))
        base = land
    loc = base.find("xal:Locality", NS)
    if loc is None:
        loc = base
    a.regels = [_t(x) for x in loc.findall("xal:AddressLine", NS) if _t(x)]
    if not a.regels:  # ook AddressLine direct onder MailingAddress of Country toestaan
        a.regels = [_t(x) for x in base.findall("xal:AddressLine", NS) if _t(x)]
    a.plaats = _t(loc.find("xal:LocalityName", NS))
    pc = loc.find("xal:PostalCode/xal:PostalCodeNumber", NS)
    a.postcode = normaliseer_postcode(_t(pc), a.land)
    return None if a.leeg else a


def normaliseer_postcode(pc: str, land: str = "") -> str:
    """Nederlandse postcode als '1234 AB'. Buitenlandse postcodes blijven zoals ze zijn."""
    pc = (pc or "").strip()
    if land and land.upper() not in ("NL", "NLD"):
        return pc
    m = re.fullmatch(r"(\d{4})\s*([A-Za-z]{2})", pc)
    return f"{m.group(1)} {m.group(2).upper()}" if m else pc


def lees_230(data: bytes) -> Kandidatenlijsten:
    root = _parse(data)
    s = root.get("Id", "")
    if s not in ("230b", "230c"):
        raise EMLFout(f"Dit is geen kandidatenlijst 230b of 230c (Id={s!r}).")
    v = _verkiezing(root)
    meldingen = []
    lijsten = []
    personen = {}  # korte code -> Kandidaat (eerste volledige vermelding)
    for contest in root.iter(E + "Contest"):
        ci = contest.find("eml:ContestIdentifier", NS)
        kk = kieskring_nr(ci.get("Id", "")) if ci is not None else ""
        for aff in contest.findall("eml:Affiliation", NS):
            ai = aff.find("eml:AffiliationIdentifier", NS)
            nr = int(ai.get("Id")) if ai is not None and (ai.get("Id") or "").isdigit() else 0
            ld = aff.find("kr:ListData", NS)
            lijst = Lijst(kk, nr, _t(ai.find("eml:RegisteredName", NS)) if ai is not None else "",
                          _t(aff.find("eml:Type", NS)), (ld.get("BelongsToSet") or "") if ld is not None else "")
            for c in aff.findall("eml:Candidate", NS):
                cid = c.find("eml:CandidateIdentifier", NS)
                pos = int(cid.get("Id")) if cid is not None and (cid.get("Id") or "").isdigit() else 0
                code = (cid.get("ShortCode") or _t(cid.find("eml:ShortCode", NS))) if cid is not None else ""
                pn = c.find("eml:CandidateFullName/xnl:PersonName", NS)
                if pn is None and code:
                    ref = personen.get(code)
                    if ref is None:
                        meldingen.append(("fout", f"Lijst {nr}, kandidaat {pos} (kieskring {kk}): korte code {code} "
                                                  "verwijst naar een persoon die niet eerder in het bestand staat."))
                        continue
                    k = Kandidaat(**{**ref.__dict__, "kieskring": kk, "lijst": nr, "positie": pos, "verwijzing": True})
                    lijst.kandidaten.append(k)
                    continue
                k = Kandidaat(kk, nr, pos, **_naam(pn), korte_code=code)
                k.geboortedatum = _t(c.find("eml:DateOfBirth", NS))
                k.geslacht = _t(c.find("eml:Gender", NS))
                qa = c.find("eml:QualifyingAddress", NS)
                if qa is not None:
                    land = qa.find("xal:Country", NS)
                    if land is not None:
                        k.woonland = _t(land.find("xal:CountryNameCode", NS))
                        k.woonplaats = _t(land.find("xal:Locality/xal:LocalityName", NS))
                    else:
                        k.woonplaats = _t(qa.find("xal:Locality/xal:LocalityName", NS))
                k.correspondentieadres = _postadres(c.find("eml:Contact", NS))
                agent = c.find("eml:Agent", NS)
                if agent is not None:
                    an = _naam(agent.find("eml:AgentIdentifier/eml:AgentName/xnl:PersonName", NS))
                    k.gemachtigde_naam = " ".join(x for x in (an["voorletters"], an["tussenvoegsel"], an["achternaam"]) if x)
                    k.gemachtigde_adres = _postadres(agent.find("eml:Contact", NS))
                if code:
                    personen.setdefault(code, k)
                lijst.kandidaten.append(k)
            lijsten.append(lijst)
    if s == "230c":
        zonder = [k for l in lijsten for k in l.kandidaten
                  if not k.verwijzing and k.correspondentieadres is None and k.gemachtigde_adres is None]
        if zonder:
            meldingen.append(("let_op", f"{len(zonder)} kandidaat/kandidaten zonder correspondentieadres of gemachtigde."))
    return Kandidatenlijsten(s, v, _autoriteit(root), lijsten, meldingen)


# ---------------------------------------------------------------- 510d

@dataclass
class Telling:
    verkiezing: Verkiezing
    lijststemmen: dict          # lijstnr -> stemmen
    kandidaatstemmen: dict      # (lijstnr, positie) -> stemmen
    lijstnamen: dict
    # Stemmen per telling-eenheid (ReportingUnitVotes): bij provinciale staten één per hoofdstembureau, dus per kieskring.
    # sleutel -> {"naam": str, "lijst": {nr: stemmen}, "kandidaat": {(nr, positie): stemmen}, "code": {(nr, positie): korte code}}
    eenheden: dict = field(default_factory=dict)
    # OSV2020 noemt kandidaten in het totaal (TotalVotes) alleen bij korte code: (lijstnr, korte code) -> stemmen
    kandidaatstemmen_code: dict = field(default_factory=dict)
    # Eerste Contest: (Id, naam). Bij een 510c van een hoofdstembureau is dat de kieskring.
    contest: tuple = ("", "")


def lees_510(data: bytes) -> Telling:
    root = _parse(data)
    if not (root.get("Id") or "").startswith("510"):
        raise EMLFout(f"Dit is geen telling 510 (Id={root.get('Id')!r}).")
    v = _verkiezing(root)
    lijst, kand, namen, kand_code = {}, {}, {}, {}
    # Bij meer kieskringen kan een 510d per kieskring een Contest hebben, en/of een Contest "alle" met het totaal.
    # Is er een Contest "alle", dan telt alleen die; anders worden de Contests opgeteld.
    contests = list(root.iter(E + "Contest"))
    alle = [c for c in contests if (c.find("eml:ContestIdentifier", NS) is not None
                                    and c.find("eml:ContestIdentifier", NS).get("Id") == "alle")]
    bronnen = alle if alle else (contests or [root])
    tvs = [tv for c in bronnen for tv in c.findall("eml:TotalVotes", NS)] or list(root.iter(E + "TotalVotes"))
    for tv in tvs:
        huidig = None
        for sel in tv.findall("eml:Selection", NS):
            ai = sel.find("eml:AffiliationIdentifier", NS)
            votes = int(_t(sel.find("eml:ValidVotes", NS)) or 0)
            if ai is not None:
                huidig = int(ai.get("Id"))
                lijst[huidig] = lijst.get(huidig, 0) + votes
                namen[huidig] = _t(ai.find("eml:RegisteredName", NS))
                continue
            cid = sel.find("eml:Candidate/eml:CandidateIdentifier", NS)
            if cid is not None and huidig is not None:
                code = cid.get("ShortCode") or _t(cid.find("eml:ShortCode", NS))
                if cid.get("Id"):
                    key = (huidig, int(cid.get("Id")))
                    kand[key] = kand.get(key, 0) + votes
                if code:
                    kand_code[(huidig, code)] = kand_code.get((huidig, code), 0) + votes
    if not lijst:
        raise EMLFout("Geen stemmen per lijst gevonden (TotalVotes).")
    eenheden = {}
    for c in bronnen:
        for ru in c.findall("eml:ReportingUnitVotes", NS):
            rid = ru.find("eml:ReportingUnitIdentifier", NS)
            if rid is None:
                continue
            e = eenheden.setdefault(rid.get("Id", ""), {"naam": _t(rid), "lijst": {}, "kandidaat": {}, "code": {}})
            huidig = None
            for sel in ru.findall("eml:Selection", NS):
                ai = sel.find("eml:AffiliationIdentifier", NS)
                votes = int(_t(sel.find("eml:ValidVotes", NS)) or 0)
                if ai is not None:
                    huidig = int(ai.get("Id"))
                    e["lijst"][huidig] = e["lijst"].get(huidig, 0) + votes
                    continue
                cid = sel.find("eml:Candidate/eml:CandidateIdentifier", NS)
                if cid is not None and huidig is not None and cid.get("Id"):
                    key = (huidig, int(cid.get("Id")))
                    e["kandidaat"][key] = e["kandidaat"].get(key, 0) + votes
                    code = cid.get("ShortCode") or _t(cid.find("eml:ShortCode", NS))
                    if code:
                        e["code"][key] = code
    ci = root.find(".//eml:Contest/eml:ContestIdentifier", NS)
    contest = (ci.get("Id") or "", _t(ci.find("eml:ContestName", NS))) if ci is not None else ("", "")
    return Telling(v, lijst, kand, namen, eenheden, kand_code, contest)


def voeg_510c_samen(tellingen: list) -> Telling:
    """Telt de tellingen van de hoofdstembureaus (510c, één per kieskring) op tot een totaal, voor als de 510d van het
    centraal stembureau ontbreekt. Elke 510c wordt een telling-eenheid van zijn kieskring ("HSB<nr>"), zoals in een 510d."""
    lijst, kand, namen, code, eenheden = {}, {}, {}, {}, {}
    for t in tellingen:
        for nr, n in t.lijststemmen.items():
            lijst[nr] = lijst.get(nr, 0) + n
        for key, n in t.kandidaatstemmen.items():
            kand[key] = kand.get(key, 0) + n
        for key, n in t.kandidaatstemmen_code.items():
            code[key] = code.get(key, 0) + n
        namen.update(t.lijstnamen)
        kk = t.contest[0]
        eenheden[f"HSB{kk}" if re.fullmatch(r"\d+|[IVXLC]+", kk or "") else kk] = {
            "naam": t.contest[1], "lijst": dict(t.lijststemmen), "kandidaat": dict(t.kandidaatstemmen), "code": {}}
    return Telling(tellingen[0].verkiezing, lijst, kand, namen, eenheden, code, ("alle", ""))


def weeg(t: Telling, kieskringen: list, stemwaarden: dict) -> Telling:
    """Eerste Kamer: de 510 telt stemmen van statenleden en kiescollegeleden; elke stem telt met de stemwaarde van de
    provincie of het kiescollege (artikel U 2). Geeft een telling met gewogen stemmen: per eenheid (provincie) de
    stemmen maal de stemwaarde, en als totaal de som daarvan. stemwaarden: kieskringnummer (tekst) -> stemwaarde."""
    per_kk = eenheid_per_kieskring(t, kieskringen)
    lijst, kand, code, eenheden = {}, {}, {}, {}
    for kk, e in per_kk.items():
        w = int(stemwaarden[kk])
        ne = {"naam": e["naam"], "lijst": {nr: n * w for nr, n in e["lijst"].items()},
              "kandidaat": {key: n * w for key, n in e["kandidaat"].items()}, "code": dict(e["code"])}
        eenheden[f"HSB{kk}"] = ne
        for nr, n in ne["lijst"].items():
            lijst[nr] = lijst.get(nr, 0) + n
        for key, n in ne["kandidaat"].items():
            kand[key] = kand.get(key, 0) + n
            if key in e["code"]:
                ck = (key[0], e["code"][key])
                code[ck] = code.get(ck, 0) + n
    # bij een lijstengroep heeft hetzelfde nummer per provincie andere kandidaten: het totaal per (lijst, positie) is dan
    # geen persoon; de app rekent daar met de eenheden per provincie (zoals bij PS en TK)
    return Telling(t.verkiezing, lijst, kand, dict(t.lijstnamen), eenheden, code, ("alle", ""))


def eenheid_per_kieskring(t: Telling, kieskringen: list) -> dict:
    """Koppelt de telling-eenheden aan kieskringen: kieskringnummer -> eenheid. Een hoofdstembureau heet in de 510d
    meestal "HSB<kieskringnummer>"; anders wordt op de naam van de kieskring gezocht."""
    uit = {}
    namen = {(n or "").strip().lower(): str(nr) for nr, n in kieskringen}
    for sleutel, e in t.eenheden.items():
        # HSB<nr>; bij de Eerste Kamer mogelijk PSB<nr> (provinciaal stembureau)
        m = re.fullmatch(r"(?:HSB|PSB|PROV_SB)?0*(\d+|[IVXLC]+)", sleutel or "")
        # OSV2020: "Kieskring Tilburg"; Eerste Kamer: "Provincie Groningen" of "Provinciaal stembureau Groningen"
        naam = re.sub(r"^(kieskring|provincie|provinciaal stembureau)\s+", "", (e["naam"] or "").strip(), flags=re.I).lower()
        nr = kieskring_nr(m.group(1)) if m else namen.get(naam)
        if nr is None:
            continue
        uit[nr] = e
    return uit


# ---------------------------------------------------------------- 520

@dataclass
class Gekozene:
    volgorde: int               # CandidateIdentifier Id: volgorde van verkiezing binnen de lijst (1 = eerste zetel)
    voorkeur: bool              # Ranking 1 = gekozen met voorkeurstemmen, 2 = op lijstvolgorde
    voorletters: str = ""
    tussenvoegsel: str = ""
    achternaam: str = ""
    woonplaats: str = ""
    korte_code: str = ""

    @property
    def naam(self) -> str:
        return " ".join(x for x in (self.voorletters, self.tussenvoegsel, self.achternaam) if x)


@dataclass
class Uitslag:
    verkiezing: Verkiezing
    per_lijst: dict             # lijstnr -> [Gekozene] in volgorde van verkiezing
    zetels: dict                # lijstnr -> aantal gekozen
    oud_formaat: bool = False   # testbestanden van vóór 1.15.0: Id = kandidaatnummer, Ranking = rang
    gekozen: list = field(default_factory=list)        # [(lijstnr, positie)], na koppelen (register.importeer)
    rangschikking: dict = field(default_factory=dict)  # alleen oud formaat: (lijstnr, positie) -> rang


def lees_520(data: bytes) -> Uitslag:
    """Leest de gekozen kandidaten uit een 520 (EML_NL, zoals Abacus en OSV2020 die maken).

    Per lijst met zetels eerst een Selection met AffiliationIdentifier, daarna de gekozen kandidaten.
    CandidateIdentifier Id is de volgorde van verkiezing binnen de lijst, níet het nummer op de lijst; de
    kandidaat wordt gekoppeld op korte code of naam en woonplaats. Ranking: 1 = gekozen met voorkeurstemmen,
    2 = gekozen op lijstvolgorde. Elected is altijd yes.
    Oude testbestanden zonder namen (Id = kandidaatnummer, Ranking = rang) worden nog gelezen.
    """
    root = _parse(data)
    if root.get("Id") != "520":
        raise EMLFout(f"Dit is geen uitslag 520 (Id={root.get('Id')!r}).")
    v = _verkiezing(root)
    per_lijst, zetels, oud, gekozen_oud, rang_oud = {}, {}, False, [], {}
    for contest in root.iter(E + "Contest"):
        huidig = None
        for sel in contest.iter(E + "Selection"):
            ai = sel.find("eml:AffiliationIdentifier", NS)
            cand = sel.find("eml:Candidate", NS)
            if ai is not None and cand is None:
                huidig = int(ai.get("Id"))
                continue
            if cand is None or huidig is None:
                continue
            cid = cand.find("eml:CandidateIdentifier", NS)
            if cid is None or not (cid.get("Id") or "").isdigit():
                continue
            nr_id = int(cid.get("Id"))
            el = _t(sel.find("eml:Elected", NS)).lower() in ("yes", "true", "ja")
            r = _t(sel.find("eml:Ranking", NS))
            pn = cand.find("eml:CandidateFullName/xnl:PersonName", NS)
            if pn is None:  # oud testformaat
                oud = True
                if el and (huidig, nr_id) not in gekozen_oud:
                    gekozen_oud.append((huidig, nr_id))
                if r.isdigit():
                    rang_oud[(huidig, nr_id)] = int(r)
                continue
            if not el:
                continue
            n = _naam(pn)
            qa = cand.find("eml:QualifyingAddress", NS)
            woon = ""
            if qa is not None:
                woon = _t(qa.find(".//xal:LocalityName", NS))
            code = cid.get("ShortCode") or _t(cid.find("eml:ShortCode", NS))
            per_lijst.setdefault(huidig, []).append(Gekozene(nr_id, r == "1", n["voorletters"], n["tussenvoegsel"],
                                                             n["achternaam"], woon, code or ""))
    for nr in per_lijst:
        per_lijst[nr].sort(key=lambda g: g.volgorde)
        zetels[nr] = len(per_lijst[nr])
    if oud:
        for nr, _ in gekozen_oud:
            zetels[nr] = zetels.get(nr, 0) + 1
    return Uitslag(v, per_lijst, zetels, oud, gekozen_oud if oud else [], rang_oud)
