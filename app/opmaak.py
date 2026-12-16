"""Eenvoudige opmaak voor sjablonen, en de standaardbrieven in die opmaak.

Een sjabloon is gewone tekst. Elke regel is een alinea. Verder:

    # Kop                  grote kop
    ## Kop                 kleine kop
    - tekst                opsommingsteken
    [ ] tekst              keuzevakje (☐), bijvoorbeeld op een antwoordformulier
    **vet**  *cursief*     binnen een regel
    ---                    nieuwe pagina
    [briefhoofd]           naam en adres van het CSB, adres van de ontvanger, datum, kenmerk, onderwerp
    [ondertekening]        "De voorzitter van het centraal stembureau," met de handtekening (als die aan staat) en de naam
    [ondertekening_tabel]  ondertekening zoals in de modellen W 1-1 tot en met W 1-3: plaats, datum, naam voorzitter en
                           handtekening (of een stippellijn) in twee kolommen
    {{veld}}               wordt bij het maken van het document ingevuld

Een lege regel geeft wat extra ruimte. Een regel die alleen uit een veld bestaat en leeg blijft,
valt weg (bijvoorbeeld de zin voor een gemachtigde als er geen gemachtigde is).
"""
from __future__ import annotations

import html
import io
import re
from dataclasses import dataclass, field

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Cm, Pt


@dataclass
class Tabel:
    """Waarde van een tabelveld: kolomkoppen, rijen en de breedte van de vaste kolommen in cm (None = rest)."""
    kop: list[str]
    rijen: list[list[str]] = field(default_factory=list)
    breedtes: list[float | None] = field(default_factory=list)

    def __str__(self) -> str:  # zo staat de tabel in tekst, als het veld midden in een zin staat
        return "\n".join("– " + ", ".join(c for c in r if c) for r in self.rijen)

    def __bool__(self) -> bool:
        return bool(self.rijen)


@dataclass
class Afbeelding:
    """Waarde van een afbeeldingsveld (zoals {{handtekening}}): een PNG, of None. Zonder afbeelding staat er `leeg`."""
    data: bytes | None = None
    breedte_cm: float = 4.5
    leeg: str = ""

    def __str__(self) -> str:
        return "[handtekening]" if self.data else self.leeg

    def __bool__(self) -> bool:
        return True  # een afbeeldingsveld laat zijn alinea nooit wegvallen


VELD = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")
INLINE = re.compile(r"(\*\*.+?\*\*|\*[^*\s][^*]*?\*)")
ONTVANGERS = {
    "benoemde": "De benoemde (correspondentieadres of gemachtigde)",
    "orgaan": "Het orgaan (griffie)",
    "geen": "Geen ontvanger (besluit, proces-verbaal)",
}

# ------------------------------------------------------------------ standaardsjablonen

STANDAARD = {
    "kennisgeving_benoemde": {
        "titel": "Kennisgeving van benoeming aan de benoemde (V 1)",
        "ontvanger": "benoemde",
        "tekst": """[briefhoofd]
{{aanhef}},
{{gemachtigde_zin}}
{{reden_benoeming}} Ik geef u hierbij kennis van uw benoeming tot lid van {{orgaan_naam}}. U was kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}).
## Neemt u de benoeming aan?
Laat dan uiterlijk op {{uiterste_datum}} schriftelijk weten dat u de benoeming aanneemt. Stuur uw bericht aan {{orgaan_voorzitter}}. U hebt hiervoor {{termijn_dagen}} dagen (artikel V 2 van de Kieswet).
Stuur bij uw bericht mee:
- een ondertekende verklaring met alle openbare betrekkingen die u bekleedt;
- een gewaarmerkt uittreksel uit de basisregistratie personen met uw woonplaats, geboortedatum en geboorteplaats, als u niet al lid bent van dit orgaan (artikel V 3 van de Kieswet).
{{onverenigbaar_zin}}
## Neemt u de benoeming niet aan?
Laat dit dan binnen dezelfde termijn schriftelijk weten aan de voorzitter van het centraal stembureau.
Hebt u op {{uiterste_datum}} niets laten weten, dan geldt de benoeming als niet aangenomen (artikel V 2, tweede lid, van de Kieswet).
Met vriendelijke groet,
[ondertekening]
---
# Antwoordformulier benoeming
Naam: {{kandidaat_naam}}, te {{kandidaat_woonplaats}}
Benoemd tot lid van {{orgaan_naam}} (lijst {{lijst_nr}}, {{lijst_naam}}). Kenmerk {{kenmerk}}.
[ ] Ik neem de benoeming aan. Ik stuur dit formulier met de stukken aan {{orgaan_voorzitter}}.
[ ] Ik neem de benoeming niet aan. Ik stuur dit formulier aan de voorzitter van het centraal stembureau.

Datum: ____________________      Handtekening: ______________________________
*Uiterlijk op {{uiterste_datum}} ontvangen.*""",
    },
    "kennisgeving_orgaan": {
        "titel": "Kennisgeving van benoeming aan het orgaan – geloofsbrief (V 1, derde lid)",
        "ontvanger": "orgaan",
        "tekst": """[briefhoofd]
Geachte voorzitter,
{{aanleiding}} Hierbij geef ik u kennis van de benoeming van {{kandidaat_naam}} te {{kandidaat_woonplaats}} tot lid van {{orgaan_naam}}. De benoemde was kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}).
{{tijdelijk_zin_orgaan}}
{{onverenigbaar_zin_orgaan}}
Deze kennisgeving geldt als geloofsbrief van de benoemde (artikel V 1, derde lid, van de Kieswet).
De benoemde moet uiterlijk op {{uiterste_datum}} laten weten of hij of zij de benoeming aanneemt. Wilt u mij laten weten of de benoeming is aangenomen en, na het onderzoek van de geloofsbrief, of de benoemde als lid is toegelaten (artikel V 2, derde lid, van de Kieswet)?
Met vriendelijke groet,
[ondertekening]""",
    },
}

_BESLUIT = """**{{csb_naam}}**
# <<titel>>
De voorzitter van het centraal stembureau voor de verkiezing van de leden van {{orgaan_naam}};
## Aanleiding
<<aanleiding>>
## {{kop_uitgesloten}}
{{inleiding_uitgesloten}}
{{tabel_uitgesloten}}
## Opvolger
{{lijstuitputting_zin}}
Volgens {{artikel_opvolging}} van de Kieswet komt {{kandidaat_naam}} te {{kandidaat_woonplaats}} thans in aanmerking voor benoeming.
{{tijdelijk_zin_besluit}}
## Besluit
**De voorzitter van het centraal stembureau verklaart {{kandidaat_naam}} te {{kandidaat_woonplaats}} benoemd tot lid van {{orgaan_naam}}.**
{{benoeming_geldt_zin}}
{{bekendmaking}}
[ondertekening_tabel]"""

for _code, _titel, _sjt, _aanl in [
    ("besluit_w1-1", "Benoemingsbesluit na niet aannemen benoeming (model W 1-1)",
     "Benoemingsbesluit in verband met het niet aannemen van een benoeming",
     "{{vertrokken_naam}} te {{vertrokken_woonplaats}}, kandidaat op lijst {{vertrokken_lijst_nr}} ({{vertrokken_lijst_naam}}), was benoemd "
     "tot lid van {{orgaan_naam}} en {{vacature_reden}}. Daardoor is een plaats open."),
    ("besluit_w1-2", "Benoemingsbesluit na niet toelaten als lid (model W 1-2)",
     "Benoemingsbesluit in verband met het niet toelaten van een benoemde als lid",
     "{{vertrokken_naam}} te {{vertrokken_woonplaats}}, kandidaat op lijst {{vertrokken_lijst_nr}} ({{vertrokken_lijst_naam}}), is niet als lid "
     "van {{orgaan_naam}} toegelaten. Daardoor is een plaats open."),
    ("besluit_w1-3", "Benoemingsbesluit na openvallen plaats (model W 1-3)",
     "Benoemingsbesluit in verband met het openvallen van een plaats",
     "In {{orgaan_naam}} is met ingang van {{vacature_datum}} een plaats opengevallen, omdat {{vertrokken_naam}} te "
     "{{vertrokken_woonplaats}}, gekozen op lijst {{vertrokken_lijst_nr}} ({{vertrokken_lijst_naam}}), {{vacature_reden}}."),
]:
    STANDAARD[_code] = {"titel": _titel, "ontvanger": "geen",
                        "tekst": _BESLUIT.replace("<<titel>>", _sjt).replace("<<aanleiding>>", _aanl)}

STANDAARD["besluit_x12"] = {
    "titel": "Oud benoemingsbesluit tijdelijke vervanging (X 12); sinds 1.18.0 geldt model W 1-3",
    "ontvanger": "geen",
    "tekst": """**{{csb_naam}}**
# Benoemingsbesluit tijdelijke vervanging
De voorzitter van het centraal stembureau voor de verkiezing van de leden van {{orgaan_naam}};
## Aanleiding
{{aanleiding}}
## {{kop_uitgesloten}}
{{inleiding_uitgesloten}}
{{tabel_uitgesloten}}
## Vervanger
Volgens artikel X 12 in samenhang met artikel W 1 van de Kieswet komt {{kandidaat_naam}} te {{kandidaat_woonplaats}}, kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}), thans in aanmerking voor benoeming als vervanger.
## Besluit
**De voorzitter van het centraal stembureau verklaart {{kandidaat_naam}} te {{kandidaat_woonplaats}} benoemd tot lid van {{orgaan_naam}} ter vervanging van {{vervangen_naam}}.**
Het lidmaatschap van de vervanger eindigt van rechtswege met ingang van {{vervanging_einde}} (artikel X 12, tweede lid, van de Kieswet). De benoemde moet binnen {{termijn_dagen}} dagen laten weten of hij of zij de benoeming aanneemt (artikel X 12, eerste lid).
{{bekendmaking}}
[ondertekening_tabel]""",
}

STANDAARD["mededeling_w7"] = {
    "titel": "Tekst voor de mededeling van de benoeming in het blad (W 7, eerste lid)",
    "ontvanger": "geen",
    "tekst": """# Benoeming lid {{orgaan_naam}}
De voorzitter van {{csb_naam}} maakt bekend dat bij besluit van {{besluit_datum}} {{kandidaat_naam}} te {{kandidaat_woonplaats}}, kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}), is benoemd tot lid van {{orgaan_naam}}{{tijdelijk_zin_mededeling}}.
De benoeming is nodig geworden omdat {{vertrokken_naam}} te {{vertrokken_woonplaats}} {{vacature_reden}}.
Deze mededeling wordt gedaan op grond van artikel W 7, eerste lid, van de Kieswet.
{{csb_plaats}}, {{datum}}
De voorzitter van {{csb_naam}},
{{voorzitter}}""",
}

STANDAARD["einde_vervanging"] = {
    "titel": "Brief aan de vervanger over het einde van de tijdelijke vervanging (X 12, tweede lid)",
    "ontvanger": "benoemde",
    "tekst": """[briefhoofd]
{{aanhef}},
{{gemachtigde_zin}}
Op {{benoeming_datum}} bent u benoemd tot lid van {{orgaan_naam}} ter vervanging van {{vervangen_naam}}, die tijdelijk ontslag had wegens {{tijdelijk_reden}}.
Uw lidmaatschap eindigt van rechtswege met ingang van {{vervanging_einde}} (artikel X 12, tweede lid, van de Kieswet). U hoeft daarvoor zelf geen ontslag te nemen. Op die dag herleeft het lidmaatschap van {{vervangen_naam}} (artikel X 10 van de Kieswet).
U blijft kandidaat op lijst {{lijst_nr}} ({{lijst_naam}}). Valt later een plaats open, dan kunt u opnieuw in aanmerking komen voor benoeming.
Met vriendelijke groet,
[ondertekening]""",
}

# Fictieve waarden voor het voorbeeld in de editor.
STANDAARD["verklaring_w2"] = {
    "titel": "Verklaring dat kandidaat niet in aanmerking wil komen voor benoeming (model W 2)",
    "ontvanger": "geen",
    "tekst": """# Verklaring dat kandidaat niet in aanmerking wil komen voor benoeming
*Model W 2 · artikel W 2 van de Kieswet*
Met dit formulier verklaart u dat u niet voor benoeming in aanmerking wilt komen. U kunt deze verklaring te allen tijde afleggen of weer intrekken.
## 1. Benoeming
Het gaat om de benoeming als lid van **{{orgaan_naam}}**.
## 2. Verklaring en ondertekening
Ik verklaar dat ik niet voor benoeming in aanmerking wil komen:
[ ] voor de vervulling van alle plaatsen die gedurende deze zittingsperiode van het vertegenwoordigend orgaan openvallen op of worden toegewezen aan **{{lijst_naam}}** (lijst {{lijst_nr}});
[ ] uitsluitend voor de vervulling van de plaats van **{{voormalig_lid}}**.
Kruis één mogelijkheid aan.
Naam: {{kandidaat_achternaam}}
Voorletters: {{kandidaat_voorletters}}
Woonplaats: {{kandidaat_woonplaats}}
Datum: ......................................................
Handtekening:
 
 
......................................................
## Terugsturen
Stuur de ondertekende verklaring aan {{csb_naam}}, {{csb_adres_regel}}. Vermeld het kenmerk {{kenmerk}}.""",
}

_BEROEP = """## Beroep
Ieder wiens belang rechtstreeks bij dit besluit is betrokken, kan beroep instellen bij de Afdeling bestuursrechtspraak van de Raad van State. Het beroepschrift moet binnen zes dagen na de dagtekening van {{publicatieblad}} waarin dit besluit is bekendgemaakt, zijn ingediend (artikel G 5 van de Kieswet)."""

STANDAARD["besluit_registratie_aanduiding"] = {
    "titel": "Besluit registratie aanduiding (register van aanduidingen)",
    "ontvanger": "geen",
    "tekst": """# Besluit registratie aanduiding
**{{csb_naam}}**
Het centraal stembureau voor de verkiezing van de leden van {{orgaan_naam}},
gelet op {{artikel_register}} van de Kieswet;
gezien het verzoek van de politieke groepering {{groepering}}, ontvangen op {{verzoek_datum}};
overwegende dat het verzoek voldoet aan de eisen van de Kieswet en dat er geen grond is om de registratie te weigeren;
## Besluit
De aanduiding **{{aanduiding}}** te registreren onder nummer {{aanduiding_nr}} in het register van aanduidingen voor de verkiezing van de leden van {{orgaan_naam}}.
{{logo_zin}}
Als gemachtigde is aangewezen {{gemachtigde}}{{pv_gemachtigde_zin}}.
Van dit besluit wordt mededeling gedaan aan de gemachtigde. Het wordt bekendgemaakt in {{publicatieblad}}.
""" + _BEROEP + """
{{csb_plaats}}, {{besluit_datum}}
[ondertekening]""",
}

STANDAARD["besluit_schrapping_aanduiding"] = {
    "titel": "Besluit schrapping aanduiding (register van aanduidingen)",
    "ontvanger": "geen",
    "tekst": """# Besluit schrapping aanduiding
**{{csb_naam}}**
Het centraal stembureau voor de verkiezing van de leden van {{orgaan_naam}},
gelet op {{artikel_register}}, zevende lid, onder {{schrap_letter}}, van de Kieswet;
overwegende dat {{schrap_grond}};
## Besluit
De aanduiding **{{aanduiding}}** (nummer {{aanduiding_nr}}) met ingang van {{geschrapt_op}} te schrappen uit het register van aanduidingen voor de verkiezing van de leden van {{orgaan_naam}}.
Het verzoek tot registratie en de bijbehorende stukken worden vernietigd zodra dit besluit onherroepelijk is.
Dit besluit wordt bekendgemaakt in {{publicatieblad}}.
""" + _BEROEP + """
{{csb_plaats}}, {{datum}}
[ondertekening]""",
}

STANDAARD["besluit_w4"] = {
    "titel": "Besluit dat geen opvolger kan worden benoemd (model W 4)",
    "ontvanger": "geen",
    "tekst": """**{{csb_naam}}**
# Besluit dat geen opvolger in een opengevallen plaats wordt benoemd
Het centraal stembureau voor de verkiezing van de leden van {{orgaan_naam}};
## Aanleiding
In {{orgaan_naam}} is met ingang van {{vacature_datum}} een plaats opengevallen, omdat {{vertrokken_naam}} te {{vertrokken_woonplaats}}, gekozen op lijst {{vertrokken_lijst_nr}} ({{vertrokken_lijst_naam}}), {{vacature_reden}}.
## Overwegingen
Op lijst {{vertrokken_lijst_nr}} ({{vertrokken_lijst_naam}}) komt geen kandidaat meer voor benoeming in aanmerking.
{{w4_overweging}}
## Besluit
**Het centraal stembureau stelt op grond van hoofdstuk W van de Kieswet vast dat er geen kandidaat beschikbaar is die in aanmerking komt voor benoeming in de opengevallen plaats van {{vertrokken_naam}} te {{vertrokken_woonplaats}}, en beslist dat geen opvolger kan worden benoemd (artikel W 4, tweede lid, van de Kieswet).**
Een afschrift van dit besluit gaat naar {{orgaan_naam}}.

{{csb_plaats}}, {{datum}}
[ondertekening]""",
}

STANDAARD["pv_loting_w5"] = {
    "titel": "Proces-verbaal loting bij lijstuitputting (W 5)",
    "ontvanger": "geen",
    "tekst": """**{{csb_naam}}**
# Proces-verbaal van de loting bij lijstuitputting
Het centraal stembureau voor de verkiezing van de leden van {{orgaan_naam}} heeft op {{loting_datum}}{{loting_tijd}} in een openbare zitting een loting gehouden (artikel W 5 van de Kieswet, in samenhang met de artikelen P 20 en P 22).
## Aanleiding
In {{orgaan_naam}} is met ingang van {{vacature_datum}} een plaats opengevallen, omdat {{vertrokken_naam}} te {{vertrokken_woonplaats}}, gekozen op lijst {{vertrokken_lijst_nr}} ({{vertrokken_lijst_naam}}), {{vacature_reden}}. Op die lijst komt geen kandidaat meer voor benoeming in aanmerking. Volgens artikel W 4, eerste lid, en artikel P 10 van de Kieswet gaat de plaats over op een andere lijst.
De volgende lijsten staan gelijk ({{loting_maatstaf}}): {{loting_lijsten}}.
## Uitkomst
Het lot is gevallen op **lijst {{naar_lijst_nr}} ({{naar_lijst_naam}})**. De opengevallen plaats wordt aan deze lijst toegekend.
{{loting_toelichting}}
## Aanwezig
{{loting_aanwezig}}

{{csb_plaats}}, {{loting_datum}}
[ondertekening]""",
}

VOORBEELDWAARDEN = {
    "csb_naam": "Centraal stembureau voor de verkiezing van de gemeenteraad van Juinen",
    "csb_adres": "Postbus 1\n9100 AA Juinen", "csb_plaats": "Juinen", "voorzitter": "J.A. Voorbeeld",
    "orgaan_naam": "de gemeenteraad van Juinen", "orgaan_voorzitter": "de voorzitter van de gemeenteraad van Juinen",
    "orgaan_adres": "Griffie\nPostbus 2\n9100 AB Juinen", "verkiezing_naam": "Gemeenteraad Juinen 2026",
    "verkiezingsdatum": "18 maart 2026", "datum": "23 maart 2026", "uiterste_datum": "2 april 2026", "termijn_dagen": "10",
    "kenmerk": "VOORBEELD-GR2026_Juinen-B0001", "onderwerp": "Benoeming tot lid van de gemeenteraad van Juinen",
    "adresblok": "A. Brinkhorst\nMolenweg 3\n9101 AB Juinen", "aanhef": "Geachte mevrouw Brinkhorst", "gemachtigde_zin": "",
    "kandidaat_naam": "A. Brinkhorst", "kandidaat_woonplaats": "Juinen", "lijst_nr": "1", "lijst_naam": "Lokaal Vooruit",
    "reden_benoeming": "Het centraal stembureau heeft op 23 maart 2026 de uitslag vastgesteld van de verkiezing van de leden "
                       "van de gemeenteraad van Juinen, gehouden op 18 maart 2026.",
    "aanleiding": "Het centraal stembureau heeft op 23 maart 2026 de uitslag vastgesteld van de verkiezing van de leden van "
                  "de gemeenteraad van Juinen, gehouden op 18 maart 2026.",
    "vertrokken_naam": "S. Teeuwsen", "vertrokken_woonplaats": "Juinen", "vacature_reden": "heeft ontslag genomen",
    "vacature_datum": "1 juni 2026", "kop_uitgesloten": "Kandidaten die buiten beschouwing blijven",
    "tekstblok_uitgesloten": "Volgens artikel W 2 van de Kieswet blijven de volgende kandidaten buiten beschouwing (met de "
                             "woonplaats zoals vermeld op de kandidatenlijst):\n– B. de Groot te Juinen, omdat deze heeft "
                             "verklaard niet in aanmerking te willen komen (W 2, eerste lid, onder f)",
    "tabel_uitgesloten": Tabel(["Nr.", "Naam", "Woonplaats", "Reden"], [
        ["1", "S. Teeuwsen", "Juinen", "Was lid en zijn of haar plaats moet nog worden vervuld (W 2, eerste lid, onder g)"],
        ["4", "B. de Groot", "Juinen", "Heeft verklaard niet in aanmerking te willen komen (W 2, eerste lid, onder f)"]],
        [1.1, 4.6, 3.4, None]),
    "inleiding_uitgesloten": "Volgens artikel W 2 van de Kieswet worden de volgende kandidaten buiten beschouwing gelaten voor "
                             "benoeming (waarbij als woonplaats is genoemd de plaats die staat vermeld op de kandidatenlijst):",
    "bekendmaking": "Van deze benoeming wordt terstond mededeling gedaan in het gemeenteblad (artikel W 7, eerste lid, van "
                    "de Kieswet). Een afschrift van dit besluit gaat naar de gemeenteraad van Juinen (artikel W 7, tweede lid).",
    "vervangen_naam": "M. Veltkamp", "vervangen_woonplaats": "Juinen", "tijdelijk_reden": "ziekte",
    "tijdelijk_ingang": "11 juni 2026", "vervanging_einde": "1 oktober 2026", "tijdelijk_zin_orgaan": "", "tijdelijk_zin_mededeling": "", "besluit_datum": "3 juni 2026", "onverenigbaar_zin": "", "onverenigbaar_zin_orgaan": "", "onverenigbare_functie": "",
    "benoeming_datum": "12 juni 2026",
    "kandidaat_voorletters": "A.", "kandidaat_achternaam": "Brinkhorst", "voormalig_lid": "S. Teeuwsen",
    "csb_adres_regel": "Postbus 1, 9100 AA Juinen",
    "tijdelijk_zin_besluit": "", "benoeming_geldt_zin": "", "tijdelijk_tot_en_met": "30 september 2026",
    "handtekening": Afbeelding(None), "handtekening_lijn": Afbeelding(None, leeg=".........................................."),
    "vertrokken_lijst_nr": "4", "vertrokken_lijst_naam": "Samen Sterk", "naar_lijst_nr": "2", "naar_lijst_naam": "Groen Dichtbij",
    "lijstuitputting_zin": "", "artikel_opvolging": "artikel W 1",
    "w4_overweging": "De gemeenteraad telt 23 leden. Artikel W 4, eerste lid, van de Kieswet geldt alleen voor een orgaan met "
                     "minder dan negentien leden; de plaats gaat daarom niet over op een andere lijst.",
    "loting_datum": "2 juni 2026", "loting_tijd": " om 10.00 uur", "loting_lijsten": "lijst 2 (Groen Dichtbij) en lijst 3 (Burgerbelang)",
    "loting_maatstaf": "gelijk overschot", "loting_toelichting": "", "loting_aanwezig": "J.A. Voorbeeld, voorzitter; P. Plaatsvervanger, lid",
    "aanduiding": "Lokaal Vooruit", "aanduiding_nr": "4", "statutaire_naam": "Vereniging Lokaal Vooruit Juinen",
    "groepering": "Vereniging Lokaal Vooruit Juinen, gevestigd te Juinen",
    "vestigingsplaats": "Juinen", "gemachtigde": "A. de Vries", "pv_gemachtigde_zin": ", met als plaatsvervangend gemachtigde B. Jansen",
    "verzoek_datum": "1 december 2025", "artikel_register": "artikel G 3",
    "publicatieblad": "het gemeenteblad", "logo_zin": "", "geschrapt_op": "25 maart 2026", "schrap_letter": "d",
    "schrap_grond": "bij de verkiezing van de leden van de gemeenteraad van Juinen van 18 maart 2026 geen geldige kandidatenlijst "
                    "is ingeleverd waarboven de aanduiding Lokaal Vooruit is geplaatst",
    "laatste_verkiezing": "de verkiezing van de leden van de gemeenteraad van Juinen van 18 maart 2026",
}

# ------------------------------------------------------------------ naar Word


def _document():
    d = Document()
    s = d.sections[0]
    s.page_height, s.page_width = Cm(29.7), Cm(21.0)
    s.left_margin = s.right_margin = Cm(2.5)
    s.top_margin, s.bottom_margin = Cm(2.0), Cm(2.0)
    st = d.styles["Normal"]
    st.font.name = "Arial"
    st.font.size = Pt(11)
    st.paragraph_format.space_after = Pt(6)
    st.paragraph_format.line_spacing = 1.15
    for kop, grootte in (("Heading 1", 14), ("Heading 2", 11.5)):
        h = d.styles[kop]
        h.font.name = "Arial"
        h.font.size = Pt(grootte)
        h.font.color.rgb = None
        rf = h.element.rPr.rFonts
        for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            rf.attrib.pop(qn(attr), None)
        h.paragraph_format.space_before = Pt(10)
        h.paragraph_format.space_after = Pt(2)
    voet = s.footer.paragraphs[0]
    voet.text = "{{csb_naam}} · kenmerk {{kenmerk}}"
    voet.runs[0].font.size = Pt(8)
    # het lege eerste alineaatje van een nieuw document gebruiken we niet
    return d


def _inline(p, tekst):
    """Voegt tekst toe met **vet** en *cursief*. Velden blijven binnen één stuk tekst."""
    for deel in INLINE.split(tekst):
        if not deel:
            continue
        if deel.startswith("**") and deel.endswith("**") and len(deel) > 4:
            p.add_run(deel[2:-2]).bold = True
        elif deel.startswith("*") and deel.endswith("*") and len(deel) > 2:
            p.add_run(deel[1:-1]).italic = True
        else:
            p.add_run(deel)


def _briefhoofd(d):
    p = d.add_paragraph()
    p.add_run("{{csb_naam}}").bold = True
    d.add_paragraph().add_run("{{csb_adres}}").font.size = Pt(9)
    d.add_paragraph()
    d.add_paragraph("{{adresblok}}")
    d.add_paragraph()
    t = d.add_table(rows=3, cols=2)
    for i, (a, b) in enumerate([("Datum", "{{datum}}"), ("Kenmerk", "{{kenmerk}}"), ("Onderwerp", "{{onderwerp}}")]):
        t.cell(i, 0).text = a
        t.cell(i, 1).text = b
        t.cell(i, 0).width = Cm(3)
        t.cell(i, 0).paragraphs[0].runs[0].font.size = Pt(9)
    d.add_paragraph()


def _ondertekening(d):
    d.add_paragraph("De voorzitter van het centraal stembureau,")
    d.add_paragraph("{{handtekening}}")
    d.add_paragraph("{{voorzitter}}")


ONDERTEKENING_TABEL = [("Plaats:", "{{csb_plaats}}"), ("Datum:", "{{datum}}"), ("Naam voorzitter:", "{{voorzitter}}"),
                       ("Handtekening:", "{{handtekening_lijn}}")]


def _ondertekening_tabel(d):
    d.add_paragraph()
    t = d.add_table(rows=len(ONDERTEKENING_TABEL), cols=2)
    t.autofit = False
    for i, (a, b) in enumerate(ONDERTEKENING_TABEL):
        t.cell(i, 0).text = a
        t.cell(i, 1).text = b
        for c, w in ((0, Cm(3.6)), (1, Cm(9))):
            t.cell(i, c).width = w
            p = t.cell(i, c).paragraphs[0]
            p.paragraph_format.space_after = Pt(6)
    for kol, w in zip(t.columns, (Cm(3.6), Cm(9)), strict=True):
        kol.width = w


def naar_docx(tekst: str) -> bytes:
    d = _document()
    nieuwe_pagina = False
    for regel in (tekst or "").replace("\r\n", "\n").split("\n"):
        r = regel.rstrip()
        if r.strip() == "---":
            nieuwe_pagina = True
            continue
        if r.strip() == "[briefhoofd]":
            _briefhoofd(d)
            continue
        if r.strip() == "[ondertekening_tabel]":
            _ondertekening_tabel(d)
            continue
        if r.strip() == "[ondertekening]":
            _ondertekening(d)
            continue
        if r.startswith("## "):
            p = d.add_heading(level=2)
            _inline(p, r[3:])
        elif r.startswith("# "):
            p = d.add_heading(level=1)
            _inline(p, r[2:])
        elif r.startswith("- "):
            p = d.add_paragraph(style="List Bullet")
            _inline(p, r[2:])
        elif r.startswith("[ ] "):
            p = d.add_paragraph()
            _inline(p, "☐  " + r[4:])
        else:
            p = d.add_paragraph()
            _inline(p, r)
        if nieuwe_pagina:
            p.paragraph_format.page_break_before = True
            nieuwe_pagina = False
    # eerste lege alinea (van het standaarddocument) weghalen als die er is
    body = d.element.body
    eerste = body[0] if len(body) else None
    if eerste is not None and eerste.tag == qn("w:p") and not "".join(eerste.itertext()).strip():
        body.remove(eerste)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def velden_in(tekst: str) -> list[str]:
    extra = []
    if "[briefhoofd]" in tekst:
        extra += ["csb_naam", "csb_adres", "adresblok", "datum", "kenmerk", "onderwerp"]
    if "[ondertekening]" in tekst:
        extra += ["voorzitter"]
    return sorted(set(VELD.findall(tekst)) | set(extra) | {"csb_naam", "kenmerk"})


# ------------------------------------------------------------------ voorbeeld als HTML


def _html_inline(tekst, waarden):
    uit = html.escape(tekst)
    uit = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", uit)
    uit = re.sub(r"\*([^*\s][^*]*?)\*", r"<em>\1</em>", uit)

    def veld(m):
        k = m.group(1)
        if k in waarden:
            return '<mark title="{{%s}}">%s</mark>' % (k, html.escape(str(waarden[k])).replace("\n", "<br>"))
        return '<span class="onbekend-veld" title="Onbekend veld">{{%s}}</span>' % html.escape(k)
    return re.sub(r"\{\{\s*([a-z0-9_]+)\s*\}\}", veld, uit)


def naar_html(tekst: str, waarden: dict | None = None) -> str:
    """Voorbeeld van het document, met de velden ingevuld (gemarkeerd)."""
    w = VOORBEELDWAARDEN if waarden is None else waarden
    delen = []
    lijst_open = False
    for regel in (tekst or "").replace("\r\n", "\n").split("\n"):
        r = regel.rstrip()
        if not r.startswith("- ") and lijst_open:
            delen.append("</ul>")
            lijst_open = False
        alleen = VELD.fullmatch(r.strip())
        if alleen and not str(w.get(alleen.group(1), "x")).strip():
            continue  # valt weg, net als in het document
        if alleen and isinstance(w.get(alleen.group(1)), Tabel):
            t = w[alleen.group(1)]
            delen.append('<table class="vb-tabel" title="{{%s}}"><tr>%s</tr>%s</table>' % (
                alleen.group(1), "".join("<th>%s</th>" % html.escape(k) for k in t.kop),
                "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % html.escape(str(c)) for c in rij) for rij in t.rijen)))
            continue
        if r.strip() == "---":
            delen.append('<hr class="pagina" title="Nieuwe pagina">')
        elif r.strip() == "[briefhoofd]":
            delen.append('<div class="vb-briefhoofd"><p><strong>%s</strong><br><small>%s</small></p><p>%s</p>'
                         '<table><tr><td>Datum</td><td>%s</td></tr><tr><td>Kenmerk</td><td>%s</td></tr>'
                         '<tr><td>Onderwerp</td><td>%s</td></tr></table></div>' % tuple(
                             _html_inline("{{%s}}" % k, w) for k in ("csb_naam", "csb_adres", "adresblok", "datum", "kenmerk", "onderwerp")))
        elif r.strip() == "[ondertekening]":
            delen.append("<p>De voorzitter van het centraal stembureau,</p><p>%s</p><p>%s</p>" % (
                _html_inline("{{handtekening}}", w) or "&nbsp;", _html_inline("{{voorzitter}}", w)))
        elif r.strip() == "[ondertekening_tabel]":
            delen.append('<table class="vb-ondertekening">%s</table>' % "".join(
                "<tr><td>%s</td><td>%s</td></tr>" % (html.escape(a), _html_inline(b, w)) for a, b in ONDERTEKENING_TABEL))
        elif r.startswith("## "):
            delen.append("<h4>%s</h4>" % _html_inline(r[3:], w))
        elif r.startswith("# "):
            delen.append("<h3>%s</h3>" % _html_inline(r[2:], w))
        elif r.startswith("- "):
            if not lijst_open:
                delen.append("<ul>")
                lijst_open = True
            delen.append("<li>%s</li>" % _html_inline(r[2:], w))
        elif r.startswith("[ ] "):
            delen.append("<p>☐ %s</p>" % _html_inline(r[4:], w))
        elif not r.strip():
            delen.append('<p class="leeg">&nbsp;</p>')
        else:
            delen.append("<p>%s</p>" % _html_inline(r, w))
    if lijst_open:
        delen.append("</ul>")
    delen.append('<p class="vb-voet">%s</p>' % _html_inline("{{csb_naam}} · kenmerk {{kenmerk}}", w))
    return "\n".join(delen)
