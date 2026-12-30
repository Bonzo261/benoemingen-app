"""Fictieve testsets voor het Europees Parlement (EP2029), de Eerste Kamer (EK2027) en een kiescollege (KC2027).

- EP2029: 31 zetels, één kieskring (Nederland), de Kiesraad als centraal stembureau, voorkeurdrempel 10% (Y 23a).
  Met 10% van de kiesdeler halen veel kandidaten de drempel; op lijst 2 komen nummer 7 en 9 daardoor hoger.
- EK2027: 75 zetels, kandidatenlijsten per provincie (RegionCategory PROVINCIE, zoals e-KS de 110a maakt; 16 stuks
  met Bonaire, Sint Eustatius, Saba en Buitenland), voorkeurdrempel 100%: groter dan of gelijk aan de kiesdeler (U 15).
  Lijst 2 is een lijstengroep (een lijst in provincie 1-8 en een in 9-16). De 510 bevat de stemmen van de statenleden;
  de uitslag (520) is berekend met de stemwaarden van 2023 (STEMWAARDEN), die de app bij het inlezen vraagt.
- KC2027: het kiescollege niet-ingezetenen (25 leden), één kieskring, voorkeurdrempel 25%.
Bouwt met de onderdelen van maak_testdata.py (Juinen) en maak_testdata_ps_groep.py. Alle personen zijn verzonnen.
- ER2027: de eilandsraad van Bonaire (9 zetels, minder dan 19: grootste overschotten), voorkeurdrempel 50%.
Schrijft testdata/ep2029.zip, ek2027.zip, kc2027.zip en er2027.zip.
"""
import os
import sys
import zipfile
from xml.sax.saxutils import escape as esc

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
sys.path.insert(0, os.path.dirname(HIER))
import maak_testdata as gr  # noqa: E402

_kop_gr = gr.kop
_eid_gr = gr.eid_xml


def _eid_zonder_domein(ind="            ", ks=True):
    """Europees Parlement: geen ElectionDomain."""
    v = dict(gr.VERK, dom_id="", dom="")
    gr.VERK, oud = v, gr.VERK
    try:
        x = _eid_gr(ind, ks=ks)
    finally:
        gr.VERK = oud
    return "\n".join(r for r in x.split("\n") if "ElectionDomain" not in r)


def _zip(naam, files, datum):
    with zipfile.ZipFile(os.path.join(HIER, naam), "w", zipfile.ZIP_DEFLATED) as zf:
        for n, x in sorted(files.items()):
            zi = zipfile.ZipInfo(n, date_time=datum)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, x)


def _def110a_een(v, zetels, drempel, lijsten, regio_cat, regio_nr):
    parts = "".join(f"<kr:RegisteredParty><kr:RegisteredAppellation>{esc(n)}</kr:RegisteredAppellation></kr:RegisteredParty>"
                    for _, n, _ in lijsten)
    nr_attr = f' RegionNumber="{regio_nr}"' if regio_nr else ""  # STAAT heeft geen nummer
    sup_attr = f' SuperiorRegionNumber="{regio_nr}"' if regio_nr else ""
    dom = (f'<kr:ElectionDomain Id="{v["dom_id"]}">{esc(v["dom"])}</kr:ElectionDomain>' if v.get("dom") else "")
    return ('<?xml version="1.0" encoding="UTF-8"?><EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="110a" SchemaVersion="5">'
            '<TransactionId>1</TransactionId><kr:Schema Version="1.3.1"/><kr:CreationDateTime>2026-02-02T10:00:00</kr:CreationDateTime><ElectionEvent><EventIdentifier/><Election>'
            f'<ElectionIdentifier Id="{v["id"]}"><ElectionName>{esc(v["naam"])}</ElectionName><ElectionCategory>{v["cat"]}</ElectionCategory>'
            f'<kr:ElectionSubcategory>{v["sub"]}</kr:ElectionSubcategory>{dom}'
            f'<kr:ElectionDate>{v["datum"]}</kr:ElectionDate><kr:NominationDate>{v["ks"]}</kr:NominationDate></ElectionIdentifier>'
            f'<Contest><ContestIdentifier Id="geen"/><VotingMethod>SPV</VotingMethod><MaxVotes>1</MaxVotes></Contest><kr:NumberOfSeats>{zetels}</kr:NumberOfSeats><kr:PreferenceThreshold>{drempel}</kr:PreferenceThreshold>'
            f'<kr:ElectionTree><kr:Region{nr_attr} RegionCategory="{regio_cat}"><kr:RegionName>{esc(v["regio"])}</kr:RegionName></kr:Region>'
            f'<kr:Region RegionNumber="1" RegionCategory="KIESKRING"{sup_attr} SuperiorRegionCategory="{regio_cat}">'
            f'<kr:RegionName>{esc(v["regio"])}</kr:RegionName><kr:Committee CommitteeCategory="CSB"/><kr:Committee CommitteeCategory="HSB"/></kr:Region>'
            '</kr:ElectionTree>'
            f'<kr:RegisteredParties>{parts}</kr:RegisteredParties></Election></ElectionEvent></EML>')


def _stemmen_een(lijsten, lijststemmen, voorkeur):
    def maak(P):
        kand = {}
        for nr, _, n in lijsten:
            w = [(4 if i == 0 else 1.3) / (i + 1) ** 1.1 * (0.7 + gr.R.random() * 0.6) for i in range(n)]
            tot = sum(w)
            vs = [int(lijststemmen[nr] * x / tot) for x in w]
            for (vnr, vpos), aandeel in voorkeur.items():
                if vnr == nr:
                    vs[vpos - 1] = int(lijststemmen[nr] * aandeel)
            vs[0] += lijststemmen[nr] - sum(vs)
            for p, x in zip(P[nr], vs):
                kand[(nr, p["pos"])] = x
        return kand
    return maak


def grootste_overschotten(lijst, zetels):
    """Minder dan 19 zetels: restzetels naar de grootste overschotten van lijsten met ten minste 75% van de kiesdeler
    (P 7), daarna de grootste gemiddelden (P 9)."""
    from fractions import Fraction
    kd = Fraction(sum(lijst.values()), zetels)
    z = {nr: int(n // kd) for nr, n in lijst.items()}
    rest = zetels - sum(z.values())
    kand = sorted((nr for nr, n in lijst.items() if n >= kd * 3 / 4), key=lambda nr: (-(lijst[nr] - z[nr] * kd), nr))
    for nr in kand[:rest]:
        z[nr] += 1
    for _ in range(rest - len(kand[:rest])):
        nr = max(lijst, key=lambda x: (Fraction(lijst[x], z[x] + 1), -x))
        z[nr] += 1
    return z


def _een_kieskring(v, zetels, drempel, lijsten, lijststemmen, voorkeur, autoriteit, regio, bestand, datum):
    gr.kop = lambda eid: _kop_gr(eid).replace('<AuthorityIdentifier Id="0124">Juinen</AuthorityIdentifier>', autoriteit)
    gr.VERK, gr.ZETELS, gr.LIJSTEN, gr.DREMPEL, gr.OF_GELIJK = v, zetels, lijsten, drempel, False
    gr.eid_xml = _eid_gr if v.get("dom") else _eid_zonder_domein
    P = gr.personen()
    for lst in P.values():  # andere geboortejaren dan in Juinen en de andere testsets (geen "zelfde persoon")
        for p in lst:
            p["dob"] = str(int(p["dob"][:4]) + v["jaarverschil"]) + p["dob"][4:]
            p["woon"] = v["woon"]
            if p["adres"]:
                p["adres"]["plaats"] = v["woon"]
    kand = _stemmen_een(lijsten, lijststemmen, voorkeur)(P)
    z = gr.dhondt(lijststemmen, zetels) if zetels >= 19 else grootste_overschotten(lijststemmen, zetels)
    files = {
        f"Verkiezingsdefinitie_{v['id']}.eml.xml": _def110a_een(v, zetels, drempel, lijsten, *regio),
        f"Totaallijsten_{v['id']}.eml.xml": gr.k230(P, "230c"),
        f"Totaaltelling_{v['id']}.eml.xml": gr.t510d(lijststemmen, kand),
        f"Uitslag_{v['id']}.eml.xml": gr.u520(P, lijststemmen, kand, z),
    }
    _zip(bestand, files, datum)
    gr.kop, gr.eid_xml = _kop_gr, _eid_gr
    return z


def ep():
    v = dict(id="EP2029", naam="Europees Parlement 2029", cat="EP", sub="EP", datum="2029-06-07", ks="2029-04-23",
             regio="Nederland", woon="Utrecht", jaarverschil=2)
    lijsten = [(1, "Europa Vooruit", 20), (2, "Partij voor Fictiefland", 18), (3, "Groen Verbond", 16),
               (4, "Nieuwe Koers", 14), (5, "Unie van Burgers", 10)]
    lijststemmen = {1: 1850000, 2: 1560000, 3: 1240000, 4: 980000, 5: 410000}
    # kiesdeler 6.040.000 / 31 = 194.838,7; 10% = 19.483,9
    z = _een_kieskring(v, 31, 10, lijsten, lijststemmen, {(2, 8): 0.015},
                       '<AuthorityIdentifier Id="CSB">Kiesraad</AuthorityIdentifier>', ("STAAT", ""), "ep2029.zip",
                       (2029, 6, 13, 12, 0, 0))
    print("EP zetels:", z)


def kc():
    v = dict(id="KC2027_Niet_ingezetenen", naam="Kiescollege niet-ingezetenen 2027", cat="KC", sub="KCNI", dom_id="16",
             dom="Niet-ingezetenen", datum="2027-03-17", ks="2027-02-01", regio="Buitenland", woon="Brussel",
             jaarverschil=3)
    lijsten = [(1, "Nederlanders Wereldwijd", 14), (2, "Europa Vooruit", 12), (3, "Groen Verbond", 10),
               (4, "Partij voor Fictiefland", 8), (5, "Lokale Stem", 6)]
    lijststemmen = {1: 21400, 2: 18300, 3: 11200, 4: 6900, 5: 2100}
    # kiesdeler 59.900 / 25 = 2.396; 25% = 599. Nummer 6 van lijst 3 krijgt 6% van 11.200 = 672
    z = _een_kieskring(v, 25, 25, lijsten, lijststemmen, {(3, 6): 0.06},
                       '<AuthorityIdentifier Id="0518">\'s-Gravenhage</AuthorityIdentifier>', ("KIESCOLLEGE", "1"),
                       "kc2027.zip", (2027, 3, 22, 12, 0, 0))
    print("KC zetels:", z)


def er():
    v = dict(id="ER2027_Bonaire", naam="Eilandsraad van het openbaar lichaam Bonaire 2027", cat="ER", sub="ER1", dom_id="9001",
             dom="Bonaire", datum="2027-03-17", ks="2027-02-01", regio="Bonaire", woon="Kralendijk", jaarverschil=5)
    lijsten = [(1, "Partido Futuro", 10), (2, "Union Boneriano", 9), (3, "Movimentu Nobo", 8), (4, "Lista Lokal", 6),
               (5, "Bonaire Verde", 4)]
    lijststemmen = {1: 3420, 2: 2610, 3: 1980, 4: 940, 5: 410}
    # 9 zetels: kiesdeler 9.360 / 9 = 1.040; drempel 50% = 520. Nummer 4 van lijst 2 krijgt 22% van 2.610 = 574
    z = _een_kieskring(v, 9, 50, lijsten, lijststemmen, {(2, 4): 0.22},
                       '<AuthorityIdentifier Id="9001">Bonaire</AuthorityIdentifier>', ("GEMEENTE", "9001"),
                       "er2027.zip", (2027, 3, 22, 12, 0, 0))
    print("ER zetels:", z)


# ---------------------------------------------------------------- Eerste Kamer (per provincie, met een lijstengroep)

# stemwaarden zoals bij de Eerste Kamerverkiezing 2023 (Kiesraad)
STEMWAARDEN = {1: 139, 2: 153, 3: 117, 4: 252, 5: 109, 6: 388, 7: 283, 8: 537, 9: 692, 10: 100, 11: 478, 12: 240,
               13: 27, 14: 7, 15: 4, 16: 20}
PROVINCIES = ["Groningen", "Fryslân", "Drenthe", "Overijssel", "Flevoland", "Gelderland", "Utrecht", "Noord-Holland",
              "Zuid-Holland", "Zeeland", "Noord-Brabant", "Limburg", "Bonaire", "Sint Eustatius", "Saba", "Buitenland"]
EK_ALLE = tuple(range(1, 17))


def ek():
    import maak_testdata_ps_groep as ps
    v = dict(id="EK2027", naam="Verkiezing van de Eerste Kamer der Staten-Generaal 2027", dom="", datum="2027-05-24",
             ks="2027-04-20")
    lijsten = [
        (1, "Partij voor Fictiefland", [(EK_ALLE, [f"ef{i}" for i in range(1, 46)])]),
        (2, "Nieuwe Koers", [(tuple(range(1, 9)), ["EN1", "EN2"] + [f"ena{i}" for i in range(3, 21)]),
                             (tuple(range(9, 17)), ["EN1", "EN2"] + [f"enb{i}" for i in range(3, 21)])]),
        (3, "Groen Verbond", [(EK_ALLE, [f"eg{i}" for i in range(1, 21)])]),
        (4, "Lokale Stem", [(EK_ALLE, [f"el{i}" for i in range(1, 11)])]),
    ]

    def raw(n, verdeling):
        """Stemmen van statenleden/kiescollegeleden op een lijst: de meeste op de lijsttrekker, een paar op anderen."""
        v = [0] * n
        for pos, aantal in verdeling.items():
            v[pos - 1] = aantal
        return v

    # ruwe stemmen per provincie (aantal statenleden of kiescollegeleden); de 510 bevat deze aantallen
    st = {(1, 0): {kk: raw(45, {1: 14 + kk % 4, 2: 1, 3: 1 if kk <= 12 else 0}) for kk in EK_ALLE},
          (2, 0): {kk: raw(20, {1: 9, 2: 2}) for kk in range(1, 9)},
          (2, 1): {kk: raw(20, {1: 8, 3: 1}) for kk in range(9, 17)},
          (3, 0): {kk: raw(20, {1: 8, 4: 1}) for kk in EK_ALLE},
          (4, 0): {kk: raw(10, {1: 3}) for kk in EK_ALLE}}
    for kk in (6, 8, 9, 11):  # nummer 6 van Partij voor Fictiefland: stemmen in de grote provincies
        st[(1, 0)][kk][5] = 3
        st[(1, 0)][kk][0] -= 3
    kkn = [(i + 1, n) for i, n in enumerate(PROVINCIES)]

    def eid_xml(ind="            ", ks=True):
        return (f'{ind}<ElectionIdentifier Id="{v["id"]}">\n{ind}    <ElectionName>{v["naam"]}</ElectionName>\n'
                f'{ind}    <ElectionCategory>EK</ElectionCategory>\n{ind}    <kr:ElectionSubcategory>EK</kr:ElectionSubcategory>\n'
                f'{ind}    <kr:ElectionDate>{v["datum"]}</kr:ElectionDate>\n'
                + (f'{ind}    <kr:NominationDate>{v["ks"]}</kr:NominationDate>\n' if ks else "") + f'{ind}</ElectionIdentifier>\n')

    def kop(eid):
        return ps.gr.kop(eid).replace('<AuthorityIdentifier Id="0124">Juinen</AuthorityIdentifier>',
                                      '<AuthorityIdentifier Id="CSB">Kiesraad</AuthorityIdentifier>')

    def def110a():
        parts = "".join(f"<kr:RegisteredParty><kr:RegisteredAppellation>{esc(n)}</kr:RegisteredAppellation></kr:RegisteredParty>"
                        for _, n, _ in lijsten)
        pr = "".join(f'<kr:Region RegionNumber="{nr}" RegionCategory="PROVINCIE" SuperiorRegionCategory="STAAT">'
                     f'<kr:RegionName>{esc(naam)}</kr:RegionName><kr:Committee CommitteeCategory="PROV_SB"/></kr:Region>'
                     for nr, naam in kkn)
        return ('<?xml version="1.0" encoding="UTF-8"?><EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="110a" SchemaVersion="5">'
                '<TransactionId>1</TransactionId><kr:Schema Version="1.3.1"/><kr:CreationDateTime>2026-02-02T10:00:00</kr:CreationDateTime><ElectionEvent><EventIdentifier/><Election>'
                f'<ElectionIdentifier Id="{v["id"]}"><ElectionName>{esc(v["naam"])}</ElectionName><ElectionCategory>EK</ElectionCategory>'
                f'<kr:ElectionSubcategory>EK</kr:ElectionSubcategory>'
                f'<kr:ElectionDate>{v["datum"]}</kr:ElectionDate><kr:NominationDate>{v["ks"]}</kr:NominationDate></ElectionIdentifier>'
                '<Contest><ContestIdentifier Id="alle"/><VotingMethod>SPV</VotingMethod><MaxVotes>1</MaxVotes></Contest><kr:NumberOfSeats>75</kr:NumberOfSeats><kr:PreferenceThreshold>100</kr:PreferenceThreshold>'
                f'<kr:ElectionTree><kr:Region RegionCategory="STAAT"><kr:RegionName>Nederland</kr:RegionName>'
                f'<kr:Committee CommitteeCategory="CSB"/></kr:Region>{pr}</kr:ElectionTree>'
                f'<kr:RegisteredParties>{parts}</kr:RegisteredParties></Election></ElectionEvent></EML>')

    ps.VERK, ps.ZETELS, ps.KIESKRINGEN, ps.LIJSTEN, ps.STEMMEN = v, 75, kkn, lijsten, st
    ps.DREMPEL, ps.OF_GELIJK = 100, True
    ps.eid_xml, ps.kop = eid_xml, kop
    import maak_testdata_tk as tk
    P = tk.uniek(ps.personen())
    for p in P.values():
        p["dob"] = str(int(p["dob"][:4]) - 4) + p["dob"][4:]
    pk = ps.per_kieskring()
    s510, _ = ps.t510d(pk)               # de 510 met de ruwe stemmen
    ps.STEMMEN = {key: {kk: [x * STEMWAARDEN[kk] for x in vs] for kk, vs in per.items()} for key, per in st.items()}
    pk = ps.per_kieskring()               # gewogen, voor de berekening van de uitslag (520)
    _, tot_l = ps.t510d(pk)
    z, gekozen, drempel = ps.uitslag(P, pk, tot_l)
    files = {"Verkiezingsdefinitie_EK2027.eml.xml": def110a(), "Totaallijsten_EK2027.eml.xml": ps.k230(P),
             "Totaaltelling_EK2027.eml.xml": s510, "Uitslag_EK2027.eml.xml": ps.u520(P, z, gekozen)}
    _zip("ek2027.zip", files, (2027, 5, 25, 12, 0, 0))
    print("EK zetels:", z, "drempel (= kiesdeler):", float(drempel))
    for nr in gekozen:
        print(nr, len(gekozen[nr]), [sl for sl, _ in gekozen[nr]][:10])


if __name__ == "__main__":
    ep()
    kc()
    ek()
    er()
