"""Fictieve testset voor provinciale staten met lijstengroepen (PS2027_Oostmark, 39 zetels, drie kieskringen).

Opbouw zoals e-KS en Abacus:
- 110a met drie kieskringen;
- 230c met een Contest per kieskring;
- 510d met een Contest "alle": TotalVotes telt (zoals de software) per lijstnummer en kandidaatnummer op, ook als
  dat per kieskring verschillende personen zijn; ReportingUnitVotes per hoofdstembureau (HSB1, HSB2, HSB3);
- 520 met per lijstnummer de gekozenen (naam, volgorde van verkiezing), zonder de lijst binnen de groep.

Lijsten:
- 1 Oostmarks Belang, lijstengroep: een stel in kieskring 1 en 2 (A) en een eigen lijst in kieskring 3 (B).
  De lijsttrekker en nummer 2 staan op beide lijsten. Nummer 2 wordt op beide lijsten gekozen op lijstvolgorde
  en telt op A (P 18); op B schuift nummer 3 door.
- 2 Vrij Oostmark: stel gelijkluidende lijsten in alle kieskringen (40 kandidaten).
- 3 Groen Oostmark, lijstengroep met in elke kieskring een eigen lijst (C1, C2, C3). De lijsttrekker staat op alle
  drie. Op C2 haalt nummer 4 en op C3 nummer 3 de voorkeurdrempel; de groep heeft 2 zetels, dus C3-3 is niet gekozen
  maar komt bij opvolging volgens W 1, derde lid, als eerste in aanmerking.
- 4 Dorpen Oostmark: alleen in kieskring 3.
Alle personen en adressen zijn verzonnen.
"""
import os
import sys
from fractions import Fraction
from xml.sax.saxutils import escape as esc

HIER0 = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER0)
sys.path.insert(0, os.path.dirname(HIER0))
import maak_testdata as gr  # noqa: E402
from app import lijstengroep as lg  # noqa: E402

HIER = os.path.join(HIER0, "ps-groep")
VERK = dict(id="PS2027_Oostmark", naam="Verkiezing van de provinciale staten van Oostmark 2027", dom="Oostmark",
            datum="2027-03-17", ks="2027-02-01")
ZETELS = 39
KIESKRINGEN = [(1, "Oostburg"), (2, "Marken"), (3, "Veldhuizen")]

# lijst: (nr, naam, [ (kieskringen, [personen]) ]), stemmen: (nr, eenheid-index) -> {kieskring: [stemmen per positie]}
LIJSTEN = [
    (1, "Oostmarks Belang", [((1, 2), ["A1", "A2"] + [f"a{i}" for i in range(3, 11)]),
                             ((3,), ["A1", "A2"] + [f"b{i}" for i in range(3, 9)])]),
    (2, "Vrij Oostmark", [((1, 2, 3), [f"v{i}" for i in range(1, 41)])]),
    (3, "Groen Oostmark", [((1,), ["G1", "G2", "c13", "c14", "c15", "c16"]),
                           ((2,), ["G1", "G2", "c23", "X", "c25", "c26"]),
                           ((3,), ["G1", "c32", "Y", "c34", "c35", "c36"])]),
    (4, "Dorpen Oostmark", [((3,), [f"d{i}" for i in range(1, 8)])]),
]
STEMMEN = {
    (1, 0): {1: [2500, 120, 300, 200, 150, 100, 90, 80, 70, 60], 2: [1500, 80, 180, 150, 120, 90, 60, 50, 40, 30]},
    (1, 1): {3: [1800, 150, 400, 300, 200, 150, 100, 80]},
    (2, 0): {kk: [top] + [max(150 - 3 * i - 10 * kk, 5) for i in range(39)] for kk, top in ((1, 21000), (2, 17000), (3, 15000))},
    (3, 0): {1: [1200, 150, 200, 150, 100, 80]},
    (3, 1): {2: [600, 100, 120, 600, 90, 70]},
    (3, 2): {3: [500, 100, 560, 90, 80, 50]},
    (4, 0): {3: [1500, 300, 250, 200, 150, 100, 80]},
}


DREMPEL = 25
OF_GELIJK = False

def personen():
    alle = []
    for _, _, eenheden in LIJSTEN:
        for _, ps in eenheden:
            for p in ps:
                if p not in alle:
                    alle.append(p)
    uit, taken = {}, set()
    for i, sleutel in enumerate(alle):
        vn = gr.VOOR[(i * 7) % len(gr.VOOR)]
        tv, an = gr.ACHTER[(i * 5) % len(gr.ACHTER)]
        p = dict(sleutel=sleutel, vn=vn, ini=vn[0] + ".", tv=tv, an=an + ("" if i < len(gr.ACHTER) else f"-{gr.ACHTER[(i * 3) % len(gr.ACHTER)][1]}"),
                 g="female" if i % 2 else "male", dob=f"{1956 + (i * 7) % 44}-{(i % 12) + 1:02d}-{(i * 5) % 28 + 1:02d}",
                 woon=KIESKRINGEN[i % 3][1],
                 adres=dict(regels=[f"{gr.STRATEN[i % len(gr.STRATEN)]} {i + 3}"], pc=f"{7300 + i}{'KL' if i % 2 else 'MN'}",
                            plaats=KIESKRINGEN[i % 3][1]))
        p["code"] = gr.shortcode(p, taken)
        uit[sleutel] = p
    return uit


def eid_xml(ind="            ", ks=True):
    v = VERK
    return (f'{ind}<ElectionIdentifier Id="{v["id"]}">\n{ind}    <ElectionName>{v["naam"]}</ElectionName>\n'
            f'{ind}    <ElectionCategory>PS</ElectionCategory>\n{ind}    <kr:ElectionSubcategory>PS2</kr:ElectionSubcategory>\n'
            f'{ind}    <kr:ElectionDomain>{v["dom"]}</kr:ElectionDomain>\n{ind}    <kr:ElectionDate>{v["datum"]}</kr:ElectionDate>\n'
            + (f'{ind}    <kr:NominationDate>{v["ks"]}</kr:NominationDate>\n' if ks else "") + f'{ind}</ElectionIdentifier>\n')


def kop(eid):
    return gr.kop(eid).replace('<AuthorityIdentifier Id="0124">Juinen</AuthorityIdentifier>',
                               '<AuthorityIdentifier Id="CSB">Oostmark</AuthorityIdentifier>')


def naam_xml(p, i):
    s = (f'{i}<CandidateFullName>\n{i}    <xnl:PersonName>\n{i}        <xnl:NameLine NameType="Initials">{p["ini"]}</xnl:NameLine>\n'
         f'{i}        <xnl:FirstName>{p["vn"]}</xnl:FirstName>\n')
    if p["tv"]:
        s += f'{i}        <xnl:NamePrefix>{p["tv"]}</xnl:NamePrefix>\n'
    return s + f'{i}        <xnl:LastName>{esc(p["an"])}</xnl:LastName>\n{i}    </xnl:PersonName>\n{i}</CandidateFullName>\n'


def k230(P):
    s = kop("230c") + "    <CandidateList>\n        <Election>\n" + eid_xml()
    gedefinieerd = set()  # een persoon staat één keer volledig in de 230c; daarna verwijst een lijst met de korte code (zoals e-KS)
    for kk, kknaam in KIESKRINGEN:
        s += (f'            <Contest>\n                <ContestIdentifier Id="{kk}">\n                    <ContestName>{kknaam}</ContestName>\n'
              '                </ContestIdentifier>\n')
        for nr, naam, eenheden in LIJSTEN:
            for kks, ps in eenheden:
                if kk not in kks:
                    continue
                soort = ("lijstengroep" if len(eenheden) > 1 else
                         "stel gelijkluidende lijsten" if len(kks) > 1 else "op zichzelf staande lijst")
                s += (f'                <Affiliation>\n                    <AffiliationIdentifier Id="{nr}">\n'
                      f'                        <RegisteredName>{esc(naam)}</RegisteredName>\n                    </AffiliationIdentifier>\n'
                      f'                    <Type>{soort}</Type>\n                    <kr:ListData PublishGender="true" PublicationLanguage="nl"/>\n')
                for pos, sl in enumerate(ps, 1):
                    p, i = P[sl], "                        "
                    if p["code"] in gedefinieerd:
                        s += (f"                    <Candidate>\n{i}<CandidateIdentifier Id=\"{pos}\">\n{i}    <ShortCode>{p['code']}</ShortCode>\n"
                              f"{i}</CandidateIdentifier>\n                    </Candidate>\n")
                        continue
                    gedefinieerd.add(p["code"])
                    s += (f"                    <Candidate>\n{i}<CandidateIdentifier Id=\"{pos}\" ShortCode=\"{p['code']}\"/>\n"
                          + naam_xml(p, i) + f'{i}<DateOfBirth>{p["dob"]}</DateOfBirth>\n{i}<Gender>{p["g"]}</Gender>\n'
                          f'{i}<QualifyingAddress>\n{i}    <xal:Locality>\n{i}        <xal:LocalityName>{p["woon"]}</xal:LocalityName>\n'
                          f'{i}    </xal:Locality>\n{i}</QualifyingAddress>\n' + gr.mail(p["adres"], i) + "                    </Candidate>\n")
                s += "                </Affiliation>\n"
        s += "            </Contest>\n"
    return s + "        </Election>\n    </CandidateList>\n</EML>\n"


def per_kieskring():
    """kieskring -> (lijst -> stemmen, (lijst, positie) -> stemmen)"""
    uit = {kk: ({}, {}) for kk, _ in KIESKRINGEN}
    for (nr, e), per_kk in STEMMEN.items():
        for kk, vs in per_kk.items():
            lijst, kand = uit[kk]
            lijst[nr] = lijst.get(nr, 0) + sum(vs)
            for pos, v in enumerate(vs, 1):
                kand[(nr, pos)] = kand.get((nr, pos), 0) + v
    return uit


def _selecties(lijst, kand, ind):
    s = ""
    for nr, naam, _ in LIJSTEN:
        if nr not in lijst:
            continue
        s += (f'{ind}<Selection>\n{ind}    <AffiliationIdentifier Id="{nr}">\n{ind}        <RegisteredName>{esc(naam)}</RegisteredName>\n'
              f'{ind}    </AffiliationIdentifier>\n{ind}    <ValidVotes>{lijst[nr]}</ValidVotes>\n{ind}</Selection>\n')
        for (n, pos) in sorted(k for k in kand if k[0] == nr):
            s += (f'{ind}<Selection>\n{ind}    <Candidate>\n{ind}        <CandidateIdentifier Id="{pos}"/>\n{ind}    </Candidate>\n'
                  f'{ind}    <ValidVotes>{kand[(n, pos)]}</ValidVotes>\n{ind}</Selection>\n')
    return s


def t510d(pk):
    tot_l, tot_k = {}, {}
    for lijst, kand in pk.values():
        for k, v in lijst.items():
            tot_l[k] = tot_l.get(k, 0) + v
        for k, v in kand.items():
            tot_k[k] = tot_k.get(k, 0) + v
    s = kop("510d").replace('<IssueDate>2026-02-11</IssueDate>\n', '')
    s += ('    <Count>\n        <kr:CountingMethod MethodCode="decentrale stemopneming"/>\n        <EventIdentifier/>\n'
          '        <Election>\n' + eid_xml(ks=False) + '            <Contests>\n                <Contest>\n'
          '                    <ContestIdentifier Id="alle"/>\n                    <TotalVotes>\n')
    s += _selecties(tot_l, tot_k, "                        ")
    t = sum(tot_l.values())
    s += (f'                        <Cast>{int(t * 1.6)}</Cast>\n                        <TotalCounted>{t}</TotalCounted>\n'
          '                        <RejectedVotes ReasonCode="ongeldig">0</RejectedVotes>\n'
          '                        <RejectedVotes ReasonCode="blanco">0</RejectedVotes>\n'
          '                    </TotalVotes>\n')
    for kk, naam in KIESKRINGEN:
        lijst, kand = pk[kk]
        s += (f'                    <ReportingUnitVotes>\n                        <ReportingUnitIdentifier Id="HSB{kk}">{naam}</ReportingUnitIdentifier>\n'
              + _selecties(lijst, kand, "                        ")
              + f'                        <Cast>{sum(lijst.values())}</Cast>\n                        <TotalCounted>{sum(lijst.values())}</TotalCounted>\n'
              '                        <RejectedVotes ReasonCode="ongeldig">0</RejectedVotes>\n                        <RejectedVotes ReasonCode="blanco">0</RejectedVotes>\n'
              '                    </ReportingUnitVotes>\n')
    s += '                </Contest>\n            </Contests>\n        </Election>\n    </Count>\n</EML>\n'
    return s, tot_l


def uitslag(P, pk, tot_l):
    """Zetels per lijst(engroep) (D'Hondt) en de gekozenen per lijstnummer, met de berekening van app/lijstengroep.py."""
    z = gr.dhondt(tot_l, ZETELS)
    drempel = Fraction(sum(tot_l.values()), ZETELS) * DREMPEL / 100
    gekozen = {}
    for nr, _, eenheden in LIJSTEN:
        lijsten = []
        for idx, (kks, ps) in enumerate(eenheden):
            st = sum(pk[kk][0].get(nr, 0) for kk in kks if True and (nr, idx) in STEMMEN and kk in STEMMEN[(nr, idx)])
            ks = [lg.Kand(pos, sl, sum(STEMMEN[(nr, idx)][kk][pos - 1] for kk in kks)) for pos, sl in enumerate(ps, 1)]
            lijsten.append(lg.Lijst(idx, min(kks), sum(sum(STEMMEN[(nr, idx)][kk]) for kk in kks), ks))
        r = lg.verdeel(z[nr], lijsten, drempel, OF_GELIJK)
        volg = []
        for idx, gk in r.gekozen.items():
            for pos, grond in gk:
                sl = eenheden[idx][1][pos - 1]
                volg.append((grond, -r.groepsstemmen[sl], idx, pos, sl))
        gekozen[nr] = [(sl, grond == "P 15") for grond, _, _, _, sl in sorted(volg)]
    return z, gekozen, drempel


def u520(P, z, gekozen):
    s = kop("520").replace('<IssueDate>2026-02-11</IssueDate>\n', '')
    s += '    <Result>\n        <Election>\n' + eid_xml(ks=False) + '            <Contest>\n                <ContestIdentifier Id="alle"/>\n'
    for nr, naam, _ in LIJSTEN:
        if not z[nr]:
            continue
        s += (f'                <Selection>\n                    <AffiliationIdentifier Id="{nr}">\n                        <RegisteredName>{esc(naam)}</RegisteredName>\n'
              f'                    </AffiliationIdentifier>\n                    <Elected>yes</Elected>\n                </Selection>\n')
        for idx, (sl, voorkeur) in enumerate(gekozen[nr], 1):
            q, i = P[sl], "                        "
            s += (f'                <Selection>\n                    <Candidate>\n{i}<CandidateIdentifier Id="{idx}"/>\n' + naam_xml(q, i)
                  + f'{i}<Gender>{q["g"]}</Gender>\n{i}<QualifyingAddress>\n{i}    <xal:Locality>\n'
                  f'{i}        <xal:LocalityName>{q["woon"]}</xal:LocalityName>\n{i}    </xal:Locality>\n{i}</QualifyingAddress>\n'
                  f'                    </Candidate>\n                    <Ranking>{1 if voorkeur else 2}</Ranking>\n'
                  f'                    <Elected>yes</Elected>\n                </Selection>\n')
    return s + '            </Contest>\n        </Election>\n    </Result>\n</EML>\n'


def def110a():
    v = VERK
    parts = "".join(f"<kr:RegisteredParty><kr:RegisteredAppellation>{esc(n)}</kr:RegisteredAppellation></kr:RegisteredParty>"
                    for _, n, _ in LIJSTEN)
    kk = "".join(f'<kr:Region RegionNumber="{nr}" RegionCategory="KIESKRING"><kr:RegionName>{naam}</kr:RegionName>'
                 f'<kr:Committee CommitteeCategory="{"CSB" if nr == 1 else "HSB"}"/></kr:Region>' for nr, naam in KIESKRINGEN)
    return ('<?xml version="1.0" encoding="UTF-8"?><EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="110a" SchemaVersion="5">'
            '<TransactionId>1</TransactionId><kr:Schema Version="1.3.1"/><kr:CreationDateTime>2026-02-02T10:00:00</kr:CreationDateTime><ElectionEvent><EventIdentifier/><Election>'
            f'<ElectionIdentifier Id="{v["id"]}"><ElectionName>{v["naam"]}</ElectionName><ElectionCategory>PS</ElectionCategory>'
            f'<kr:ElectionSubcategory>PS2</kr:ElectionSubcategory><kr:ElectionDomain>{v["dom"]}</kr:ElectionDomain>'
            f'<kr:ElectionDate>{v["datum"]}</kr:ElectionDate><kr:NominationDate>{v["ks"]}</kr:NominationDate></ElectionIdentifier>'
            f'<Contest><ContestIdentifier Id="alle"/><VotingMethod>SPV</VotingMethod><MaxVotes>1</MaxVotes></Contest><kr:NumberOfSeats>{ZETELS}</kr:NumberOfSeats><kr:PreferenceThreshold>25</kr:PreferenceThreshold>'
            f'<kr:ElectionTree><kr:Region RegionNumber="98" RegionCategory="PROVINCIE"><kr:RegionName>{v["dom"]}</kr:RegionName></kr:Region>{kk}</kr:ElectionTree>'
            f'<kr:RegisteredParties>{parts}</kr:RegisteredParties></Election></ElectionEvent></EML>')


def main():
    P = personen()
    pk = per_kieskring()
    s510, tot_l = t510d(pk)
    z, gekozen, drempel = uitslag(P, pk, tot_l)
    files = {
        "Verkiezingsdefinitie_PS2027_Oostmark.eml.xml": def110a(),
        "Totaallijsten_PS2027_Oostmark.eml.xml": k230(P),
        "Totaaltelling_PS2027_Oostmark.eml.xml": s510,
        "Uitslag_PS2027_Oostmark.eml.xml": u520(P, z, gekozen),
    }
    os.makedirs(HIER, exist_ok=True)
    for n, x in files.items():
        with open(os.path.join(HIER, n), "w", encoding="utf-8") as f:
            f.write(x)
    print("zetels:", z, "drempel:", float(drempel))
    for nr in gekozen:
        print(nr, gekozen[nr])


if __name__ == "__main__":
    main()
