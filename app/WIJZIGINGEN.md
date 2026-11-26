# Wijzigingen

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
