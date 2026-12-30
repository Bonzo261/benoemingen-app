# Wijzigingen

## 1.32.1 – 30-12-2026
- Testdata: alle voorbeeldsets (TK, EK, EP, PS, PS met lijstengroep, AB, kiescollege en eilandsraad) komen nu foutloos door de validator van de Kiesraad, net als de set van Juinen. Wat er veranderde: de verkiezingsdefinitie (110a) heeft stemwijze en aanmaakmoment, de telling (510d) de officiële telmethode ("decentrale stemopneming") en ongeldige en blanco stemmen, de uitslag (520) geen kandidaatstellingsdatum meer, en een kandidaat die op meer lijsten staat, staat in de totaallijst (230c) één keer volledig en daarna als verwijzing, zoals e-KS dat doet.
- Ook kloppen nu de codes: waterschap Lage Venen heeft nummer 29 en het centraal stembureau als autoriteit, het kiescollege heet KC2027_Niet_ingezetenen (subcategorie KCNI, nummer 16) en de eilandsraad heeft subcategorie ER1.
- Eén punt wijkt bewust af: de voorkeurdrempel van het kiescollege niet-ingezetenen (25%, 25 leden) en de eilandsraad van Bonaire (50%, 9 zetels) volgt artikel P 15 Kieswet. De validator verwacht hier andere waarden; die vraag ligt bij de Kiesraad.
- Aan de app zelf verandert niets.

## 1.32.0 – 29-12-2026
- Ontslag tijdens tijdelijk ontslag: legt een lid met tijdelijk ontslag (zwangerschap en bevalling of ziekte) ontslag neer, dan gaat dat ontslag in op de dag waarop het lidmaatschap herleeft. Tijdens het tijdelijk ontslag is het geen lid (artikel X 10), en artikel X 2 spreekt van een lid dat ontslag neemt; de toelichting bij de wet gaat ook uit van ontslag met ingang van die dag. Tot dan blijft de vervanger. Op die dag maakt de app de vacature; de oud-vervanger komt dan als eerste in aanmerking.
- Wie de wet anders uitlegt, kan het vinkje "Toch nu een vaste vacature maken" zetten; dan werkt het zoals eerder. Overlijden en einde lidmaatschap gaan altijd meteen in.
- Op de pagina van het lid staat "ontslag per" met de datum waarop het ontslag ingaat.

## 1.31.0 – 29-12-2026
- Termijnen in je eigen agenda: "In agenda zetten" bij een open benoeming (laatste dag om aan te nemen), een opengevallen plaats (laatste dag om te benoemen) en een tijdelijke vervanging (dag waarop het lidmaatschap herleeft). Ook op het overzicht. Je downloadt een afspraak (.ics) voor Outlook of een andere agenda, met een herinnering twee dagen eerder en een link terug naar Zetelwacht.
- Bewust geen abonnement op een agenda (feed) en geen e-mail: daarvoor zouden persoonsgegevens buiten de app moeten, en een feed werkt niet als Zetelwacht achter de firewall draait.

## 1.30.0 – 29-12-2026
- Vier ogen, niet verplicht: leg een document ter controle voor aan een collega, of aan iedere collega met toegang tot het orgaan. Dat kan op de nieuwe pagina van het document en voor meer documenten tegelijk bij Documenten op de pagina van de periode.
- De collega zet er "akkoord" of een opmerking bij. Wie het document maakte of voorlegde, kan het zelf niet goedkeuren. Verzoeken en opmerkingen staan bij de meldingen op het overzicht, onder "Nakijken (vier ogen)".
- In de lijsten met documenten staat de stand: ter controle, nagekeken of opmerking. Op de pagina van een document zonder controle staat een tip.
- Tweestapsverificatie met een authenticator-app (TOTP), met tien herstelcodes. Iedere gebruiker kan het zelf aanzetten via zijn naam rechtsboven. De applicatiebeheerder kan het verplicht stellen voor iedereen, en het uitzetten voor wie zijn telefoon kwijt is. Noodgreep op de server: `python -m app.auth tweestaps-uit <gebruikersnaam>`.
- Nieuwe afhankelijkheid: segno, voor de QR-code.
- De downloadknoppen bij Documenten versturen het formulier nu als POST (met de beveiligingscode); de oude links blijven werken.

## 1.29.1 – 29-12-2026
- Voorbeeld- en testbestanden van Juinen zijn nu geldig volgens de EML-validator, ook in de strikte stand: de verkiezingsdefinitie heeft VotingMethod en MaxVotes, de telling de juiste telmethode en het aantal blanco en ongeldige stemmen, en de totaaltelling en uitslag geen kandidaatstellingsdatum meer.
- Juinen heeft nu gemeentecode 0124, zoals in de andere EML-tools (eerder 9999). Een bestaand voorbeeldorgaan wordt vanzelf omgezet.

## 1.29.0 – 29-12-2026
- Kandidaatpagina rustiger. Bovenaan een balk "Nu" met de stand (lid sinds, benoemd en uiterste datum, tijdelijk ontslag, lid tot de toelating van de opvolger), het adres voor brieven en wat er speelt voor de opvolging.
- "Wat wil je doen?": knoppen voor Plaats valt open, Tijdelijk ontslag, Document maken en de Tussentijdse benoeming. Een knop klapt het formulier open; de andere blijven dicht.
- Een open benoeming (aannemen, toelaten) staat bovenaan met de knoppen. De termijn om aan te nemen staat er alleen nog zolang de benoeming open is.
- Geschiedenis als tijdlijn (benoemingen, besluiten, tijdelijk ontslag, mededeling W 7). Naam en adres in één blok; onverenigbare functie, verklaring W 2, niet benoembaar en overleden samen in "Voor opvolging", dat vanzelf openklapt als er iets is vastgelegd.

## 1.28.0 – 29-12-2026
- Aankomende verkiezing (register van aanduidingen): deelname en lijstnummers overnemen uit de kandidatenlijsten (EML 230b of 230c uit e-KS, of een zip met de bestanden per kieskring). Aanduidingen uit het register worden aangevinkt met het lijstnummer; lijsten die er niet in staan komen erbij als lijst buiten het register. De app vinkt niets uit en meldt wat afwijkt: een aangevinkte partij die niet in het bestand staat, een gewijzigd lijstnummer, een andere dag van stemming.

## 1.27.1 – 29-12-2026
- Eilandsraad: een lid dat eilandgedeputeerde wordt, blijft ook lid tot de geloofsbrief van de opvolger is goedgekeurd of het centraal stembureau besluit dat geen opvolger kan worden benoemd (artikel 14, tweede lid, onder b, WolBES). De reden van de vacature verwijst nu naar het derde lid (geacht ontslag).

## 1.27.0 – 29-12-2026
- Raadslid wordt wethouder, statenlid wordt gedeputeerde: het lid blijft lid tot de opvolger is toegelaten, of tot het besluit dat er geen opvolger kan worden benoemd (artikel 13, tweede lid, onder b, Gemeentewet en Provinciewet; X 6 Kieswet). Eerder zette de app het lid direct op vertrokken. De vacature ontstaat wel direct, zodat de opvolger kan worden benoemd. Neemt de opvolger niet aan, dan blijft het lid lid tot de volgende opvolger is toegelaten.
- De kandidaatpagina en de tijdlijn per zetel tonen dat het lid blijft tot de toelating van de opvolger.
- Schemaversie 17 (kolom `kandidaat.lid_tot_opvolger`).

## 1.26.1 – 27-12-2026
- Tijdlijn per zetel: bij een lopend tijdelijk ontslag (X 10) staat de toegelaten vervanger als huidige bezetter, met "tijdelijk, voor … tot …". Eerder stond daar het lid met tijdelijk ontslag. De zetel staat dan open.
- De reden van het tijdelijk ontslag staat in de tijdlijn als omschrijving ("zwangerschap en bevalling" in plaats van de code).

## 1.26.0 – 27-12-2026
- **Eilandsraad (ER)** van Bonaire, Sint Eustatius en Saba: één kieskring, drempel zoals bij de gemeenteraad (50% bij minder dan 19 zetels). Onverenigbare functies volgens artikel 14 van de Wet openbare lichamen Bonaire, Sint Eustatius en Saba; *benoemd tot eilandgedeputeerde* als reden van vertrek, en na de verkiezing mag een lid tijdelijk ook eilandgedeputeerde zijn (artikel 14, tweede lid). Tijdelijke vervanging (X 10) kan. Fictieve testset `testdata/er2027.zip`.
- **Waar de mededeling van een benoeming verschijnt (W 7):** bij de eilandsraad en het kiescollege van een openbaar lichaam in het afkondigingsblad van het openbaar lichaam; bij het kiescollege niet-ingezetenen in de Staatscourant, zoals de bekendmaking van de uitslag (artikel Pa 5 Kiesbesluit). Voorheen noemde de app bij een kiescollege altijd de Staatscourant.
- **Getoetst aan echte uitslagen:** eilandsraden 2023 (CSV van de Kiesraad, met de rekenregels van de app): Bonaire (9 zetels) en Sint Eustatius (5) gelijk. Bij Saba tellen de lijsten in de CSV samen 945 stemmen, terwijl de CSV 1.040 geldige stemmen noemt; met 1.040 komt alles overeen (kiesdeler 208, drempel 104), met 945 zou nummer 6 van PEP (96 stemmen) ten onrechte gekozen zijn.

## 1.25.0 – 27-12-2026
- **Europees Parlement (EP), Eerste Kamer (EK) en kiescollege (KC).** De app leest de EML-bestanden van deze verkiezingen en doet daarmee alles wat al kon: rangschikking, benoemingen, tussentijdse benoemingen, brieven.
  - **Europees Parlement:** één kieskring; voorkeurdrempel 10% van de kiesdeler (artikel Y 23a). Onverenigbaar: minister of staatssecretaris (artikel 2, eerste lid, Wet incompatibiliteiten Staten-Generaal en Europees Parlement). Tijdelijk ontslag kan; de voorzitter van de Tweede Kamer beslist (artikel Y 30a).
  - **Eerste Kamer:** de kandidatenlijsten gelden per provincie en per kiescollege (Bonaire, Sint Eustatius, Saba, Buitenland). De app leest de 110a zoals e-KS die maakt (RegionCategory PROVINCIE) en ziet de 16 provincies als kieskringen; lijstengroepen werken zoals bij PS en TK. De stemmen zijn stemwaarden. De voorkeurdrempel is de hele kiesdeler, en het aantal stemmen moet **groter dan of gelijk aan** de kiesdeler zijn (artikel U 15, derde lid), niet groter dan zoals bij andere verkiezingen. Dat geldt ook voor de opvolging in een lijstengroep (W 1, derde lid). Onverenigbaar: minister of staatssecretaris (artikel 57 Grondwet).
  - **Kiescollege** (bijvoorbeeld het kiescollege niet-ingezetenen): één kieskring, drempel zoals bij de gemeenteraad. Tijdelijke vervanging (X 10) geldt niet voor een kiescollege.
  - Fictieve testsets `testdata/ep2029.zip`, `ek2027.zip` en `kc2027.zip` (generator `testdata/maak_testdata_ep_ek_kc.py`), en de voorbeeldbestanden van e-KS voor de Eerste Kamer 2027 in `testdata/e-ks/`.
  - **Stemwaarden bij de Eerste Kamer.** De 510 bevat het aantal stemmen van statenleden en kiescollegeleden; de stemwaarden (artikel U 2) staan niet in de EML-bestanden. Bij het inlezen vraagt de app daarom de stemwaarde per provincie en kiescollege, zoals het centraal stembureau die in de Staatscourant bekendmaakt. De app weegt de stemmen daarmee; de stemwaarden staan op de periodepagina en in het logboek. Schemaversie 16 (kolom `periode.stemwaarden`).
  - **Getoetst aan echte uitslagen:**
    - **Europees Parlement 2024** (EML-bestanden van de Kiesraad, deel 1): 31 zetels, 20 lijsten; zetels en gekozenen gelijk aan de 520, zonder enige melding.
    - **Eerste Kamer 2023** (EML-bestanden van de Kiesraad, met de stemwaarden van 2023): 75 zetels, 16 lijsten; kiesdeler 2.386,27 (178.970 gewogen stemmen gedeeld door 75), gekozenen gelijk aan de 520. Bij twee lijsten (GROENLINKS, PVV) staan de met voorkeurstemmen gekozenen in de 520 in de volgorde van de *ongewogen* stemmen; de app noemt dat en volgt de 520. Wie gekozen is, verandert er niet door.
    - **Kiescolleges 2023** (CSV van de Kiesraad, met de rekenregels van de app): niet-ingezetenen (25 zetels), Bonaire (9), Sint Eustatius (5) en Saba (5): zetels per lijst en gekozenen gelijk. In de CSV ontbreken bij JA21 (niet-ingezetenen) het aantal zetels en de gekozenen, en staan bij D66 de stemmen in het veld *gekozen*.
- Telling per provincie bij de Eerste Kamer: een eenheid in de 510 heet dan mogelijk `PSB<nummer>` of "Provincie …"; de app herkent dat.

## 1.24.0 – 27-12-2026
- **Geschiedenis per kandidaat** bij *Lijsten en rangschikking*: onder de status staat op datum wat er met de kandidaat is gebeurd: benoemd (na de uitslag, in een opengevallen plaats of als tijdelijk vervanger), aangenomen of niet, toegelaten, ontslag (ook *benoemd tot wethouder* en dergelijke, met de toelichting), tijdelijk ontslag en verklaringen W 2.
- **Volle zetels en restzetels:** een tabel met per lijst de stemmen, volle zetels, restzetels en het totaal, en hetzelfde in de kop van elke lijst. Volle zetels zijn het stemcijfer gedeeld door de kiesdeler, naar beneden afgerond (P 6). Voor lijsten in een lijstengroep staat er *via de lijstengroep*. Getoetst met Hilversum 2026: 29 volle zetels en 10 restzetels, zoals in het P 22-2.

## 1.23.0 – 27-12-2026
- **Tussentijdse benoeming in stappen.** Op de periodepagina staat de knop *Tussentijdse benoeming starten*. De app leidt u langs vier stappen: (1) het zittende lid van wie de plaats openvalt, (2) vast (ontslag, overlijden, wethouder enz.) of tijdelijk (tijdelijk ontslag wegens zwangerschap, bevalling of ziekte, artikel X 10), met de data die daarbij horen, (3) de opvolger of vervanger die volgens de rangschikking in aanmerking komt, en (4) de brieven. De termijnen volgen uit de keuze vast of tijdelijk (V 2, X 12). U start ook per lijst (*Tussentijdse benoeming op deze lijst* bij Lijsten en rangschikking; dan staan alleen de leden van die lijst in de keuze) of per lid (*plaats valt open* naast de status, of vanaf de pagina van het lid; dan is het lid al gekozen).
- **Verklaring W 2 bij de opvolger.** Weet u al dat de voorgestelde kandidaat niet aanneemt, dan maakt u op de vacaturepagina het formulier W 2 voor deze plaats en legt u de ondertekende verklaring vast (voor deze plaats of voor alle plaatsen). De app toont meteen de volgende kandidaat; u hoeft de eerste niet eerst te benoemen.
- **Brieven in één keer.** Na het benoemen blijft u op de vacaturepagina. Met *Brieven maken* maakt de app het benoemingsbesluit (het juiste model: W 1-1, W 1-2 of W 1-3, bij tijdelijke vervanging met de einddatum), de kennisgeving aan de benoemde en de geloofsbrief aan het orgaan, in Word en PDF. Wat al gemaakt is, maakt de app niet opnieuw. De documenten van de benoeming staan ook op de vacaturepagina.
- De losse formulieren op de pagina van een lid (plaats valt open, tijdelijk ontslag, verklaring W 2) blijven bestaan.

## 1.22.2 – 27-12-2026
- **Onderhoud, geen andere werking.** `app/main.py` (ruim 2.000 regels) is opgesplitst: de routes staan per onderwerp in `app/routes_account.py`, `routes_beheer.py`, `routes_periode.py`, `routes_register.py` en `routes_sjablonen.py`; de gedeelde hulpfuncties (instellingen, templates, sessie, rechten, foutafhandeling) in `app/web.py`. `app/main.py` bouwt alleen nog de app op (routes, middleware). Opstarten blijft `uvicorn app.main:app`.
- De doorloop via HTTP (`tests/e2e.py`) slaagt weer in een submap: de controle verwachtte nog een stylesheet-link zonder versiekenmerk.

## 1.22.1 – 27-12-2026
- **Waterschappen 2023 getoetst.** De echte EML-bestanden van alle 21 waterschappen (verkiezingsdefinitie, kandidatenlijsten, totaaltelling en uitslag) zijn ingelezen. Bij 20 komen zetels, gekozenen en voorkeurstemmen precies overeen met de 520. Bij Rijnland gaf de 520 de zetel van 50PLUS aan nummer 2, omdat de lijsttrekker was overleden (P 19a); de app meldt dat verschil en volgt de 520, zoals bedoeld.
- Noemt de 110a een ander aantal zetels dan de 520 verdeelt (bij Rijn en IJssel 30 tegen 26: de 110a telt ook de geborgde zetels mee), dan meldt de app dat bij het inlezen en op de periodepagina. De EML-bestanden van het centraal stembureau zijn officieel, dus de app past niets zelf aan; een beheerder kan het aantal te verdelen zetels op de periodepagina aanpassen, met toelichting (logboek). Kiesdeler, voorkeurdrempel en rangschikking worden dan opnieuw berekend. Bij Rijn en IJssel verandert de rangschikking daardoor niet.
- De controle van een opgeslagen 520 op de periodepagina gebruikt alle ingelezen kandidatenlijsten. Bij meer kieskringen (een 230b per kieskring) las ze er maar één, en meldde dan ten onrechte dat gekozenen van een lijst die niet in alle kieskringen meedoet niet te vinden waren.

## 1.22.0 – 27-12-2026
- **Getoetst aan echte uitslagen.** De berekening van zetels, gekozenen en rangschikking is vergeleken met het proces-verbaal van het centraal stembureau van drie verkiezingen:
  - **Tweede Kamer 2025** (EML-bestanden van de Kiesraad, deel 1, tegen het P 22-1): 150 zetels, 43 lijsten in 20 kieskringen; de rangschikking van alle 471 combinaties van lijst en kieskring en de kieskring van toewijzing van de 3 gekozenen in lijstengroep 13 (ChristenUnie) komen overeen. Inlezen via de app duurt ongeveer 15 seconden.
  - **Provinciale staten Noord-Brabant 2023** (EML-bestanden uit OSV2020 tegen het P 22): 55 zetels met zes lijstengroepen; alle 40 rangschikkingen per lijst en kieskring, de 15 gekozenen per lijst en de 16 kieskringen van toewijzing komen overeen (sinds 1.19.0).
  - **Gemeenteraad Hilversum 2026** (de EML-bestanden van de gemeente uit Abacus: 110a, 230b, 510b, 510d en 520, tegen het P 22-2): 39 zetels, 20 lijsten, 347 kandidaten; de zetelverdeling en de gekozenen en rangschikking van alle 14 lijsten met zetels komen overeen, ook waar een kandidaat met voorkeurstemmen boven een hoger geplaatste kandidaat komt (SP, nummer 3). De 520 en de eigen berekening zijn gelijk.
  - De bestanden zelf staan niet in de repository.
- **Naam corrigeren** op de kandidaatpagina (voorletters, voornaam, tussenvoegsel, achternaam, met bron), bijvoorbeeld een kleine letter in de voorletters volgens de basisregistratie personen. De naam uit de kandidatenlijst blijft bewaard en staat op de pagina; de correctie geldt ook voor dezelfde persoon op de andere lijsten van een lijstengroep. Brieven en besluiten gebruiken de gecorrigeerde naam. De rangschikking verandert niet (die gaat op lijst en nummer). Schemaversie 15 (tabel `naamcorrectie`).
- **Alleen 510c's:** ontbreekt de 510d van het centraal stembureau, dan telt de app de tellingen van de hoofdstembureaus (510c, één per kieskring) op. Ontbreekt een kieskring of zijn er twee voor dezelfde kieskring, dan is dat een fout. Getoetst met PS2023 Noord-Brabant en TK2025: dezelfde uitkomst als met de 510d.
- **Schermen:** links zijn blauw in plaats van rood (rood blijft voor het merk en de hoofdknoppen); het menu toont waar u bent; de periodepagina heeft een inhoudsbalk en klapt bij meer dan 8 lijsten geen lijst open; op een telefoon schuiven brede tabellen binnen hun kader en past het beheerscherm in het scherm.
- Een pagina van een benoeming vernieuwen (GET) geeft geen foutmelding meer, maar gaat terug naar de kandidaat.

## 1.21.0 – 27-12-2026
- **Algemeen bestuur van een waterschap.** Een uitslag van het algemeen bestuur (AB) wordt ingelezen, zoals Abacus en OSV die maken: één kieskring onder het waterschap. De geborgde zetels worden niet gekozen en staan niet in de EML; de app beheert alleen de gekozen zetels. Getest met een fictieve set (`testdata/ab2027.zip`).
- Teksten bij het algemeen bestuur: onverenigbare functies volgens artikel 31, tweede lid, Waterschapswet; mededeling van een benoeming (W 7) in het waterschapsblad. Er is geen reden "benoemd tot bestuurder": een lid van het dagelijks bestuur blijft lid van het algemeen bestuur.
- "Ambtenaar" heet per soort orgaan ambtenaar van de gemeente, de provincie of het waterschap.
- De hulptekst bij een vertrek noemt bij de Tweede Kamer de Grondwet in plaats van artikel 13 Gemeentewet.
- Ontbreekt de voorkeurdrempel in de 110a, dan geldt bij minder dan 19 zetels 50%, voor elk soort orgaan (P 15; zo rekent Abacus ook).

## 1.20.0 – 24-12-2026
- **Tweede Kamer.** Een uitslag van de Tweede Kamer (TK) wordt ingelezen: 150 zetels, twintig kieskringen, stellen gelijkluidende lijsten en lijstengroepen, met dezelfde berekening als bij provinciale staten (P 12 – P 19). Getest met een fictieve set (`testdata/tk2027.zip`); sinds 1.22.0 ook met de echte uitslag van 2025.
- Vacature door benoeming tot **minister of staatssecretaris** (artikel 57, tweede lid, Grondwet). Bij een benoeming na de verkiezing noemt de kennisgeving de uitzondering voor een bewindspersoon die zijn ambt ter beschikking heeft gesteld (artikel 57, derde lid, Grondwet).
- Meldingen over onverenigbare functies noemen per soort orgaan het juiste artikel (Gemeentewet, Provinciewet of Grondwet). De mededeling van een benoeming (W 7) gaat bij de Tweede Kamer naar de Staatscourant.
- Dezelfde melding bij het inlezen staat er nog maar één keer.

## 1.19.0 – 24-12-2026
- **Getoetst aan PS2023 Noord-Brabant:** de verdeling binnen lijstengroepen en de rangschikking per lijst komen voor alle lijsten en kieskringen overeen met het proces-verbaal P 22 van het centraal stembureau, ook de kieskring waarop een gekozene zijn zetel krijgt (P 18). Dat staat op de periodepagina.
- **Experimenteel:** de opvolging binnen een lijstengroep (artikel W 1, derde tot en met vijfde lid). Op de vacaturepagina van een lijst in een groep staat een melding om het voorstel te controleren.
- **Lijstengroepen bij provinciale staten.** Levert een partij niet in alle kieskringen dezelfde lijst in, dan vormen die lijsten een lijstengroep. De app leest zo'n uitslag nu in en rekent zelf:
  - de zetels van de groep worden met de groepskiesdeler over de lijsten van de groep verdeeld, restzetels naar de grootste overschotten (P 12), met overloop als een lijst te weinig kandidaten heeft (P 13);
  - gekozen met voorkeurstemmen is wie op de gezamenlijke lijsten meer stemmen heeft dan de voorkeurdrempel (P 15), op de lijst met de meeste stemmen voor die kandidaat (P 16, ook het tweede lid);
  - de overige zetels gaan per lijst op lijstvolgorde (P 17); wie zo op twee lijsten gekozen is, telt op de lijst met de meeste stemmen (P 18);
  - rangschikking per lijst (P 19).
- **Stemmen per kieskring.** Het totaal in de 510d telt de stemmen per lijstnummer en kandidaatnummer op, ook als dat per kieskring verschillende personen zijn. Voor een lijstengroep gebruikt de app daarom de tellingen per hoofdstembureau in dezelfde 510d.
- **De 520** zegt bij een lijstengroep niet op welke lijst van de groep iemand gekozen is. De app vergelijkt alleen de namen en waarschuwt als die afwijken van de berekening; de berekening gaat voor.
- **Opvolging in een lijstengroep:**
  - W 1, derde lid: staat op een andere lijst van de groep een kandidaat die niet gekozen is en op de gezamenlijke lijsten de voorkeurdrempel haalde, dan wordt die benoemd;
  - W 1, tweede en vijfde lid: een plaats die door P 16, tweede lid, of door het derde lid werd vervuld, gaat terug naar de lijst waaraan toen een zetel werd onthouden;
  - W 3: is de eigen lijst uitgeput, dan gaat de plaats door voortgezette toepassing van P 12 naar een andere lijst van de groep (berekening op de vacaturepagina; loting volgens W 5 bij gelijke stand). Pas daarna geldt W 4.
- **W 2 per persoon:** staat iemand op meer lijsten van een groep, dan telt wat hij of zij op de ene lijst is (lid, benoemd, verklaring, overleden) ook op de andere. De kandidaatpagina toont de andere lijsten.
- Lijsten van een groep heten overal "lijst 17 (JA21), kieskring 2 Tilburg", ook in brieven en besluiten.
- **Echte bestanden van OSV2020** (PS2023 Noord-Brabant) worden gelezen en de berekening komt daarmee overeen met de 520 (55 zetels, zes lijstengroepen):
  - in het totaal van de 510d staan kandidaten alleen met hun korte code; per hoofdstembureau met nummer en korte code ("Kieskring Tilburg");
  - meer kandidatenlijsten tegelijk (een 230b per kieskring) worden samengevoegd; bij het inlezen vervangt een tweede 230b of 230c de eerste niet meer;
  - zonder korte codes in de 230b haalt de app ze uit de telling per kieskring;
  - een zip in een zip (zoals de pakketjes met .eml.xml en .signature) wordt geopend;
  - 510c-bestanden naast een 510d worden genegeerd, ongeacht de volgorde.
- **Getest met echte kandidatenlijsten uit e-KS** (PS2027 Limburg en Noord-Holland, EML_NL 1.3.1): lijstengroepen, een stel binnen een lijstengroep, kandidaten die op meer lijsten staan (verwijzing met korte code), correspondentieadressen. Komt de indeling in stellen volgens e-KS (`BelongsToSet`) niet overeen met de vergelijking van de kandidaten, dan volgt een waarschuwing.
- De meldingen over P 18 zijn per lijstengroep samengevoegd tot één melding met de namen.
- Kieskringen met Romeinse cijfers (zoals Abacus ze voor Limburg schrijft, "II") worden als gewone nummers gelezen.
- Schema 14: de tabel `lijst` wordt bij het bijwerken omgebouwd (hetzelfde lijstnummer mag nu per kieskring voorkomen).
- Testset: fictieve provinciale staten van Oostmark (39 zetels, drie kieskringen, twee lijstengroepen) in `testdata/ps-groep/`.

## 1.18.0 – 24-12-2026
- **pypdf bijgewerkt naar 7.2.0** (bekende kwetsbaarheid in 6.21.4: veel geheugengebruik bij een kwaadaardige PDF). Een melding over Pillow (CVE-2026-137940) geldt alleen voor ImageMath, dat Zetelwacht niet gebruikt; die staat met reden op de negeerlijst van de controle in de CI.
- **Kandidaten die buiten beschouwing blijven als tabel.** In de benoemingsbesluiten (W 1-1, W 1-2, W 1-3 en de tijdelijke vervanging) staan ze nu in een tabel met nr. op de lijst, naam, woonplaats en reden, onder de zin uit model W 1-3. Nieuwe velden: `{{tabel_uitgesloten}}` (een Word-tabel als het veld op een eigen regel staat) en `{{inleiding_uitgesloten}}`. Het oude veld `{{tekstblok_uitgesloten}}` blijft werken in eigen sjablonen.
- De app bewaart bij een benoeming nu alle hoger geplaatste kandidaten die buiten beschouwing blijven, met hun plaats op de lijst. Het besluit laat zoals voorheen de zittende of benoemde leden en de vertrokken persoon weg. Bij benoemingen van vóór deze versie ontbreekt de kolom Nr.
- **Ondertekening als tabel** (`[ondertekening_tabel]`), zoals in de modellen W 1-1 tot en met W 1-3: plaats, datum, naam van de voorzitter en handtekening. De standaardbesluiten W 1-1, W 1-2, W 1-3 en de tijdelijke vervanging gebruiken die. Knop *Ondertekening (tabel)* in de sjablooneditor.
- **Tijdelijke vervanging: model W 1-3.** Het benoemingsbesluit voor een vervanger volgt nu model W 1-3, zoals de modellen voorschrijven: de aanleiding noemt het tijdelijk ontslag met de reden (X 10), er staat bij wie wordt vervangen, en onder het besluit staat "De benoeming geldt tot en met …" (tekstblok 5). Die zin staat alleen in het besluit bij een tijdelijke vervanging. Neemt een vervanger de benoeming niet aan, dan geldt model W 1-1. Het oude sjabloon "X 12" blijft bestaan voor eigen versies, maar wordt niet meer voorgesteld. Nieuwe velden: `{{benoeming_geldt_zin}}`, `{{tijdelijk_zin_besluit}}` en `{{tijdelijk_tot_en_met}}`.
- In de tekst voor de mededeling (W 7) stond bij een tijdelijke vervanging "tot en met" de dag waarop het vervangen lid terugkeert. Dat is nu de dag ervoor, de laatste dag van de vervanging.
- **Handtekening van de voorzitter** (instellingen van het CSB, alleen beheerder): een scan in PNG of JPG uploaden, aan- of uitzetten en verwijderen. De app maakt het wit doorzichtig en snijdt de rand bij. Als ze aan staat, komt ze in nieuwe besluiten en brieven van dat CSB; anders een stippellijn of een lege regel. Velden `{{handtekening}}` en `{{handtekening_lijn}}`, ook voor eigen Word-sjablonen.

## 1.17.1 – 03-12-2026
- **Inlogblokkade overleeft een herstart.** De app telt mislukte inlogpogingen nu in het logboek in plaats van in het geheugen. Na 5 mislukte pogingen binnen een kwartier blijft een gebruikersnaam ook na een herstart van de container een kwartier geblokkeerd.
- Na een mislukte inlogpoging wachtte de app een halve seconde, en zolang moesten ook alle andere gebruikers wachten. Nu wacht alleen die ene poging.
- **Zip-bestanden** bij het inlezen mogen hoogstens 500 bestanden bevatten.
- **Sessiesleutel van buiten:** via `BENOEMINGEN_SESSIESLEUTEL` of `BENOEMINGEN_SESSIESLEUTEL_FILE` (bijvoorbeeld een Docker secret). Zonder die variabelen blijft de sleutel in de datamap staan, zoals eerder.
- In de veldenlijst van de sjablooneditor stond bij `besluit_datum` de uitleg voor de registratie van een aanduiding, ook bij de benoemingsbrieven. In het voorbeeld van een benoemingsbrief stond als besluitdatum 8 december 2025. Beide kloppen nu.
- In de handleiding: hoe de inlogblokkade werkt, en waarom de app IP-adressen vastlegt (voor het verwerkingsregister).
- **Afhankelijkheden bijgewerkt.** De nieuwe controle met pip-audit vond bekende kwetsbaarheden in Pillow 12.3.0 (29) en pypdf 6.17.0 (25).
  - Pillow gaat naar 13.0.0. Pillow leest de logo's die gebruikers uploaden bij het register van aanduidingen.
  - pypdf gaat naar 6.21.4. pypdf voegt alleen de PDF's samen die de app zelf maakt.
- **Kwaliteitscontroles in de CI:** lintcontrole met ruff (regels in `ruff.toml`), een controle op bekende kwetsbaarheden in de afhankelijkheden met pip-audit, en een test die een database van elke eerdere schemaversie opwaardeert en vergelijkt met een nieuwe installatie (`tests/test_migraties.py`).

## 1.17.0 – 01-12-2026
- **Algemeen logboek** (Beheer → Logboek, alleen de applicatiebeheerder): alle acties van de hele installatie op één plek, ook die zonder zittingsperiode (gebruikers, rechten, CSB's, organen, back-ups). Filteren op soort, zittingsperiode, gebruiker, datum en tekst; 200 regels per pagina; downloaden als CSV.
- **Inlogpogingen:** ook mislukte en geblokkeerde inlogpogingen en uitloggen worden vastgelegd, met het IP-adres (achter een proxy het adres uit X-Forwarded-For). Bij 10 of meer mislukte pogingen in 24 uur een melding op het dashboard.
- **Technische log** naar de containerlog: opstarten met versie en instellingen, back-ups en externe opslag, de feestdagencontrole, een korte regel per logboekactie (zonder details of persoonsgegevens) en onverwachte fouten met de volledige foutmelding. Bij een onverwachte fout toont de app een kenmerk dat ook in de log staat. Niveau via `BENOEMINGEN_LOGNIVEAU`.
- **Bewaartermijn:** regels over inloggen standaard 12 maanden, overige regels zonder zittingsperiode standaard altijd (instelbaar; 0 = altijd). Elke dag automatisch opgeruimd, of met *Nu opruimen*. Regels van een zittingsperiode blijven staan tot de periode wordt vernietigd.

## 1.16.3 – 30-11-2026
- **Wachtwoorden:** de formulieren voor een nieuwe gebruiker, een nieuw wachtwoord, het eerste gebruik en een versleutelde back-up controleren de lengte (minstens 12 tekens) al in de browser, voordat het formulier wordt verstuurd. Eerder werd een te kort wachtwoord pas na het versturen geweigerd; het formulier klapte dan dicht en de melding bovenaan was makkelijk te missen.
- Bij *Gebruiker toevoegen* vult de browser de gebruikersnaam niet meer zelf in met de eigen inloggegevens.
- De melding bij een geweigerde nieuwe gebruiker noemt nu de gebruikersnaam ("Gebruiker jan is niet toegevoegd …").

## 1.16.2 – 29-11-2026
- **Na een update geen oude opmaak meer.** De links naar het stylesheet en de scripts krijgen een versiekenmerk (`?v=`), zodat de browser na een update de nieuwe versie ophaalt. Met een oude stylesheet uit de cache bleef het beeldmerk zwart en groot, ontbrak de rode zetel en was de ondertitel niet te onderscheiden van de naam.
- Het beeldmerk in de kop heeft zijn kleuren en afmeting nu ook zonder stylesheet.
- De ondertitel blijft ook op een telefoon zichtbaar (iets kleiner).
- Op de pagina's Uitslag inlezen, Back-up en herstel en de zittingsperiode stond een script-regel in de paginatitel (zichtbaar in de tab); verwijderd.

## 1.16.1 – 29-11-2026
- **Nieuwe naam: Zetelwacht**, met de ondertitel "Benoemingen en opvolging voor centrale stembureaus". Tot en met 1.16.0 heette de app Benoemingen CSB.
- **Logo en favicon:** een halfrond van zetels, met één zetel in rood. In de kop van elke pagina (ook in donkere modus), als favicon (ico, svg met donkere variant), als icoon voor telefoons en in een webmanifest. Losse bestanden in `app/static/`: `logo.svg`, `merk.svg`, `favicon.svg`, `favicon.ico`, `apple-touch-icon.png`, `icon-192.png`, `icon-512.png`.
- Back-ups heten in het manifest nu "Zetelwacht"; back-ups van Benoemingen CSB blijven terug te zetten.
- De repository en het Docker-image houden voorlopig hun naam.

## 1.16.0 – 26-11-2026
- **Provinciale staten** (eerste deel van fase 3): een uitslag met meer kieskringen inlezen.
  - Een stel gelijkluidende lijsten (dezelfde kandidaten in dezelfde volgorde in meer kieskringen) geldt als één lijst (Kieswet P 2); de app herkent het aan de kandidaten, niet alleen aan het type in de EML.
  - Kandidaten die in een volgende kieskring alleen als verwijzing (korte code) staan, krijgen de gegevens en het adres uit hun eerste volledige vermelding.
  - Een lijst die maar in een deel van de kieskringen meedoet, wordt gewoon gelezen.
  - Een 510d met een Contest "alle" (het totaal) en/of een Contest per kieskring wordt goed opgeteld.
  - Een **lijstengroep** (verschillende lijsten per kieskring) wordt nog geweigerd met een duidelijke melding: daarvoor zijn P 12, W 1 derde lid en W 3 nodig.
- Opvolging bij provinciale staten werkt zoals bij de gemeenteraad (W 1, W 2, W 4 tweede lid bij 19 of meer zetels).
- **Gedeputeerde:** reden *Benoemd tot gedeputeerde* (artikel 13, tweede lid, Provinciewet); waarschuwingen en brieven noemen bij provinciale staten de Provinciewet, de gedeputeerde en provinciale staten.
- Op de periodepagina staat per lijst in welke kieskringen hij is ingeleverd.
- Testset: fictieve provinciale staten van Zuidwold (39 zetels, twee kieskringen) in `testdata/ps/`.

## 1.15.0 – 26-11-2026
- **Belangrijke correctie: de 520.** In een 520 van Abacus en OSV2020 is `CandidateIdentifier Id` de volgorde van verkiezing binnen de lijst (1 = eerste zetel), niet het nummer op de lijst, en `Ranking` is 1 (gekozen met voorkeurstemmen) of 2 (op lijstvolgorde). De app las dat tot nu toe verkeerd. Nu koppelt de app iedere gekozene op korte code of naam (en woonplaats) aan de kandidatenlijst.
- Bij een periode die met de oude app is ingelezen, controleert de periodepagina de opgeslagen 520 opnieuw en meldt het als de gekozen kandidaten afwijken.
- Voorkeurdrempel: alleen kandidaten met *meer* stemmen dan de drempel (P 15), zoals Abacus. Bij precies evenveel stemmen als de drempel telde de app de kandidaat ten onrechte mee.
- De rangschikking begint met de gekozenen in de volgorde van de 520, daarna de overige kandidaten boven de drempel, daarna de lijstvolgorde (zoals Abacus).
- Testset Juinen: de 520 heeft nu de opbouw van Abacus. Oude testbestanden (zonder namen) worden nog gelezen.

## 1.14.0 – 26-11-2026
- Nieuwe pagina *Samenstelling en tijdlijn per zetel* bij een zittingsperiode:
  - per lijst de zetels bij de uitslag en nu (na lijstuitputting), de leden, wie tijdelijk ontslag heeft, wie benoemd is, open plaatsen, en de eerstvolgende kandidaten bij een nieuwe plaats;
  - per zetel een tijdlijn: benoeming, niet aangenomen, vertrek, tijdelijk ontslag met vervangers, zetel naar een andere lijst, geen opvolger, en wie de zetel nu heeft.
- Signaal als dezelfde persoon (naam, voorletters, geboortedatum) ook voorkomt bij een ander orgaan: op de kandidaatpagina, en in de meldingen bij een lopende benoeming als de persoon daar lid of benoemd is. Een link alleen als u dat orgaan mag zien.

## 1.13.0 – 26-11-2026
- Wettekst nagelezen (hoofdstuk W en X). Aanpassing: artikel W 2, eerste lid, onder d geldt alleen voor de plaats waarin de kandidaat benoemd was en die hij of zij niet aannam of waarvoor hij of zij niet werd toegelaten. Bij een andere plaats komt de kandidaat weer in aanmerking (tenzij er een verklaring W 2 is). Voorheen bleef zo iemand de hele periode buiten beschouwing.
- Nieuw: *Geen (tijdig) bericht: geacht niet aangenomen* (ook als de stukken van V 3 te laat zijn). Het besluit W 1-1 noemt dat dan, zoals tekstblok 1b van het model.
- Artikel W 7: de zin in de besluiten spreekt nu van mededeling (eerste lid) in het gemeenteblad, provinciaal blad, waterschapsblad of de Staatscourant, en het afschrift aan het orgaan (tweede lid).
- Per benoeming in een opengevallen plaats: datum en vindplaats van de mededeling en datum van het afschrift vastleggen. Zolang dat open staat, verschijnt het in de meldingen (alleen voor benoemingen vanaf deze versie).
- Nieuw standaardsjabloon: tekst voor de mededeling in het blad (W 7).
- Een vacature onthoudt welke benoeming niet doorging (schemaversie 13).

## 1.12.0 – 26-11-2026
- Termijnen volgens de Algemene termijnenwet: eindigt de termijn om een benoeming aan te nemen (V 2, X 12) of de termijn van 14 dagen voor het centraal stembureau (W 1) op een zaterdag, zondag of feestdag, dan loopt hij door tot de eerstvolgende gewone dag (artikel 1); met ten minste twee gewone dagen in de termijn (artikel 2). Op het scherm staat waarom een datum is verschoven.
- Feestdagen: Nieuwjaarsdag, Goede Vrijdag, Tweede Paasdag, Koningsdag (26 april als 27 april een zondag is), Bevrijdingsdag, Hemelvaartsdag, Tweede Pinksterdag en beide Kerstdagen, berekend per jaar. Extra (gelijkgestelde) dagen vastleggen bij Beheer → Feestdagen en termijnen.
- Online controle: eens per 30 dagen vergelijkt de app de eigen lijst met de lijst van de Rijksoverheid. Bij een verschil of een fout komt er een melding; de app past zelf niets aan. Uit te zetten met `BENOEMINGEN_FEESTDAGEN_ONLINE=0`.
- Open benoemingen krijgen bij het bijwerken de juiste uiterste datum (alleen verlenging; in het logboek).
- Meldingen op het dashboard: verlopen termijnen, termijnen die binnen 3 dagen aflopen, einde van tijdelijke vervangingen, te nemen besluiten over toelating, open plaatsen, ontbrekende adressen, onverenigbare functies, adviezen uit het register van aanduidingen en waarschuwingen voor de drukker. De appbeheerder ziet ook mislukte back-ups, externe opslag, de feestdagencontrole en niet opgeslagen brieven. Een melding verdwijnt vanzelf zodra de zaak is afgehandeld.

## 1.11.0 – 26-11-2026
- Bestaande brieven als sjabloon: een brief uploaden (Word .docx of .doc, OpenDocument, RTF) als nieuw eigen sjabloon of als nieuwe versie van een bestaand sjabloon. Andere formaten dan .docx worden met LibreOffice omgezet.
- De opmaak van Word blijft behouden (lettertype, logo, kop- en voettekst).
- De app stelt vervangingen voor: invulplekken zoals `<naam>` en `[nummer]` (modellen van de Kiesraad), datums (met `uiterste_datum` bij "uiterlijk") en de aanhef. Zelf tekst door een veld vervangen kan ook; de opmaak van de rest van de alinea blijft staan. Laatste wijziging ongedaan maken.
- Voorbeeld met gemarkeerde velden en invulplekken, testdocument, en downloaden en weer inlezen om in Word verder te werken.
- Omzetten naar de editor is mogelijk (de Word-opmaak vervalt dan). De editor toont bij een Word-sjabloon nu de tekst daarvan in plaats van de standaardtekst.
- Knop *Word aanpassen* bij elk sjabloon.

## 1.10.0 – 26-11-2026
- Nieuwe reden bij *Plaats valt open*: benoemd tot wethouder (artikel 13, tweede lid, Gemeentewet). Het besluit W 1-3 noemt die reden.
- Onverenigbare functie per kandidaat (wethouder, burgemeester, ambtenaar van de gemeente en andere). Dit is geen reden om iemand bij de opvolging over te slaan: een oud-raadslid dat wethouder is, wordt zonder verklaring W 2 gewoon opnieuw benoemd.
- Waarschuwing op de vacaturepagina en bij de toelating: de functie moet zijn neergelegd voordat de raad toelaat (artikel V 4 Kieswet). Na een verkiezing geldt de tijdelijke combinatie van artikel 13, tweede lid, onder a.
- De kennisgeving aan de benoemde en de geloofsbrief krijgen een alinea over de functie (velden `onverenigbaar_zin` en `onverenigbaar_zin_orgaan`).
- Bij *Toegelaten* vervalt de functie vanzelf; dit komt in het logboek.

## 1.9.0 – 25-11-2026
- Logo's publiceren: het overzicht van het register (Word en PDF) toont de logo's, en de logobestanden zijn als zip te downloaden.
- Aankomende verkiezing: vastleggen welke partijen meedoen, met lijstnummer, ook lijsten die niet in het eigen register staan.
- Pakket voor de drukker: de logo's als ongewijzigde originelen, genoemd naar lijstnummer, met een overzicht (PDF, Word, CSV) en de controle op de logo-eisen.

## 1.8.0 – 25-11-2026
- Back-ups naar externe opslag: STACK (TransIP), WebDAV (Nextcloud, ownCloud, SharePoint), S3-opslag, SFTP, Google Drive, Dropbox, OneDrive en andere diensten via rclone.
- Alleen versleutelde back-ups gaan naar buiten; oude automatische kopieën worden daar ook opgeruimd.
- Verbinding testen, back-ups in de externe opslag bekijken en terughalen om ze terug te zetten.
- rclone 1.76.0 van rclone.org; bij het bouwen worden de handtekening en de controlesom gecontroleerd.
- Bij een pull request wordt het Docker-image nu ook gebouwd en kort gestart.

## 1.7.1 – 25-11-2026
- Twee back-ups in dezelfde seconde overschrijven elkaar niet meer.
- Test voor de automatische back-up hangt niet meer af van de tijd.

## 1.7.0 – 25-11-2026
- Back-up en herstel: back-up maken en downloaden, eventueel versleuteld met een wachtwoord.
- Automatische dagelijkse back-up op een in te stellen tijd, met een maximaal aantal te bewaren back-ups.
- Een back-up terugzetten vanuit de lijst of door hem te uploaden. Vooraf maakt de app een veiligheidsback-up van de huidige gegevens.
- Back-up en herstel ook vanaf de opdrachtregel (`python -m app.backup`), voor beheer buiten de app.
- Versienummers: elke versie heeft een nummer en staat in dit overzicht.

## 1.6.0 – 25-11-2026
- Lijstuitputting: in een orgaan met minder dan 19 leden gaat de plaats naar een andere lijst (W 4, eerste lid), met de berekening op de pagina.
- Loting bij een gelijke stand (W 5), met proces-verbaal.
- Besluit dat geen opvolger kan worden benoemd (W 4, tweede lid), naar model W 4.

## 1.5.0 – 25-11-2026
- Register van aanduidingen en logo's per orgaan, met inlezen uit Excel of CSV, besluiten en publicatie.
- Controle na de verkiezing: advies over schrappen van partijen die niet meededen.
- Testregister voor het voorbeeld Juinen.

## 1.4.0 – 25-11-2026
- Verklaring W 2: formulier maken en de ondertekende verklaring uploaden, voor alle plaatsen of voor één plaats.

## 1.3.0 – 25-11-2026
- Sjablonen beheren per installatie, CSB of orgaan, met versies.
- Sjabloongenerator: sjablonen opbouwen in de pagina met een werkbalk en een veldkiezer.

## 1.2.0 – 25-11-2026
- Bulkacties: de status van meerdere benoemingen tegelijk wijzigen en documenten voor meerdere personen tegelijk maken.

## 1.1.0 – 25-11-2026
- Tijdelijke vervanging (X 10 – X 12): tijdelijk ontslag, vervanger, einde van rechtswege en een nieuwe vervanger voor de rest van de periode.

## 1.0.0 – 24-11-2026
- Eerste versie: benoemingen na de gemeenteraadsverkiezing op basis van de EML-bestanden, opvolging bij vacatures (W 1, W 2), brieven en besluiten, meerdere CSB's, organen en gebruikers.
- Bestanden stapsgewijs inlezen, slepen en zip; voorbeeld Juinen; archiveren en vernietigen.
