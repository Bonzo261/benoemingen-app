<p><img src="app/static/logo.svg" alt="Zetelwacht – benoemingen en opvolging voor centrale stembureaus" width="470"></p>

# Zetelwacht

*Benoemingen en opvolging voor centrale stembureaus.* Tot en met versie 1.16.0 heette de app Benoemingen CSB; de repository en het Docker-image (`bonzo261/benoemingen-app`) houden voorlopig hun naam.

Een webapp die een centraal stembureau (CSB) helpt bij de benoeming van leden na de verkiezing en bij opvolging tijdens de zittingsperiode. De app leest de EML-bestanden van de verkiezing, houdt het register bij, zoekt de opvolger en maakt de brieven en besluiten.

De app is een hulpmiddel. Het CSB blijft verantwoordelijk: controleer elke benoeming tegen de Kieswet (hoofdstukken V, W en X) en de modellen van de Kiesraad.

## Wat zit er in fase 1

- **Accounts en rechten.** Er is een applicatiebeheerder. Daarnaast heeft elke gebruiker per CSB of per orgaan een rol: beheerder, medewerker of lezer.
- **Meerdere CSB's en organen.** Eén installatie kan bijvoorbeeld het CSB van een gemeente voor de gemeenteraad bevatten, het CSB voor Provinciale Staten, en de Kiesraad met TK, EK en EP. Een medewerker ziet alleen de organen waarop hij rechten heeft.
- **Inlezen** van 110a, 230c, 230b, 510d en 520. Het soort bestand wordt vanzelf herkend en per bestand wordt de SHA-256 getoond. Zonder 520 vult u de zetels per lijst zelf in.
- **Adressen** komen uit de 230c (`Contact/MailingAddress`), of van de gemachtigde (`Agent Role="H10"`). De woonplaats van de kandidatenlijst (`QualifyingAddress`) wordt nooit als postadres gebruikt. Zonder adres maakt de app geen brief. Een adres kunt u met de hand vastleggen, met bron en ingangsdatum.
- **Rangschikking** per lijst (P 15, P 19), vergeleken met de 520.
- **Benoemingen na de uitslag**, met een termijn van 10 dagen.
- **Registreren** of de benoeming is aangenomen, niet aangenomen, toegelaten of niet toegelaten.
- **Vacatures** door niet aannemen, niet toelaten, ontslag, overlijden of einde lidmaatschap.
- **Opvolger zoeken** (W 1). De app toont welke kandidaten buiten beschouwing blijven en waarom (W 2).
- **Tussentijdse benoeming in stappen:** lid kiezen, vast of tijdelijk (X 10), opvolger of vervanger (met verklaring W 2 als die niet aanneemt), en daarna besluit, kennisgeving en geloofsbrief in één keer.
- **Termijnen:** 10 dagen, of 28 dagen als de plaats na de eerste vergadering openvalt. Het CSB moet binnen 14 dagen benoemen.
- **Documenten** in Word, en als PDF als LibreOffice aanwezig is:
  - kennisgeving aan de benoemde, met antwoordformulier;
  - geloofsbrief aan het orgaan;
  - besluiten W 1-1, W 1-2 en W 1-3.
- **Logboek** per zittingsperiode, en een algemeen logboek voor de applicatiebeheerder (zie *Logging*).

**Fase 2 (tijdelijke vervanging):**
- Tijdelijk ontslag wegens zwangerschap en bevalling of ziekte vastleggen (X 10, X 11). Het duurt 16 weken, kan hoogstens 3 keer per zittingsperiode, en bij zwangerschap gaat het in tussen 6 en 4 weken voor de vermoedelijke bevallingsdatum.
- Vervanger zoeken volgens X 12 en W 1. Een vervanger heeft altijd 10 dagen om de benoeming aan te nemen, ook na de eerste vergadering.
- Na 16 weken eindigt de vervanging van rechtswege. Het lidmaatschap van het lid herleeft dan, en de vervanger is geen lid meer. De app verwerkt dit vanzelf wanneer het overzicht of de periode wordt geopend.
- Vertrekt een vervanger eerder, of krijgt hij een vaste zetel, dan komt er een nieuwe vervanger voor de rest van de periode (X 12, derde lid). Een zittende vervanger komt wél in aanmerking voor een vaste plaats (W 2, onder e).
- Een lid met tijdelijk ontslag blijft buiten beschouwing bij opvolging (W 2, onder b).
- Documenten: besluit tijdelijke vervanging (X 12) en een brief aan de vervanger over het einde van de vervanging. De kennisgeving en de geloofsbrief noemen de einddatum.
- Het overzicht toont de lopende vervangingen. Een einddatum binnen 14 dagen staat in rood, binnen 28 dagen in oranje.

**Nog niet:**
- Het inlezen van de uitslag werkt voor de gemeenteraad (GR), provinciale staten (PS), het algemeen bestuur van een waterschap (AB), de Tweede Kamer (TK), de Eerste Kamer (EK), het Europees Parlement (EP), een kiescollege (KC) en de eilandsraad (ER).
- De berekening is getoetst aan het proces-verbaal van het centraal stembureau van de Tweede Kamer 2025, provinciale staten Noord-Brabant 2023 en de gemeenteraad Hilversum 2026 (zie `app/WIJZIGINGEN.md`, 1.22.0).

## Starten met Docker

De image staat op Docker Hub als `bonzo261/benoemingen-app`. GitHub Actions maakt hem bij elke push naar `main`, nadat de tests zijn geslaagd (`.github/workflows/docker.yml`). De image is er voor amd64 en arm64.

```bash
docker login            # alleen nodig als de Docker Hub-repository privé is
docker compose pull
docker compose up -d
```

Bijwerken naar de nieuwste versie: `docker compose pull && docker compose up -d`. Uw gegevens in `./data` blijven staan.

Liever zelf bouwen uit de broncode? Zet in `docker-compose.yml` de regel `image:` uit en `build: .` aan, en start met `docker compose up -d --build`.

**Tags:**
- `latest` is de laatste versie van `main`;
- een tag met de commit-hash (bijvoorbeeld `e923e46`) is één vaste versie;
- bij een git-tag als `v1.0.0` komt er ook een tag `1.0.0`.

Voor de workflow zijn in GitHub twee secrets nodig: `DOCKERHUB_USERNAME` en `DOCKERHUB_TOKEN` (een Docker Hub-token met Read & Write).

Ga daarna naar http://127.0.0.1:8000. Bij het eerste bezoek maakt u het account van de applicatiebeheerder. Vervolgens maakt u bij **Beheer** een CSB, een orgaan, gebruikers en rechten aan.

Alle gegevens staan in `./data`: de database (met de sjablonen) en de sessiesleutel. Maak van die map een back-up.

**Test zonder HTTPS** (bijvoorbeeld via een open poort, `http://server:8001`)? Zet dan `BENOEMINGEN_HTTPS=0`. Met `1` slaat de browser het sessiecookie over http niet op en werken inloggen en formulieren niet; de app toont dan bovenaan een melding.

**HTTPS:** zet de app achter een reverse proxy met HTTPS, zoals Caddy, nginx of Traefik, en zet in `docker-compose.yml` `BENOEMINGEN_HTTPS: "1"`. De app bevat persoonsgegevens: maak haar niet zonder HTTPS bereikbaar buiten de eigen machine.

## In een submap draaien (bijvoorbeeld www.voorbeeld.nl/benoemingen)

Zet de omgevingsvariabele `BENOEMINGEN_PREFIX` op de submap, bijvoorbeeld `/benoemingen`. Alle links, doorverwijzingen en het sessiecookie gebruiken dan die submap. Het maakt niet uit of de proxy de submap meestuurt (`/benoemingen/inloggen`) of er eerst afhaalt (`/inloggen`).

### Plesk

1. **Docker → Run (local) image** `bonzo261/benoemingen-app:latest`. Is de Docker Hub-repository privé, doe dan eerst op de server `docker login`.
2. Zet in de instellingen van de container:
   - **Omgevingsvariabelen:** `BENOEMINGEN_PREFIX=/benoemingen` en `BENOEMINGEN_HTTPS=1`.
   - **Poort:** schakel automatische poorttoewijzing uit en koppel containerpoort `8000` aan een vrije poort op de host, bijvoorbeeld `8000`. Vink "alleen lokale verbindingen" aan als die optie er is.
   - **Volume:** koppel een map op de server (bijvoorbeeld `/var/lib/benoemingen`) aan `/data` in de container. De container zet de rechten van die map zelf goed.
3. Ga bij het domein (bijvoorbeeld www.voorbeeld.nl) naar **Docker Proxy Rules → Add rule**. Vul als URL `/benoemingen` in, kies de container en poort `8000`.
4. Open https://www.voorbeeld.nl/benoemingen/. Bij het eerste bezoek maakt u het account van de applicatiebeheerder.

Bijwerken: haal in Plesk de nieuwe image op en maak de container opnieuw aan, met dezelfde instellingen en hetzelfde volume.

## Starten in een LXC-container (zonder Docker)

In een Debian-container:

```bash
apt install python3-venv libreoffice-writer-nogui fonts-liberation
useradd --system --home /var/lib/benoemingen --create-home benoemingen
mkdir -p /opt/benoemingen && cp -r app requirements.txt /opt/benoemingen/
python3 -m venv /opt/benoemingen/venv
/opt/benoemingen/venv/bin/pip install -r /opt/benoemingen/requirements.txt
cp deploy/benoemingen.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now benoemingen
```

De gegevens staan dan in `/var/lib/benoemingen`.

## Meerdere benoemingen tegelijk

Op de pagina van een zittingsperiode heeft elke benoeming een vinkje. Met *alle*, *open* of *aangenomen* selecteert u snel een groep.

- **Status wijzigen:** zet de geselecteerde benoemingen in één keer op aangenomen, toegelaten, niet aangenomen of niet toegelaten, met één datum. Wie niet in de juiste stap zit, wordt overgeslagen en staat in de melding. Toelaten kan bijvoorbeeld pas na aannemen.
- **Documenten maken:** maak voor alle geselecteerde benoemingen hetzelfde document. Bij "Benoemingsbesluit" kiest de app per benoeming zelf W 1-1, W 1-2, W 1-3 of X 12. Benoemden zonder adres worden overgeslagen en genoemd.
- **Downloaden:** onder *Documenten* staan de zojuist gemaakte documenten al aangevinkt. U downloadt ze als zip (Word en PDF), of als één PDF om af te drukken.

## Voorbeeld, archiveren en vernietigen

- **Voorbeeld Juinen:** bij **Beheer** laadt de knop *Voorbeeld Juinen laden* de fictieve gemeenteraad van Juinen in een apart CSB "Voorbeeld Juinen", met de termijnen vanaf vandaag. Zo kunt u de app en de sjablonen proberen. Documenten krijgen het kenmerk `VOORBEELD-`.
- **Archiveren:** een beheerder van het orgaan archiveert een afgelopen zittingsperiode onder aan de pagina van de periode. Daarna kan niemand meer iets wijzigen; bekijken en downloaden kan nog wel. Weer actief maken kan ook.
- **Vernietigen:** alleen een gearchiveerde periode kan worden vernietigd, na het intypen van de verkiezingscode. Alles van die periode wordt verwijderd: kandidaten, adressen, benoemingen, vacatures, documenten, EML-bestanden en logregels. De database overschrijft de verwijderde gegevens (`secure_delete`). In het logboek blijft één regel zonder persoonsgegevens over: welke verkiezing, wanneer en door wie. Back-ups van de datamap die u zelf hebt gemaakt, moet u apart opruimen.

## Verklaring W 2 (niet in aanmerking willen komen)

Op de pagina van een kandidaat staat onder **Voor opvolging** het blok *Verklaring W 2*:

1. **Formulier maken.** De app maakt model W 2 in Word en PDF, met het orgaan, de naam, de voorletters, de woonplaats en de lijst al ingevuld. Kies zo nodig de plaats van een voormalig lid voor de tweede mogelijkheid; anders vult de kandidaat die zelf in. Het formulier is een sjabloon (`verklaring_w2`) en kan bij **Sjablonen** worden aangepast.
2. **Ondertekende verklaring uploaden.** Upload het getekende formulier (PDF, JPG, PNG of Word) en geef aan wat de kandidaat heeft aangekruist:
   - *alle plaatsen* op de lijst: de kandidaat blijft bij elke opvolging in deze zittingsperiode buiten beschouwing;
   - *uitsluitend de plaats van* een voormalig lid: alleen bij die opengevallen plaats.

Het bestand blijft bewaard en is te downloaden. De kandidaat kan de verklaring altijd intrekken; leg dat vast met *Intrekken*, dan komt de kandidaat weer in aanmerking. Alles staat in het logboek. Bij vernietigen van de zittingsperiode worden ook de verklaringen verwijderd.

## Termijnen, feestdagen en meldingen
- Termijnen om een benoeming aan te nemen (V 2, X 12) en de 14 dagen voor het CSB (W 1) volgen de Algemene termijnenwet: eindigen ze op een zaterdag, zondag of feestdag, dan lopen ze door tot de eerstvolgende gewone dag.
- **Beheer → Feestdagen en termijnen** toont de feestdagen van dit en volgend jaar. Extra (gelijkgestelde) dagen kunnen worden toegevoegd.
- Eens per 30 dagen controleert de app online de lijst van de Rijksoverheid (`rijksoverheid.nl`). Bij een verschil komt er een melding; de app past niets zelf aan. Zonder internet: `BENOEMINGEN_FEESTDAGEN_ONLINE=0`. Andere bron: `BENOEMINGEN_FEESTDAGEN_URL`.
- Het dashboard toont bovenaan een kader **Meldingen**: verlopen, binnenkort, te doen, register en (voor de appbeheerder) beheer. Een melding verdwijnt vanzelf als de zaak is afgehandeld.

## Termijnen in je agenda

Bij een open benoeming, een opengevallen plaats en een tijdelijke vervanging staat **In agenda zetten** (ook op het overzicht). Dat geeft een afspraak (.ics) voor de hele dag van de termijn, met een herinnering twee dagen eerder om 9:00 en een link terug naar de app. Open het bestand in Outlook of een andere agenda. Er is bewust geen agenda-abonnement en geen e-mail: dan zouden namen en termijnen buiten de app moeten, en Outlook en Google halen een abonnement op vanaf hun eigen servers, die een installatie achter de firewall niet bereiken.

## Bestaande brieven als sjabloon
- **Sjablonen → Bestaande brief uploaden**: Word (.docx, .doc), OpenDocument (.odt) of RTF. Kies of het een nieuw eigen sjabloon wordt of een nieuwe versie van een bestaand sjabloon.
- Op de volgende pagina vervangt u wat per brief verschilt door velden. De app stelt invulplekken (`<naam>`, `[nummer]`, `«...»`), datums en de aanhef voor; zelf tekst vervangen kan ook. De Word-opmaak blijft behouden.
- Testdocument downloaden, of de brief downloaden, in Word aanpassen en weer inlezen. Omzetten naar de editor kan ook (de Word-opmaak vervalt dan).
- **Word aanpassen** bij een sjabloon opent het Word-bestand dat nu geldt op dezelfde manier.
- Niet opgeslagen brieven worden na 30 dagen opgeruimd.

## Wethouder en andere onverenigbare functies
- Wordt een raadslid wethouder, kies dan bij *Plaats valt open* de reden **Benoemd tot wethouder**. De app legt vast dat hij of zij wethouder is.
- Bij de kandidaat staat onder *Voor opvolging* het blok **Onverenigbare functie**; daar kan de functie ook met de hand worden vastgelegd of weggehaald.
- Een onverenigbare functie is geen grond uit artikel W 2. Komt de kandidaat aan de beurt, dan wordt hij of zij benoemd; de app waarschuwt en zet een alinea in de kennisgeving en de geloofsbrief. Neemt de kandidaat de benoeming aan, dan moet de functie vóór de toelating zijn neergelegd (artikel V 4 Kieswet). Bij *Toegelaten* vervalt de functie.

## Logo's publiceren en pakket voor de drukker

- **Publiceren:** het overzicht van het register in Word en PDF toont de geregistreerde logo's. Met *Logo's (zip)* downloadt u de logobestanden zelf, met een overzicht, bijvoorbeeld voor de website.
- **Aankomende verkiezing:** onder *Deelnemende partijen en logo's voor de drukker* maakt u een verkiezing aan (naam en dag van stemming), vinkt u aan welke partijen meedoen en vult u na de nummering de lijstnummers in. Een lijst die niet in het eigen register staat (bijvoorbeeld door doorwerking van een landelijke registratie) voegt u toe met naam, lijstnummer en eventueel logo. De app waarschuwt bij een ontbrekend of dubbel lijstnummer, een registratie die nog niet geldt voor deze verkiezing en een logo dat niet aan de ingestelde eisen voldoet.
- **Pakket voor de drukker (zip):** de logo's als ongewijzigde originelen, genoemd naar lijstnummer (`lijst_01_lokaal_vooruit.jpg`), een overzicht in PDF, Word en CSV met afmetingen, resolutie, controlesom en controle, en een leesmij. Lijsten zonder logo staan in het overzicht als "geen logo".

## Lijstuitputting en loting (W 4, W 5)

Komt op de lijst van wie vertrekt niemand meer in aanmerking, dan toont de pagina van de opengevallen plaats het blok **Lijstuitputting**:

- **Orgaan met minder dan 19 leden** (W 4, eerste lid): de plaats gaat door voortgezette toepassing van de restzetelverdeling (P 10, P 8) naar een andere lijst. Eerst de lijsten met ten minste 75% van de kiesdeler die nog geen restzetel op overschot kregen, op volgorde van het grootste overschot; daarna het grootste gemiddelde (P 7). Eerdere overgangen in de periode tellen mee. De app toont de hele berekening; het is een voorstel. Een andere lijst kiezen kan, met toelichting.
- **Gelijke stand:** het lot beslist in een openbare zitting van het CSB (W 5). Leg de uitkomst vast en maak het proces-verbaal; daarna benoemt u de opvolger.
- **19 of meer leden, of geen lijst met een kandidaat** (W 4, tweede lid): het CSB beslist dat geen opvolger kan worden benoemd. De app maakt het besluit (naar model W 4); de plaats blijft onbezet.
- Het benoemingsbesluit (W 1-1, W 1-2, W 1-3) en de kennisgeving vermelden de overgang naar de andere lijst en, als dat zo is, de loting.

Lijstengroepen (W 3) spelen bij een gemeenteraad met één kieskring niet. Bij provinciale staten en de Tweede Kamer rekent de app ze zelf uit (P 12 – P 19).

## Back-up en herstel

Bij **Beheer → Back-up en herstel** (alleen de appbeheerder):

- **Back-up maken:** een zip met de hele database (zittingsperioden, documenten, sjablonen, registers, logo's, gebruikers en logboek) en een manifest. Met een wachtwoord (minstens 12 tekens) wordt de back-up versleuteld met AES-256 (`.bcsb`).
- **Automatische back-up:** elke dag op een in te stellen tijd (standaard 02:30), met een maximaal aantal te bewaren automatische back-ups (standaard 14). Met de hand gemaakte back-ups blijven staan. De eerste automatische back-up komt direct na de eerste start.
- **Terugzetten:** uit de lijst of door een bestand te uploaden, na bevestiging. De app controleert de back-up (controlesom, database, versie, appbeheerder aanwezig) en maakt eerst een veiligheidsback-up van de huidige stand. Een back-up van een nieuwere versie van de app wordt geweigerd; een oudere wordt na terugzetten bijgewerkt. Daarna moet iedereen opnieuw inloggen.

Instellingen via omgevingsvariabelen:

| Variabele | Betekenis |
|---|---|
| `BENOEMINGEN_BACKUP_MAP` | Map voor back-ups (standaard `/data/backups`). Koppel liever een aparte map of schijf, bijvoorbeeld `-v /srv/backups/benoemingen:/backups -e BENOEMINGEN_BACKUP_MAP=/backups`. |
| `BENOEMINGEN_BACKUP_WACHTWOORD` | Wachtwoord waarmee automatische back-ups worden versleuteld. |
| `BENOEMINGEN_BACKUP_PLANNER` | `0` zet de automatische back-up in de app uit (bijvoorbeeld als u alleen met cron werkt). |
| `BENOEMINGEN_FEESTDAGEN_ONLINE` | `0` zet de online controle van de feestdagen uit (bijvoorbeeld zonder internet). |
| `BENOEMINGEN_SESSIESLEUTEL` | Sleutel voor de sessiecookies (een lange willekeurige tekst). Zonder deze variabele maakt de app zelf een sleutel in de datamap (`sessiesleutel`). Wie de sleutel wijzigt, logt alle gebruikers uit. |
| `BENOEMINGEN_SESSIESLEUTEL_FILE` | Pad naar een bestand met de sleutel, bijvoorbeeld een Docker secret (`/run/secrets/...`). |
| `BENOEMINGEN_LOGNIVEAU` | Niveau van de technische log: `DEBUG`, `INFO` (standaard), `WARNING` of `ERROR`. |
| `BENOEMINGEN_FEESTDAGEN_URL` | Andere bron voor de online controle (standaard de pagina van de Rijksoverheid). |

Vanaf de opdrachtregel, ook als de app niet meer werkt:

```
docker exec <container> python -m app.backup maak
docker exec <container> python -m app.backup lijst
docker exec -e WW=... <container> python -m app.backup herstel /data/backups/<bestand> --wachtwoord-env WW --ja
```

### Externe opslag

Onder **Externe opslag** op dezelfde pagina stelt u een tweede plek in, buiten de server. Na elke automatische back-up zet de app daar een kopie, en ruimt er dezelfde oude automatische back-ups op. Het werkt via rclone, dat in het Docker-image zit (een vaste versie van rclone.org; bij het bouwen worden de handtekening van de ontwikkelaar en de controlesom gecontroleerd, anders stopt de bouw):

| Soort | Wat u nodig hebt |
|---|---|
| STACK (TransIP) | de naam van uw STACK, gebruikersnaam en wachtwoord (bij voorkeur een apart account) |
| WebDAV (Nextcloud, ownCloud, SharePoint) | het WebDAV-adres, gebruikersnaam en (app-)wachtwoord |
| S3-opslag (Amazon, Wasabi, MinIO, Scaleway) | bucket, endpoint, regio, access key en secret key |
| SFTP | server, gebruikersnaam en wachtwoord |
| Google Drive, Dropbox | een token: voer op uw eigen computer `rclone authorize "drive"` (of `"dropbox"`) uit en plak de uitvoer |
| OneDrive / SharePoint, andere diensten | een rclone-configuratie: maak op uw eigen computer een remote met `rclone config` en plak de uitvoer van `rclone config show <naam>` |

- Alleen **versleutelde** back-ups gaan naar buiten. Stel daarom `BENOEMINGEN_BACKUP_WACHTWOORD` in; zonder wachtwoord meldt de app dat de kopie niet is gemaakt.
- De inloggegevens staan alleen in `rclone.conf` in de datamap (alleen leesbaar voor de app), niet in de database en niet in de back-ups. Na een herinstallatie stelt u de externe opslag opnieuw in.
- Met **Back-ups in de externe opslag tonen** ziet u wat er staat; met **ophalen** komt een back-up in de lijst, zodat u hem kunt terugzetten.
- Ga na of het bewaren van (versleutelde) persoonsgegevens bij de gekozen dienst past binnen het beleid van uw organisatie.

Een back-up bevat persoonsgegevens. Bewaar hem net zo zorgvuldig als de app zelf. Gegevens van een vernietigde zittingsperiode blijven in oudere back-ups staan tot die zijn opgeruimd.

## Tweestapsverificatie

- Iedere gebruiker kan het zelf aanzetten via zijn naam rechtsboven → **Tweestapsverificatie**: scan de QR-code met een authenticator-app (Microsoft Authenticator, Google Authenticator, FreeOTP) en vul de code in. De app toont dan tien **herstelcodes**, die elk één keer werken.
- De applicatiebeheerder kan het **verplicht** stellen bij **Beheer → Gebruikers**, maar pas als hij het zelf aan heeft. Wie het nog niet heeft, richt het in bij de volgende inlog.
- **Telefoon kwijt:** inloggen met een herstelcode en opnieuw koppelen, of de applicatiebeheerder zet het voor die gebruiker uit (Beheer → Gebruikers). Kan niemand meer inloggen, dan op de server:

```
docker exec <container> python -m app.auth tweestaps-uit <gebruikersnaam>
```

- Een code werkt één keer en een halve minuut voor of na. Mislukte codes tellen mee voor de blokkade na 5 pogingen. Staat de tijd op de server of de telefoon verkeerd, dan klopt de code niet.

## Vier ogen (laten nakijken)

Niet verplicht. Op de pagina van een document, of voor meer documenten tegelijk bij **Documenten** op de pagina van de periode, legt een medewerker een document ter controle voor aan een collega of aan iedere collega met toegang tot het orgaan. De collega ziet het bij de meldingen en zet er **akkoord** of een opmerking bij. Wie het document maakte of voorlegde, kan het zelf niet goedkeuren. Het logboek houdt bij wie wat deed.

## Logging

**Logboek (in de app).** Elke actie komt in het logboek in de database: wie, wanneer, wat en met welke details.
- Per zittingsperiode: link *Logboek* op de periodepagina.
- Alles samen: **Beheer → Logboek** (alleen de applicatiebeheerder). Filteren op soort (inloggen, beheer, zittingsperioden), zittingsperiode, gebruiker, datum en tekst; downloaden als CSV.
- Inloggen, uitloggen, mislukte en geblokkeerde inlogpogingen staan erin, met het IP-adres. Bij 10 of meer mislukte pogingen in 24 uur verschijnt een melding op het dashboard.
- **Blokkade:** na 5 mislukte pogingen voor dezelfde gebruikersnaam binnen een kwartier weigert de app die naam een kwartier lang. De app telt de pogingen in het logboek, dus een herstart van de container heft de blokkade niet op. Een geslaagde inlog zet de teller terug.
- **IP-adressen zijn persoonsgegevens.** De app legt ze vast om misbruik van accounts te kunnen herkennen en uitzoeken (beveiliging van de verwerking, artikel 32 AVG). Neem dit op in het verwerkingsregister van de organisatie, met de grondslag die de organisatie daarvoor hanteert en de bewaartermijn hieronder. Alleen de applicatiebeheerder ziet de inlogregels.
- **Bewaartermijn:** regels over inloggen worden standaard na 12 maanden opgeruimd, overige regels zonder zittingsperiode standaard nooit (in te stellen op dezelfde pagina; 0 = altijd bewaren). Regels van een zittingsperiode blijven staan tot de periode wordt vernietigd. Het opruimen gebeurt elke dag vanzelf.

**Technische log (de containerlog).** Naar stderr: te zien met `docker logs zetelwacht`, in Plesk bij de container onder *Logs*, in ZimaOS bij de app, of met `journalctl` bij systemd. Daarin staan het opstarten (versie en instellingen), back-ups, externe opslag, de feestdagencontrole, een korte regel per logboekactie en onverwachte fouten met de volledige foutmelding. Bij een onverwachte fout toont de app een kenmerk; zoek dat kenmerk op in de technische log. De technische log bevat geen persoonsgegevens: alleen de actie en de nummers van gebruiker en zittingsperiode. Het IP-adres en de details staan alleen in het logboek in de app.

## Versies

De code: `app/main.py` bouwt de app op; de routes staan per onderwerp in `app/routes_*.py` (account, beheer, periode, register, sjablonen) en de gedeelde hulpfuncties in `app/web.py`. De rekenregels en gegevens staan in losse modules zoals `app/register.py`, `app/lijstengroep.py` en `app/brieven.py`.

De app heeft een versienummer (`app/versie.py`) en een overzicht van de wijzigingen ([`app/WIJZIGINGEN.md`](app/WIJZIGINGEN.md), ook via [`CHANGELOG.md`](CHANGELOG.md)), te zien via de link onderaan elke pagina. Daar staat ook de korte commit-hash en de bouwdatum.

Een nieuwe versie uitbrengen: verhoog het nummer en vul de wijzigingen aan in dezelfde pull request. Zet na het mergen een tag op main (`git tag v1.7.0 && git push origin v1.7.0`); de workflow publiceert het image dan ook als `bonzo261/benoemingen-app:1.7.0`. Zo kunt u in Plesk een vaste versie kiezen in plaats van `latest`.

## Register van aanduidingen en logo's

Per orgaan staat onder **Register van aanduidingen** (pagina van het orgaan) het register van partijnamen dat het centraal stembureau bijhoudt (artikel G 3 van de Kieswet voor de gemeenteraad, G 2 voor provinciale staten, G 2a voor het waterschap, G 1 voor de Tweede Kamer).

- **Registreren:** na goedkeuring van het verzoek vult u de aanduiding, de politieke groepering, de gemachtigde en de plaatsvervangend gemachtigde, de datums van verzoek en besluit, de bekendmaking en de waarborgsom in. Een logo kan erbij.
- **Waarschuwingen, geen blokkades:** een aanduiding van meer dan 35 tekens, een naam die al in het register staat of erop lijkt, of een logo dat niet aan de ingestelde eisen voldoet (formaat, dpi, breedte en hoogte in pixels) geeft een waarschuwing. Opslaan gaat altijd door. De logo-eisen stelt de beheerder per orgaan in.
- **Bestaand register inlezen:** upload een Excel- (.xlsx) of CSV-bestand in uw eigen indeling. De app stelt voor welke kolom wat bevat; u past dat zo nodig aan. Bestaande aanduidingen worden overgeslagen of aangevuld. Er is een voorbeeldbestand.
- **Besluiten:** besluit tot registratie en besluit tot schrapping in Word en PDF, met beroepstermijn (G 5). De teksten zijn sjablonen en aan te passen bij **Sjablonen**.
- **Publicatie:** overzicht van het register in Word, PDF of CSV, desgewenst zonder namen van gemachtigden. Met de dag van stemming erbij vermeldt het alleen de registraties die voor die verkiezing gelden (verzoek uiterlijk op de 42e dag vóór de kandidaatstelling).
- **Controle na de verkiezing:** na het inlezen van de EML-bestanden vergelijkt de app het register met de kandidatenlijsten. Per partij: meegedaan, niet meegedaan (advies: schrappen op grond van het zevende lid, onder d), nakijken (samengestelde aanduiding) of gold nog niet (verzoek te laat). De melding staat ook op de pagina van de periode. Schrappen blijft een besluit van het CSB.
- **Schrappen en vernietigen:** schrapping vastleggen met grond en datum; ongedaan maken kan. Is de schrapping onherroepelijk, dan kan de beheerder het verzoek en de stukken vernietigen. Er blijft één logregel zonder persoonsgegevens.

## Sjablonen

Bij **Sjablonen** kiest u eerst het niveau: de hele installatie (alleen de appbeheerder), één CSB of één orgaan. Een sjabloon van een orgaan gaat voor dat van het CSB, en dat van het CSB voor dat van de installatie. Zonder eigen versie geldt de standaardtekst van de app.

Een sjabloon maakt of wijzigt u op twee manieren:

- **In de app (sjabloongenerator).** Typ de tekst in de editor. De werkbalk zet een kop, tussenkop, opsomming, aankruisvak, vet of cursief, en voegt het briefhoofd, de ondertekening of een nieuwe pagina in. Rechts kiest u een veld uit een lijst per groep (CSB, orgaan, brief, benoemde, opengevallen plaats, tijdelijke vervanging); het veld komt op de plek van de cursor. *Voorbeeld bijwerken* toont de brief met de gegevens van een voorbeeldkandidaat, *Testdocument downloaden* geeft hetzelfde als Word-bestand. Onbekende velden worden rood gemarkeerd en niet opgeslagen.
- **In Word.** Download het sjabloon, pas het aan en upload het als nieuwe versie. De app controleert het bestand en meldt velden die zij niet kent.

Met *Nieuw sjabloon maken* voegt u een eigen brief toe, bijvoorbeeld een uitnodiging voor de beëdiging. U kiest de ontvanger: de benoemde (correspondentieadres of gemachtigde), het orgaan (griffie) of geen ontvanger. Een eigen sjabloon staat daarna in de documentkeuze bij de kandidaat en bij de bulkacties.

Elke wijziging is een nieuwe versie. Een oudere versie kunt u terugzetten; *Eigen versie uitzetten* laat weer het niveau erboven gelden. Het logboek houdt bij wie wat heeft gewijzigd.

De opmaak in de editor: elke regel is een alinea; `# kop`, `## tussenkop`, `- opsomming`, `[ ] aankruisvak`, `**vet**`, `*cursief*`, `---` voor een nieuwe pagina, `[briefhoofd]`, `[ondertekening]` en `[ondertekening_tabel]` (plaats, datum, naam voorzitter en handtekening in twee kolommen, zoals in de modellen W 1-1 tot en met W 1-3). Velden staan tussen dubbele accolades, bijvoorbeeld `{{kandidaat_naam}}`. Een alinea die alleen uit een leeg veld bestaat, valt weg.

**Tabellen en afbeeldingen.** Het veld `{{tabel_uitgesloten}}` wordt een Word-tabel (nr., naam, woonplaats en reden van de kandidaten die volgens W 2 buiten beschouwing blijven) als het op een eigen regel staat; `{{inleiding_uitgesloten}}` is de zin uit het model erboven. `{{handtekening}}` en `{{handtekening_lijn}}` worden de handtekening van de voorzitter als afbeelding, als die is opgeslagen en aan staat (CSB-instellingen → *Handtekening van de voorzitter*); anders een lege regel of een stippellijn. Dit werkt ook in een eigen Word-sjabloon.

**Handtekening van de voorzitter.** Een beheerder van het CSB kan een scan van de handtekening uploaden (PNG of JPG, hoogstens 2 MB). De app maakt het wit doorzichtig, snijdt de rand bij, haalt metadata weg en bewaart de afbeelding als PNG in de database, dus ook in de back-ups. Aanzetten, uitzetten en verwijderen komen in het logboek (met de SHA-256 van de upload). Documenten die al gemaakt zijn, veranderen niet.

Word-bestanden die u in een eerdere versie in de datamap hebt gezet (`data/sjablonen/...`), blijven werken. Een sjabloon in de app gaat daar op hetzelfde niveau voor.

## Testen

```bash
python3 testdata/maak_testdata.py      # fictieve testset GR Juinen (23 zetels)
pip install -r requirements-dev.txt
python3 -m pytest tests                # kerntests
BENOEMINGEN_DATA=/tmp/bdata uvicorn app.main:app --port 8765 &
BENOEMINGEN_DATA=/tmp/bdata python3 tests/e2e.py http://127.0.0.1:8765
ruff check app tests        # dezelfde lintcontrole als in de CI (regels in ruff.toml)
```

De testset volgt de opbouw van de Kandidatenlijsten-maker (230c met ShortCode en gemachtigde) en van de Uitslagen-generator (510d). In de testset zitten deze gevallen:

- een kandidaat in België met een gemachtigde;
- een gekozen kandidaat zonder correspondentieadres;
- een correspondentieadres in een andere plaats, met twee adresregels;
- een kandidaat die met voorkeurstemmen is gekozen;
- een kleine lijst voor lijstuitputting.

Alle personen en adressen zijn verzonnen.

## Bekende aannames

- **520:** de opbouw is aangenomen, omdat er nog geen echte 520 is getoetst. Per lijst staat er een Selection met AffiliationIdentifier, daarna per kandidaat Ranking en Elected. Zonder Ranking rekent de app de rangschikking zelf uit.
- **Gelijke stemmen boven de voorkeurdrempel:** de app gebruikt dan de lijstvolgorde en meldt het. Controleer of er geloot moet worden.
- **W 2 onder g:** een oud-lid van wie de plaats al is opgevuld, komt weer in aanmerking, bijvoorbeeld een wethouder die terugkeert. Alleen de vertrekker van een openstaande plaats blijft buiten beschouwing.
- **Termijnen:** de app telt kalenderdagen. Valt de laatste dag in het weekend, dan geeft ze een melding. Feestdagen en de Algemene termijnenwet zijn nog niet verwerkt.
