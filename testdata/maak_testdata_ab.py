"""Fictieve testset voor het algemeen bestuur van een waterschap (AB2027, waterschap Lage Venen, 22 gekozen zetels).

Gebruikt de bouwstenen van maak_testdata.py (Juinen) met een AB-verkiezing zoals Abacus en OSV die maken:
ElectionCategory AB, subcategorie AB2, een regio WATERSCHAP met daaronder één kieskring (CSB en HSB).
De geborgde zetels (ongebouwd, natuurterreinen, bedrijven) worden niet gekozen en staan niet in de EML.
Alle personen en adressen zijn verzonnen. Schrijft de bestanden als zip naar testdata/ab2027.zip.
"""
import os
import sys
import zipfile
from xml.sax.saxutils import escape as esc

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)
import maak_testdata as gr  # noqa: E402

VERK = dict(id="AB2027_LageVenen", naam="Algemeen bestuur van het waterschap Lage Venen 2027", cat="AB", sub="AB2",
            dom_id="29", dom="Lage Venen", datum="2027-03-17", ks="2027-02-01")
ZETELS = 22
LIJSTEN = [(1, "Water Natuurlijk", 10), (2, "Lokaal Waterbelang", 9), (3, "Partij voor de Dijken", 8),
           (4, "Groen Water", 6), (5, "Boeren en Burgers", 4)]


def def110a():
    v = VERK
    parts = "".join(f"<kr:RegisteredParty><kr:RegisteredAppellation>{esc(n)}</kr:RegisteredAppellation></kr:RegisteredParty>"
                    for _, n, _ in LIJSTEN)
    return ('<?xml version="1.0" encoding="UTF-8"?><EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="110a" SchemaVersion="5">'
            '<TransactionId>1</TransactionId><kr:Schema Version="1.3.1"/><kr:CreationDateTime>2026-02-02T10:00:00</kr:CreationDateTime><ElectionEvent><EventIdentifier/><Election>'
            f'<ElectionIdentifier Id="{v["id"]}"><ElectionName>{v["naam"]}</ElectionName><ElectionCategory>AB</ElectionCategory>'
            f'<kr:ElectionSubcategory>AB2</kr:ElectionSubcategory><kr:ElectionDomain Id="{v["dom_id"]}">{v["dom"]}</kr:ElectionDomain>'
            f'<kr:ElectionDate>{v["datum"]}</kr:ElectionDate><kr:NominationDate>{v["ks"]}</kr:NominationDate></ElectionIdentifier>'
            f'<Contest><ContestIdentifier Id="geen"/><VotingMethod>SPV</VotingMethod><MaxVotes>1</MaxVotes></Contest><kr:NumberOfSeats>{ZETELS}</kr:NumberOfSeats><kr:PreferenceThreshold>25</kr:PreferenceThreshold>'
            f'<kr:ElectionTree><kr:Region RegionNumber="{v["dom_id"]}" RegionCategory="WATERSCHAP"><kr:RegionName>{v["dom"]}</kr:RegionName></kr:Region>'
            f'<kr:Region RegionNumber="1" RegionCategory="KIESKRING" SuperiorRegionNumber="{v["dom_id"]}" SuperiorRegionCategory="WATERSCHAP">'
            f'<kr:RegionName>{v["dom"]}</kr:RegionName><kr:Committee CommitteeCategory="CSB"/><kr:Committee CommitteeCategory="HSB"/></kr:Region>'
            '</kr:ElectionTree>'
            f'<kr:RegisteredParties>{parts}</kr:RegisteredParties></Election></ElectionEvent></EML>')


def stemmen(P):
    lijst = {1: 41200, 2: 33900, 3: 30100, 4: 22400, 5: 9800}
    kand = {}
    for nr, _, n in LIJSTEN:
        w = [(4 if i == 0 else 1.3) / (i + 1) ** 1.1 * (0.7 + gr.R.random() * 0.6) for i in range(n)]
        if nr == 2:
            w[6] = 1.2  # voorkeurstemmen voor kandidaat 7
        tot = sum(w)
        vs = [int(lijst[nr] * x / tot) for x in w]
        vs[0] += lijst[nr] - sum(vs)
        for p, v in zip(P[nr], vs):
            kand[(nr, p["pos"])] = v
    return lijst, kand


_kop_gr = gr.kop


def kop(eid):
    return _kop_gr(eid).replace('<AuthorityIdentifier Id="0124">Juinen</AuthorityIdentifier>',
                                '<AuthorityIdentifier Id="CSB">Waterschap Lage Venen</AuthorityIdentifier>')


def main():
    gr.kop = kop
    gr.VERK, gr.ZETELS, gr.LIJSTEN = VERK, ZETELS, LIJSTEN
    P = gr.personen()
    for lst in P.values():  # woonplaatsen binnen het waterschap; andere geboortejaren dan in Juinen (geen "zelfde persoon")
        for i, p in enumerate(lst):
            p["dob"] = str(int(p["dob"][:4]) + 1) + p["dob"][4:]
            plaats = ("Juinen", "Oosterwijk", "Venhuizen", "Lagedijk")[(p["pos"] + i) % 4]
            p["woon"] = plaats
            if p["adres"]:
                p["adres"]["plaats"] = plaats
    lijst, kand = stemmen(P)
    z = gr.dhondt(lijst, ZETELS)
    files = {
        "Verkiezingsdefinitie_AB2027_LageVenen.eml.xml": def110a(),
        "Totaallijsten_AB2027_LageVenen.eml.xml": gr.k230(P, "230c"),
        "Totaaltelling_AB2027_LageVenen.eml.xml": gr.t510d(lijst, kand),
        "Uitslag_AB2027_LageVenen.eml.xml": gr.u520(P, lijst, kand, z),
    }
    with zipfile.ZipFile(os.path.join(HIER, "ab2027.zip"), "w", zipfile.ZIP_DEFLATED) as zf:
        for n, x in sorted(files.items()):
            zi = zipfile.ZipInfo(n, date_time=(2027, 3, 18, 12, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, x)
    print("zetels:", z)


if __name__ == "__main__":
    main()
