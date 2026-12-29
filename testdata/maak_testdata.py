"""Maakt een fictieve testset voor de gemeenteraad van Juinen (23 zetels).

De opbouw volgt de apps in het project:
- 110a zoals de Verkiezingsdefinitie-maker;
- 230c en 230b zoals de Kandidatenlijsten-maker (e-KS-opbouw: ShortCode, Contact/MailingAddress,
  Agent Role="H10" bij een kandidaat in het buitenland);
- 510d zoals de Uitslagen-generator (Abacus-opbouw);
- 520 zoals Abacus (alleen gekozenen; CandidateIdentifier Id = volgorde van verkiezing; Ranking 1/2).

Bijzonderheden om te testen:
- lijst 1 kandidaat 9 haalt de voorkeurdrempel en is gekozen;
- lijst 2 kandidaat 4 woont in België en heeft een gemachtigde;
- lijst 3 kandidaat 2 heeft geen Contact (geen correspondentieadres);
- lijst 4 kandidaat 3 heeft een correspondentieadres in een andere plaats en twee adresregels;
- lijst 5 heeft maar 3 kandidaten (lijstuitputting).
Alle personen en adressen zijn verzonnen.
"""
import os
import random
from xml.sax.saxutils import escape as esc

HIER = os.path.dirname(os.path.abspath(__file__))
R = random.Random(20260318)

VERK = dict(id="GR2026_Juinen", naam="Gemeenteraad Juinen 2026", cat="GR", sub="GR2", dom_id="0124", dom="Juinen",
            datum="2026-03-18", ks="2026-02-02")
ZETELS = 23
LIJSTEN = [(1, "Lokaal Vooruit", 12), (2, "Groen Dichtbij", 10), (3, "Burgerbelang", 8), (4, "Samen Sterk", 6), (5, "Nieuwe Koers", 3)]
VOOR = ["Anna", "Pieter", "Sanne", "Willem", "Fleur", "Daan", "Iris", "Joost", "Noor", "Bram", "Esther", "Koen", "Lotte", "Ruben",
        "Merel", "Thijs", "Femke", "Sander", "Roos", "Gijs", "Ilse", "Hugo", "Marit", "Teun", "Vera", "Lars", "Judith", "Wessel",
        "Tessa", "Stijn", "Ellen", "Jesse", "Kim", "Floris", "Nienke", "Olaf", "Hanneke", "Rik", "Sara"]
ACHTER = [("", "Brinkhorst"), ("van der", "Molenwaard"), ("", "Teeuwsen"), ("de", "Vlaskamp"), ("", "Oudenrijn"), ("", "Hazelbeek"),
          ("van", "Ommering"), ("", "Rietkamp"), ("ter", "Weide"), ("", "Zandbelt"), ("", "Klinkhamer"), ("van den", "Esker"),
          ("", "Wolthuis"), ("", "Dijkhof"), ("de", "Kroon"), ("", "Spanjaard"), ("", "Lindeboom"), ("van", "Heerde"),
          ("", "Mostert"), ("", "Gaasbeek"), ("", "Plantinga"), ("de", "Ridder"), ("", "Veltkamp"), ("", "Haverman"),
          ("van", "Loenen"), ("", "Bosschaart"), ("", "Kempers"), ("", "Nijboer"), ("", "Overdijk"), ("van der", "Sluis"),
          ("", "Terpstra"), ("", "Wesseling"), ("", "Boekhout"), ("de", "Hoop"), ("", "IJzerman"), ("", "Jongeling"),
          ("", "Kuperus"), ("", "Lammerts"), ("van", "Rossum")]
STRATEN = ["Kerkstraat", "Molenweg", "Lindenlaan", "Stationsweg", "Brinklaan", "Esdoornhof", "Havenstraat", "Veldweg"]


# voorkeurdrempel in procenten van de kiesdeler; bij de Eerste Kamer telt ook gelijk aan de drempel (U 15)
DREMPEL = 25
OF_GELIJK = False

def personen():
    out, i = {}, 0
    for nr, naam, n in LIJSTEN:
        lst = []
        for pos in range(1, n + 1):
            vn = VOOR[i % len(VOOR)]
            tv, an = ACHTER[i % len(ACHTER)]
            i += 1
            p = dict(pos=pos, vn=vn, ini=vn[0] + ".", tv=tv, an=an, g="female" if i % 2 else "male",
                     dob=f"{1950 + (i * 7) % 50}-{(i % 12) + 1:02d}-{(i * 3) % 28 + 1:02d}", woon="Juinen",
                     land=None, adres=dict(regels=[f"{STRATEN[i % len(STRATEN)]} {i + 2}"], pc=f"{9100 + i}{'AB' if i % 2 else 'KL'}",
                                            plaats="Juinen"), agent=None)
            out.setdefault(nr, []).append(p)
    # bijzonderheden
    b = out[2][3]; b.update(woon="Antwerpen", land="BE", adres=None,
                            agent=dict(ini="M.", vn="Marloes", tv="", an="Vreeswijk", adres=dict(regels=["Dorpsstraat 14"], pc="9123 CD", plaats="Juinen")))
    out[3][1]["adres"] = None
    out[4][2]["adres"] = dict(regels=["p/a Kantoor Voorstraat", "Voorstraat 88"], pc="9200 EF", plaats="Oosterwijk")
    return out


def shortcode(p, taken):
    base = "".join(ch for ch in (p["an"] + p["ini"]) if ch.isalpha())[:15]
    code, n = base, 1
    while code in taken:
        n += 1
        code = base[:15 - len(str(n))] + str(n)
    taken.add(code)
    return code


def kop(eid):
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:ds="http://www.w3.org/2000/09/xmldsig#" xmlns:kr="http://www.kiesraad.nl/extensions" '
            f'xmlns:xal="urn:oasis:names:tc:ciq:xsdschema:xAL:2.0" xmlns:xnl="urn:oasis:names:tc:ciq:xsdschema:xNL:2.0" Id="{eid}" SchemaVersion="5">\n'
            f'    <TransactionId>1</TransactionId>\n    <ManagingAuthority>\n        <AuthorityIdentifier Id="0124">Juinen</AuthorityIdentifier>\n'
            f'        <AuthorityAddress/>\n    </ManagingAuthority>\n    <IssueDate>2026-02-11</IssueDate>\n    <kr:Schema Version="1.3.1"/>\n'
            f'    <kr:CreationDateTime>2026-02-11T11:26:29.207+01:00</kr:CreationDateTime>\n')


def eid_xml(ind="            ", ks=True):
    """ElectionIdentifier. kr:NominationDate alleen in 110a en 230 (niet in 510 en 520, zoals de EML-validator vraagt)."""
    v = VERK
    return (f'{ind}<ElectionIdentifier Id="{v["id"]}">\n{ind}    <ElectionName>{v["naam"]}</ElectionName>\n'
            f'{ind}    <ElectionCategory>{v["cat"]}</ElectionCategory>\n{ind}    <kr:ElectionSubcategory>{v["sub"]}</kr:ElectionSubcategory>\n'
            f'{ind}    <kr:ElectionDomain Id="{v["dom_id"]}">{v["dom"]}</kr:ElectionDomain>\n{ind}    <kr:ElectionDate>{v["datum"]}</kr:ElectionDate>\n'
            + (f'{ind}    <kr:NominationDate>{v["ks"]}</kr:NominationDate>\n' if ks else '') + f'{ind}</ElectionIdentifier>\n')


def mail(a, ind):
    s = f"{ind}<Contact>\n{ind}    <MailingAddress>\n{ind}        <xal:Locality>\n"
    for r in a["regels"]:
        s += f"{ind}            <xal:AddressLine>{esc(r)}</xal:AddressLine>\n"
    s += (f"{ind}            <xal:LocalityName>{esc(a['plaats'])}</xal:LocalityName>\n{ind}            <xal:PostalCode>\n"
          f"{ind}                <xal:PostalCodeNumber>{a['pc']}</xal:PostalCodeNumber>\n{ind}            </xal:PostalCode>\n"
          f"{ind}        </xal:Locality>\n{ind}    </MailingAddress>\n{ind}</Contact>\n")
    return s


def k230(P, soort):
    taken = set()
    s = kop(soort) + "    <CandidateList>\n        <Election>\n" + eid_xml() + '            <Contest>\n                <ContestIdentifier Id="geen"/>\n'
    for nr, naam, n in LIJSTEN:
        s += (f'                <Affiliation>\n                    <AffiliationIdentifier Id="{nr}">\n                        <RegisteredName>{esc(naam)}</RegisteredName>\n'
              f'                    </AffiliationIdentifier>\n                    <Type>op zichzelf staande lijst</Type>\n'
              f'                    <kr:ListData PublishGender="true" PublicationLanguage="nl"/>\n')
        for p in P[nr]:
            i = "                        "
            s += "                    <Candidate>\n"
            if soort == "230c":
                s += f'{i}<CandidateIdentifier Id="{p["pos"]}" ShortCode="{shortcode(p, taken)}"/>\n'
            else:
                s += f'{i}<CandidateIdentifier Id="{p["pos"]}"/>\n'
            s += (f'{i}<CandidateFullName>\n{i}    <xnl:PersonName>\n{i}        <xnl:NameLine NameType="Initials">{p["ini"]}</xnl:NameLine>\n'
                  f'{i}        <xnl:FirstName>{p["vn"]}</xnl:FirstName>\n')
            if p["tv"]:
                s += f'{i}        <xnl:NamePrefix>{p["tv"]}</xnl:NamePrefix>\n'
            s += (f'{i}        <xnl:LastName>{esc(p["an"])}</xnl:LastName>\n{i}    </xnl:PersonName>\n{i}</CandidateFullName>\n'
                  f'{i}<DateOfBirth>{p["dob"]}</DateOfBirth>\n{i}<Gender>{p["g"]}</Gender>\n{i}<QualifyingAddress>\n')
            if p["land"]:
                s += (f'{i}    <xal:Country>\n{i}        <xal:CountryNameCode>{p["land"]}</xal:CountryNameCode>\n{i}        <xal:Locality>\n'
                      f'{i}            <xal:LocalityName>{p["woon"]}</xal:LocalityName>\n{i}        </xal:Locality>\n{i}    </xal:Country>\n')
            else:
                s += f'{i}    <xal:Locality>\n{i}        <xal:LocalityName>{p["woon"]}</xal:LocalityName>\n{i}    </xal:Locality>\n'
            s += f"{i}</QualifyingAddress>\n"
            if soort == "230c":
                if p["adres"]:
                    s += mail(p["adres"], i)
                elif p["agent"]:
                    a = p["agent"]
                    s += (f'{i}<Agent Role="H10">\n{i}    <AgentIdentifier>\n{i}        <AgentName>\n{i}            <xnl:PersonName>\n'
                          f'{i}                <xnl:NameLine NameType="Initials">{a["ini"]}</xnl:NameLine>\n{i}                <xnl:FirstName>{a["vn"]}</xnl:FirstName>\n'
                          f'{i}                <xnl:LastName>{a["an"]}</xnl:LastName>\n{i}            </xnl:PersonName>\n{i}        </AgentName>\n{i}    </AgentIdentifier>\n')
                    s += mail(a["adres"], i + "    ")
                    s += f'{i}    <kr:LivingAddress>\n{i}        <kr:LocalityName>{a["adres"]["plaats"]}</kr:LocalityName>\n{i}    </kr:LivingAddress>\n{i}</Agent>\n'
            s += "                    </Candidate>\n"
        s += "                </Affiliation>\n"
    return s + "            </Contest>\n        </Election>\n    </CandidateList>\n</EML>\n"


def stemmen(P):
    lijst = {1: 6900, 2: 4700, 3: 3300, 4: 1600, 5: 1500}
    kand = {}
    for nr, _, n in LIJSTEN:
        w = [(4 if i == 0 else 1.3) / (i + 1) ** 1.1 * (0.7 + R.random() * 0.6) for i in range(n)]
        if nr == 1:
            w[8] = 0.55  # voorkeurstemmen voor kandidaat 9
        tot = sum(w)
        vs = [int(lijst[nr] * x / tot) for x in w]
        vs[0] += lijst[nr] - sum(vs)
        for p, v in zip(P[nr], vs):
            kand[(nr, p["pos"])] = v
    return lijst, kand


def dhondt(lijst, zetels):
    z = {k: 0 for k in lijst}
    for _ in range(zetels):
        best = max(lijst, key=lambda k: (lijst[k] / (z[k] + 1), -k))
        z[best] += 1
    return z


def t510d(lijst, kand):
    s = kop("510d").replace('<IssueDate>2026-02-11</IssueDate>\n', '')
    s += ('    <Count>\n        <kr:CountingMethod MethodCode="decentrale stemopneming"/>\n        <EventIdentifier/>\n        <kr:Phase PhaseCode="eerste zitting"/>\n'
          '        <Election>\n' + eid_xml("            ", ks=False) + '            <Contests>\n                <Contest>\n'
          '                    <ContestIdentifier Id="geen"/>\n                    <TotalVotes>\n')
    for nr, naam, n in LIJSTEN:
        s += (f'                        <Selection>\n                            <AffiliationIdentifier Id="{nr}">\n'
              f'                                <RegisteredName>{esc(naam)}</RegisteredName>\n                            </AffiliationIdentifier>\n'
              f'                            <ValidVotes>{lijst[nr]}</ValidVotes>\n                        </Selection>\n')
        for pos in range(1, n + 1):
            s += (f'                        <Selection>\n                            <Candidate>\n                                <CandidateIdentifier Id="{pos}"/>\n'
                  f'                            </Candidate>\n                            <ValidVotes>{kand[(nr, pos)]}</ValidVotes>\n                        </Selection>\n')
    tot = sum(lijst.values())
    s += (f'                        <Cast>{int(tot * 1.8)}</Cast>\n                        <TotalCounted>{tot}</TotalCounted>\n'
          '                        <RejectedVotes ReasonCode="ongeldig">0</RejectedVotes>\n'
          '                        <RejectedVotes ReasonCode="blanco">0</RejectedVotes>\n'
          '                    </TotalVotes>\n                </Contest>\n            </Contests>\n        </Election>\n    </Count>\n</EML>\n')
    return s


def u520(P, lijst, kand, z):
    """520 zoals Abacus en OSV2020 hem maken (EML_NL): alleen lijsten met zetels en de gekozen kandidaten.
    CandidateIdentifier Id = volgorde van verkiezing; Ranking 1 = met voorkeurstemmen, 2 = op lijstvolgorde."""
    kd = sum(lijst.values()) / ZETELS
    drempel = kd * DREMPEL / 100
    s = kop("520").replace('<IssueDate>2026-02-11</IssueDate>\n', '')
    s += '    <Result>\n        <Election>\n' + eid_xml(ks=False) + '            <Contest>\n                <ContestIdentifier Id="geen"/>\n'
    for nr, naam, n in LIJSTEN:
        if not z[nr]:
            continue
        s += (f'                <Selection>\n                    <AffiliationIdentifier Id="{nr}">\n                        <RegisteredName>{esc(naam)}</RegisteredName>\n'
              f'                    </AffiliationIdentifier>\n                    <Elected>yes</Elected>\n                </Selection>\n')
        pos = list(range(1, n + 1))
        boven = sorted([p for p in pos if (kand[(nr, p)] >= drempel if OF_GELIJK else kand[(nr, p)] > drempel)], key=lambda p: (-kand[(nr, p)], p))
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
    parts = "".join(f"<kr:RegisteredParty><kr:RegisteredAppellation>{esc(n)}</kr:RegisteredAppellation></kr:RegisteredParty>" for _, n, _ in LIJSTEN)
    return ('<?xml version="1.0" encoding="UTF-8"?><EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="110a" SchemaVersion="5">'
            '<TransactionId>1</TransactionId><kr:Schema Version="1.3.1"/><kr:CreationDateTime>2026-02-02T10:00:00</kr:CreationDateTime>'
            '<ElectionEvent><EventIdentifier/><Election>'
            f'<ElectionIdentifier Id="{v["id"]}"><ElectionName>{v["naam"]}</ElectionName><ElectionCategory>GR</ElectionCategory>'
            f'<kr:ElectionSubcategory>GR2</kr:ElectionSubcategory><kr:ElectionDomain Id="{v["dom_id"]}">{v["dom"]}</kr:ElectionDomain>'
            f'<kr:ElectionDate>{v["datum"]}</kr:ElectionDate><kr:NominationDate>{v["ks"]}</kr:NominationDate></ElectionIdentifier>'
            f'<Contest><ContestIdentifier Id="geen"/><VotingMethod>SPV</VotingMethod><MaxVotes>1</MaxVotes></Contest><kr:NumberOfSeats>{ZETELS}</kr:NumberOfSeats><kr:PreferenceThreshold>25</kr:PreferenceThreshold>'
            f'<kr:ElectionTree><kr:Region RegionNumber="{int(v["dom_id"])}" RegionCategory="GEMEENTE"><kr:RegionName>{v["dom"]}</kr:RegionName>'
            '<kr:Committee CommitteeCategory="CSB"/></kr:Region></kr:ElectionTree>'
            f'<kr:RegisteredParties>{parts}</kr:RegisteredParties></Election></ElectionEvent></EML>')


def main():
    P = personen()
    lijst, kand = stemmen(P)
    z = dhondt(lijst, ZETELS)
    files = {
        "Verkiezingsdefinitie_GR2026_Juinen.eml.xml": def110a(),
        "Totaallijsten_GR2026_Juinen.eml.xml": k230(P, "230c"),
        "Kandidatenlijsten_GR2026_Juinen.eml.xml": k230(P, "230b"),
        "Totaaltelling_GR2026_Juinen.eml.xml": t510d(lijst, kand),
        "Uitslag_GR2026_Juinen.eml.xml": u520(P, lijst, kand, z),
    }
    # testdata/ voor de tests, app/voorbeeld/ voor de knop "Voorbeeld Juinen laden" in de app
    for map_ in (HIER, os.path.join(os.path.dirname(HIER), "app", "voorbeeld")):
        os.makedirs(map_, exist_ok=True)
        for n, x in files.items():
            with open(os.path.join(map_, n), "w", encoding="utf-8") as f:
                f.write(x)
    print("zetels:", z)


if __name__ == "__main__":
    main()
