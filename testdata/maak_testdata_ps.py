"""Fictieve testset voor provinciale staten met twee kieskringen (PS2027_Zuidwold, 39 zetels).

Opbouw zoals e-KS en Abacus:
- 110a met twee kieskringen;
- 230c met een Contest per kieskring. Een stel gelijkluidende lijsten staat in kieskring 2 met verwijzingen
  (<CandidateIdentifier Id="n"><ShortCode>…</ShortCode></CandidateIdentifier>);
- 510d met een Contest "alle" (het totaal);
- 520 zoals Abacus (alleen gekozenen, Id = volgorde van verkiezing).

Lijsten:
- 1, 2, 3 en 4: stel gelijkluidende lijsten in kieskring 1 en 2;
- 5: alleen in kieskring 2 (op zichzelf staande lijst);
- lijst 2 kandidaat 7 haalt met voorkeurstemmen een zetel.
Alle personen en adressen zijn verzonnen.
"""
import os
import random
import sys
from xml.sax.saxutils import escape as esc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import maak_testdata as gr  # noqa: E402

HIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ps")
R = random.Random(20270317)
VERK = dict(id="PS2027_Zuidwold", naam="Verkiezing van de provinciale staten van Zuidwold 2027", cat="PS", sub="PS2",
            dom_id="", dom="Zuidwold", datum="2027-03-17", ks="2027-02-01")
ZETELS = 39
KIESKRINGEN = [(1, "Noordstad"), (2, "Zuidhaven")]
LIJSTEN = [(1, "Provinciaal Belang", 14, [1, 2]), (2, "Groen Zuidwold", 12, [1, 2]), (3, "Liberaal Zuidwold", 10, [1, 2]),
           (4, "Samen Zuidwold", 8, [1, 2]), (5, "Zuidhavens Belang", 5, [2])]
VOOR = gr.VOOR[::-1]
ACHTER = gr.ACHTER[5:] + gr.ACHTER[:5]


def personen():
    out, i = {}, 0
    for nr, _, n, _ in LIJSTEN:
        for pos in range(1, n + 1):
            vn = VOOR[i % len(VOOR)]
            tv, an = ACHTER[i % len(ACHTER)]
            i += 1
            out.setdefault(nr, []).append(dict(
                pos=pos, vn=vn, ini=vn[0] + ".", tv=tv, an=an + ("" if i < len(ACHTER) else "-" + ACHTER[(i * 3) % len(ACHTER)][1]),
                g="female" if i % 2 else "male", dob=f"{1955 + (i * 5) % 45}-{(i % 12) + 1:02d}-{(i * 7) % 28 + 1:02d}",
                woon=KIESKRINGEN[i % 2][1], land=None, agent=None,
                adres=dict(regels=[f"{gr.STRATEN[i % len(gr.STRATEN)]} {i + 10}"], pc=f"{5100 + i}{'CD' if i % 2 else 'GH'}",
                           plaats=KIESKRINGEN[i % 2][1])))
    return out


def eid_xml(ind="            ", ks=True):
    v = VERK
    return (f'{ind}<ElectionIdentifier Id="{v["id"]}">\n{ind}    <ElectionName>{v["naam"]}</ElectionName>\n'
            f'{ind}    <ElectionCategory>PS</ElectionCategory>\n{ind}    <kr:ElectionSubcategory>PS2</kr:ElectionSubcategory>\n'
            f'{ind}    <kr:ElectionDomain>{v["dom"]}</kr:ElectionDomain>\n{ind}    <kr:ElectionDate>{v["datum"]}</kr:ElectionDate>\n'
            + (f'{ind}    <kr:NominationDate>{v["ks"]}</kr:NominationDate>\n' if ks else "") + f'{ind}</ElectionIdentifier>\n')


def kop(eid):
    return gr.kop(eid).replace('<AuthorityIdentifier Id="0124">Juinen</AuthorityIdentifier>',
                               '<AuthorityIdentifier Id="CSB">Zuidwold</AuthorityIdentifier>')


def k230(P):
    taken, gezien = set(), {}
    s = kop("230c") + "    <CandidateList>\n        <Election>\n" + eid_xml()
    for kk, kknaam in KIESKRINGEN:
        s += (f'            <Contest>\n                <ContestIdentifier Id="{kk}">\n                    <ContestName>{kknaam}</ContestName>\n'
              '                </ContestIdentifier>\n')
        for nr, naam, n, kks in LIJSTEN:
            if kk not in kks:
                continue
            soort = "stel gelijkluidende lijsten" if len(kks) > 1 else "op zichzelf staande lijst"
            s += (f'                <Affiliation>\n                    <AffiliationIdentifier Id="{nr}">\n'
                  f'                        <RegisteredName>{esc(naam)}</RegisteredName>\n                    </AffiliationIdentifier>\n'
                  f'                    <Type>{soort}</Type>\n')
            if len(kks) > 1:
                s += f'                    <kr:ListData BelongsToSet="{nr}" PublishGender="true" PublicationLanguage="nl"/>\n'
            else:
                s += '                    <kr:ListData PublishGender="true" PublicationLanguage="nl"/>\n'
            for p in P[nr]:
                i = "                        "
                s += "                    <Candidate>\n"
                if (nr, p["pos"]) in gezien:
                    s += (f'{i}<CandidateIdentifier Id="{p["pos"]}">\n{i}    <ShortCode>{gezien[(nr, p["pos"])]}</ShortCode>\n'
                          f'{i}</CandidateIdentifier>\n                    </Candidate>\n')
                    continue
                code = gr.shortcode(p, taken)
                gezien[(nr, p["pos"])] = code
                s += (f'{i}<CandidateIdentifier Id="{p["pos"]}" ShortCode="{code}"/>\n{i}<CandidateFullName>\n{i}    <xnl:PersonName>\n'
                      f'{i}        <xnl:NameLine NameType="Initials">{p["ini"]}</xnl:NameLine>\n{i}        <xnl:FirstName>{p["vn"]}</xnl:FirstName>\n')
                if p["tv"]:
                    s += f'{i}        <xnl:NamePrefix>{p["tv"]}</xnl:NamePrefix>\n'
                s += (f'{i}        <xnl:LastName>{esc(p["an"])}</xnl:LastName>\n{i}    </xnl:PersonName>\n{i}</CandidateFullName>\n'
                      f'{i}<DateOfBirth>{p["dob"]}</DateOfBirth>\n{i}<Gender>{p["g"]}</Gender>\n{i}<QualifyingAddress>\n'
                      f'{i}    <xal:Locality>\n{i}        <xal:LocalityName>{p["woon"]}</xal:LocalityName>\n{i}    </xal:Locality>\n'
                      f'{i}</QualifyingAddress>\n' + gr.mail(p["adres"], i) + "                    </Candidate>\n")
            s += "                </Affiliation>\n"
        s += "            </Contest>\n"
    return s + "        </Election>\n    </CandidateList>\n</EML>\n"


def stemmen(P):
    lijst = {1: 61000, 2: 47000, 3: 39000, 4: 21000, 5: 9000}
    kand = {}
    for nr, _, n, _ in LIJSTEN:
        w = [(4 if i == 0 else 1.3) / (i + 1) ** 1.1 * (0.7 + R.random() * 0.6) for i in range(n)]
        if nr == 2:
            w[6] = 0.6  # voorkeurstemmen voor kandidaat 7
        tot = sum(w)
        vs = [int(lijst[nr] * x / tot) for x in w]
        vs[0] += lijst[nr] - sum(vs)
        for p, v in zip(P[nr], vs):
            kand[(nr, p["pos"])] = v
    return lijst, kand


def t510d(lijst, kand):
    s = kop("510d").replace('<IssueDate>2026-02-11</IssueDate>\n', '')
    s += ('    <Count>\n        <kr:CountingMethod MethodCode="decentrale stemopneming"/>\n        <EventIdentifier/>\n'
          '        <Election>\n' + eid_xml("            ", ks=False) + '            <Contests>\n                <Contest>\n'
          '                    <ContestIdentifier Id="alle"/>\n                    <TotalVotes>\n')
    for nr, naam, n, _ in LIJSTEN:
        s += (f'                        <Selection>\n                            <AffiliationIdentifier Id="{nr}">\n'
              f'                                <RegisteredName>{esc(naam)}</RegisteredName>\n                            </AffiliationIdentifier>\n'
              f'                            <ValidVotes>{lijst[nr]}</ValidVotes>\n                        </Selection>\n')
        for pos in range(1, n + 1):
            s += (f'                        <Selection>\n                            <Candidate>\n                                <CandidateIdentifier Id="{pos}"/>\n'
                  f'                            </Candidate>\n                            <ValidVotes>{kand[(nr, pos)]}</ValidVotes>\n                        </Selection>\n')
    tot = sum(lijst.values())
    s += (f'                        <Cast>{int(tot * 1.7)}</Cast>\n                        <TotalCounted>{tot}</TotalCounted>\n'
          '                        <RejectedVotes ReasonCode="ongeldig">0</RejectedVotes>\n'
          '                        <RejectedVotes ReasonCode="blanco">0</RejectedVotes>\n'
          '                    </TotalVotes>\n                </Contest>\n            </Contests>\n        </Election>\n    </Count>\n</EML>\n')
    return s


def u520(P, lijst, kand, z):
    drempel = sum(lijst.values()) / ZETELS * 0.25
    s = kop("520").replace('<IssueDate>2026-02-11</IssueDate>\n', '')
    s += '    <Result>\n        <Election>\n' + eid_xml(ks=False) + '            <Contest>\n                <ContestIdentifier Id="alle"/>\n'
    for nr, naam, n, _ in LIJSTEN:
        if not z[nr]:
            continue
        s += (f'                <Selection>\n                    <AffiliationIdentifier Id="{nr}">\n                        <RegisteredName>{esc(naam)}</RegisteredName>\n'
              f'                    </AffiliationIdentifier>\n                    <Elected>yes</Elected>\n                </Selection>\n')
        pos = list(range(1, n + 1))
        boven = sorted([p for p in pos if kand[(nr, p)] > drempel], key=lambda p: (-kand[(nr, p)], p))
        volg = (boven + [p for p in pos if p not in boven])[:z[nr]]
        for idx, p in enumerate(volg, 1):
            q = P[nr][p - 1]
            i = "                        "
            s += (f'                <Selection>\n                    <Candidate>\n{i}<CandidateIdentifier Id="{idx}"/>\n'
                  f'{i}<CandidateFullName>\n{i}    <xnl:PersonName>\n{i}        <xnl:NameLine NameType="Initials">{q["ini"]}</xnl:NameLine>\n'
                  f'{i}        <xnl:FirstName>{q["vn"]}</xnl:FirstName>\n')
            if q["tv"]:
                s += f'{i}        <xnl:NamePrefix>{q["tv"]}</xnl:NamePrefix>\n'
            s += (f'{i}        <xnl:LastName>{esc(q["an"])}</xnl:LastName>\n{i}    </xnl:PersonName>\n{i}</CandidateFullName>\n'
                  f'{i}<Gender>{q["g"]}</Gender>\n{i}<QualifyingAddress>\n{i}    <xal:Locality>\n'
                  f'{i}        <xal:LocalityName>{q["woon"]}</xal:LocalityName>\n{i}    </xal:Locality>\n{i}</QualifyingAddress>\n'
                  f'                    </Candidate>\n                    <Ranking>{1 if p in boven else 2}</Ranking>\n'
                  f'                    <Elected>yes</Elected>\n                </Selection>\n')
    return s + '            </Contest>\n        </Election>\n    </Result>\n</EML>\n'


def def110a():
    v = VERK
    parts = "".join(f"<kr:RegisteredParty><kr:RegisteredAppellation>{esc(n)}</kr:RegisteredAppellation></kr:RegisteredParty>"
                    for _, n, _, _ in LIJSTEN)
    kk = "".join(f'<kr:Region RegionNumber="{nr}" RegionCategory="KIESKRING"><kr:RegionName>{naam}</kr:RegionName>'
                 f'<kr:Committee CommitteeCategory="{"CSB" if nr == 1 else "HSB"}"/></kr:Region>' for nr, naam in KIESKRINGEN)
    return ('<?xml version="1.0" encoding="UTF-8"?><EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="110a" SchemaVersion="5">'
            '<TransactionId>1</TransactionId><kr:Schema Version="1.3.1"/><kr:CreationDateTime>2026-02-02T10:00:00</kr:CreationDateTime><ElectionEvent><EventIdentifier/><Election>'
            f'<ElectionIdentifier Id="{v["id"]}"><ElectionName>{v["naam"]}</ElectionName><ElectionCategory>PS</ElectionCategory>'
            f'<kr:ElectionSubcategory>PS2</kr:ElectionSubcategory><kr:ElectionDomain>{v["dom"]}</kr:ElectionDomain>'
            f'<kr:ElectionDate>{v["datum"]}</kr:ElectionDate><kr:NominationDate>{v["ks"]}</kr:NominationDate></ElectionIdentifier>'
            f'<Contest><ContestIdentifier Id="alle"/><VotingMethod>SPV</VotingMethod><MaxVotes>1</MaxVotes></Contest><kr:NumberOfSeats>{ZETELS}</kr:NumberOfSeats><kr:PreferenceThreshold>25</kr:PreferenceThreshold>'
            f'<kr:ElectionTree><kr:Region RegionNumber="99" RegionCategory="PROVINCIE"><kr:RegionName>{v["dom"]}</kr:RegionName></kr:Region>{kk}</kr:ElectionTree>'
            f'<kr:RegisteredParties>{parts}</kr:RegisteredParties></Election></ElectionEvent></EML>')


def main():
    P = personen()
    lijst, kand = stemmen(P)
    z = gr.dhondt(lijst, ZETELS)
    files = {
        "Verkiezingsdefinitie_PS2027_Zuidwold.eml.xml": def110a(),
        "Totaallijsten_PS2027_Zuidwold.eml.xml": k230(P),
        "Totaaltelling_PS2027_Zuidwold.eml.xml": t510d(lijst, kand),
        "Uitslag_PS2027_Zuidwold.eml.xml": u520(P, lijst, kand, z),
    }
    os.makedirs(HIER, exist_ok=True)
    for n, x in files.items():
        with open(os.path.join(HIER, n), "w", encoding="utf-8") as f:
            f.write(x)
    print("zetels:", z)


if __name__ == "__main__":
    main()
