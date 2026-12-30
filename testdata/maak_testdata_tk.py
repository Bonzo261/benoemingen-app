"""Fictieve testset voor de Tweede Kamer (TK2027, 150 zetels, 20 kieskringen) met stellen en lijstengroepen.

Gebruikt de bouwstenen van maak_testdata_ps_groep.py (zelfde opbouw van 110a, 230c, 510d en 520), met een
TK-verkiezing: geen ElectionDomain, de Kiesraad als centraal stembureau, een hoofdstembureau per kieskring.

Lijsten:
- 1 Partij voor Fictiefland: stel gelijkluidende lijsten in alle 20 kieskringen (80 kandidaten).
- 2 Nieuwe Koers, lijstengroep: lijst A in kieskring 1-10, lijst B in 11-19, lijst C in 20 (eilanden). De eerste drie
  kandidaten staan op alle lijsten. Op lijst B haalt nummer 12 de voorkeurdrempel.
- 3 Groen Verbond: stel in alle kieskringen (40 kandidaten).
- 4 Lokale Stem, lijstengroep: een eigen lijst in kieskring 1, 2 en 3, en een stel in 4-20. De lijsttrekker staat
  overal op; op de lijst van kieskring 2 haalt nummer 5 de voorkeurdrempel.
- 5 Kleine Partij: stel in alle kieskringen (12 kandidaten).
Alle personen en adressen zijn verzonnen.
"""
import os
import sys

HIER0 = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER0)
import maak_testdata_ps_groep as ps  # noqa: E402
from xml.sax.saxutils import escape as esc  # noqa: E402

KK_NAMEN = ["Groningen", "Leeuwarden", "Assen", "Zwolle", "Lelystad", "Nijmegen", "Arnhem", "Utrecht", "Amsterdam",
            "Haarlem", "Den Helder", "'s-Gravenhage", "Rotterdam", "Dordrecht", "Leiden", "Middelburg", "Tilburg",
            "'s-Hertogenbosch", "Maastricht", "Bonaire"]
KIESKRINGEN = [(i + 1, n) for i, n in enumerate(KK_NAMEN)]
ALLE = tuple(range(1, 21))

VERK = dict(id="TK2027", naam="Tweede Kamer der Staten-Generaal 2027", dom="", datum="2027-10-27", ks="2027-09-13")
ZETELS = 150

LIJSTEN = [
    (1, "Partij voor Fictiefland", [(ALLE, [f"f{i}" for i in range(1, 81)])]),
    (2, "Nieuwe Koers", [(tuple(range(1, 11)), ["N1", "N2", "N3"] + [f"na{i}" for i in range(4, 51)]),
                         (tuple(range(11, 20)), ["N1", "N2", "N3"] + [f"nb{i}" for i in range(4, 51)]),
                         ((20,), ["N1", "N2", "N3"] + [f"nc{i}" for i in range(4, 11)])]),
    (3, "Groen Verbond", [(ALLE, [f"g{i}" for i in range(1, 41)])]),
    (4, "Lokale Stem", [((1,), ["L1"] + [f"la{i}" for i in range(2, 21)]),
                        ((2,), ["L1"] + [f"lb{i}" for i in range(2, 21)]),
                        ((3,), ["L1"] + [f"lc{i}" for i in range(2, 21)]),
                        (tuple(range(4, 21)), ["L1"] + [f"ld{i}" for i in range(2, 26)])]),
    (5, "Kleine Partij", [(ALLE, [f"k{i}" for i in range(1, 13)])]),
]


def _reeks(top, n, staart, kk):
    """Stemmen per positie: een lijsttrekker en een aflopende staart (verschilt een beetje per kieskring)."""
    return [top] + [max(staart - 4 * i + (kk * 13) % 50, 20) for i in range(n - 1)]


def stemmen():
    st = {}
    st[(1, 0)] = {kk: _reeks(90000 - 2000 * (kk % 7), 80, 600, kk) for kk in ALLE}
    st[(2, 0)] = {kk: _reeks(60000, 50, 400, kk) for kk in range(1, 11)}
    st[(2, 1)] = {kk: _reeks(55000, 50, 400, kk) for kk in range(11, 20)}
    for kk in range(11, 20):  # nummer 12 op lijst B haalt samen de voorkeurdrempel
        st[(2, 1)][kk][11] = 2500
    st[(2, 2)] = {20: _reeks(900, 10, 60, 20)}
    st[(3, 0)] = {kk: _reeks(40000, 40, 300, kk) for kk in ALLE}
    st[(4, 0)] = {1: _reeks(30000, 20, 500, 1)}
    st[(4, 1)] = {2: _reeks(28000, 20, 500, 2)}
    st[(4, 1)][2][4] = 26000  # nummer 5 op de lijst van kieskring 2
    st[(4, 2)] = {3: _reeks(25000, 20, 500, 3)}
    st[(4, 3)] = {kk: _reeks(9000, 25, 150, kk) for kk in range(4, 21)}
    st[(5, 0)] = {kk: _reeks(12000, 12, 150, kk) for kk in ALLE}
    return st


def eid_xml(ind="            ", ks=True):
    v = VERK
    return (f'{ind}<ElectionIdentifier Id="{v["id"]}">\n{ind}    <ElectionName>{v["naam"]}</ElectionName>\n'
            f'{ind}    <ElectionCategory>TK</ElectionCategory>\n{ind}    <kr:ElectionSubcategory>TK</kr:ElectionSubcategory>\n'
            f'{ind}    <kr:ElectionDate>{v["datum"]}</kr:ElectionDate>\n'
            + (f'{ind}    <kr:NominationDate>{v["ks"]}</kr:NominationDate>\n' if ks else "") + f'{ind}</ElectionIdentifier>\n')


def kop(eid):
    return ps.gr.kop(eid).replace('<AuthorityIdentifier Id="0124">Juinen</AuthorityIdentifier>',
                                  '<AuthorityIdentifier Id="CSB">Kiesraad</AuthorityIdentifier>')


def def110a():
    v = VERK
    parts = "".join(f"<kr:RegisteredParty><kr:RegisteredAppellation>{esc(n)}</kr:RegisteredAppellation></kr:RegisteredParty>"
                    for _, n, _ in LIJSTEN)
    kk = "".join(f'<kr:Region RegionNumber="{nr}" RegionCategory="KIESKRING"><kr:RegionName>{esc(naam)}</kr:RegionName>'
                 f'<kr:Committee CommitteeCategory="HSB"/></kr:Region>' for nr, naam in KIESKRINGEN)
    return ('<?xml version="1.0" encoding="UTF-8"?><EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="110a" SchemaVersion="5">'
            '<TransactionId>1</TransactionId><kr:Schema Version="1.3.1"/><kr:CreationDateTime>2026-02-02T10:00:00</kr:CreationDateTime><ElectionEvent><EventIdentifier/><Election>'
            f'<ElectionIdentifier Id="{v["id"]}"><ElectionName>{v["naam"]}</ElectionName><ElectionCategory>TK</ElectionCategory>'
            f'<kr:ElectionSubcategory>TK</kr:ElectionSubcategory>'
            f'<kr:ElectionDate>{v["datum"]}</kr:ElectionDate><kr:NominationDate>{v["ks"]}</kr:NominationDate></ElectionIdentifier>'
            f'<Contest><ContestIdentifier Id="alle"/><VotingMethod>SPV</VotingMethod><MaxVotes>1</MaxVotes></Contest><kr:NumberOfSeats>{ZETELS}</kr:NumberOfSeats><kr:PreferenceThreshold>25</kr:PreferenceThreshold>'
            f'<kr:ElectionTree><kr:Region RegionCategory="STAAT"><kr:RegionName>Nederland</kr:RegionName>'
            f'<kr:Committee CommitteeCategory="CSB"/></kr:Region>{kk}</kr:ElectionTree>'
            f'<kr:RegisteredParties>{parts}</kr:RegisteredParties></Election></ElectionEvent></EML>')


def uniek(P):
    """Bij honderden kandidaten herhalen de verzonnen namen zich; maak elke naam (voorletters + achternaam) uniek,
    want de 520 heeft geen korte codes en wordt op naam gekoppeld."""
    gezien, taken = set(), set()
    for i, p in enumerate(P.values()):
        j = 0
        while (p["ini"], p["tv"], p["an"]) in gezien:
            p["an"] = p["an"].split("-")[0] + "-" + ps.gr.ACHTER[(i + j) % len(ps.gr.ACHTER)][1]
            if j >= len(ps.gr.ACHTER):
                p["ini"] = p["vn"][0] + "." + "ABCDEFGHJKLMNPRSTW"[(i + j) % 18] + "."
            j += 1
        gezien.add((p["ini"], p["tv"], p["an"]))
        p["code"] = ps.gr.shortcode(p, taken)
    return P


def main():
    # de bouwstenen van de PS-testset gebruiken, met de gegevens van deze TK-set
    ps.VERK, ps.ZETELS, ps.KIESKRINGEN, ps.LIJSTEN, ps.STEMMEN = VERK, ZETELS, KIESKRINGEN, LIJSTEN, stemmen()
    ps.eid_xml, ps.kop = eid_xml, kop
    P = uniek(ps.personen())
    pk = ps.per_kieskring()
    s510, tot_l = ps.t510d(pk)
    z, gekozen, drempel = ps.uitslag(P, pk, tot_l)
    files = {
        "Verkiezingsdefinitie_TK2027.eml.xml": def110a(),
        "Totaallijsten_TK2027.eml.xml": ps.k230(P),
        "Totaaltelling_TK2027.eml.xml": s510,
        "Uitslag_TK2027.eml.xml": ps.u520(P, z, gekozen),
    }
    # als zip: uitgepakt zijn de bestanden samen ruim 7 MB (de kandidatenlijst staat per kieskring volledig uit)
    import zipfile
    with zipfile.ZipFile(os.path.join(HIER0, "tk2027.zip"), "w", zipfile.ZIP_DEFLATED) as z_:
        for n, x in sorted(files.items()):
            zi = zipfile.ZipInfo(n, date_time=(2027, 10, 28, 12, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            z_.writestr(zi, x)
    print("zetels:", z, "drempel:", float(drempel))
    for nr in gekozen:
        print(nr, len(gekozen[nr]), [sl for sl, _ in gekozen[nr]][:8])


if __name__ == "__main__":
    main()
