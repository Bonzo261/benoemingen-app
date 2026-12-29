-- Lege database zoals app/db.py hem maakte in commit c2a5937 (2026-12-29), schemaversie 18.
-- Gebruikt door tests/test_migraties.py. Niet met de hand wijzigen.
BEGIN TRANSACTION;
CREATE TABLE aanduiding (
  id INTEGER PRIMARY KEY,
  orgaan_id INTEGER NOT NULL REFERENCES orgaan(id),
  nr INTEGER NOT NULL,
  aanduiding TEXT NOT NULL,
  statutaire_naam TEXT NOT NULL DEFAULT '',
  vestigingsplaats TEXT NOT NULL DEFAULT '',
  adres TEXT NOT NULL DEFAULT '',
  kvk TEXT NOT NULL DEFAULT '',
  gemachtigde TEXT NOT NULL DEFAULT '',
  gemachtigde_adres TEXT NOT NULL DEFAULT '',
  gemachtigde_contact TEXT NOT NULL DEFAULT '',
  pv_gemachtigde TEXT NOT NULL DEFAULT '',
  pv_gemachtigde_adres TEXT NOT NULL DEFAULT '',
  verzoek_datum TEXT NOT NULL DEFAULT '',
  besluit_datum TEXT NOT NULL DEFAULT '',
  publicatie TEXT NOT NULL DEFAULT '',
  waarborgsom_betaald TEXT NOT NULL DEFAULT '',
  waarborgsom_terug TEXT NOT NULL DEFAULT '',
  logo BLOB,
  logo_naam TEXT NOT NULL DEFAULT '',
  logo_mime TEXT NOT NULL DEFAULT '',
  logo_besluit_datum TEXT NOT NULL DEFAULT '',
  logo_eigenschappen TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'geregistreerd' CHECK (status IN ('geregistreerd','geschrapt')),
  geschrapt_op TEXT NOT NULL DEFAULT '',
  schrap_grond TEXT NOT NULL DEFAULT '',
  schrap_toelichting TEXT NOT NULL DEFAULT '',
  toelichting TEXT NOT NULL DEFAULT '',
  aangemaakt TEXT NOT NULL,
  gewijzigd TEXT NOT NULL,
  UNIQUE (orgaan_id, nr)
);
CREATE TABLE aanduiding_log (
  id INTEGER PRIMARY KEY,
  orgaan_id INTEGER NOT NULL REFERENCES orgaan(id),
  aanduiding_id INTEGER,
  gebruiker_id INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL,
  wat TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE adres (
  id INTEGER PRIMARY KEY,
  kandidaat_id INTEGER NOT NULL REFERENCES kandidaat(id) ON DELETE CASCADE,
  soort TEXT NOT NULL CHECK (soort IN ('correspondentie','gemachtigde')),
  t_a_v TEXT NOT NULL DEFAULT '',     -- naam van de gemachtigde
  regels TEXT NOT NULL DEFAULT '[]',  -- JSON-lijst
  postcode TEXT NOT NULL DEFAULT '',
  plaats TEXT NOT NULL DEFAULT '',
  land TEXT NOT NULL DEFAULT '',
  ingangsdatum TEXT NOT NULL,
  bron TEXT NOT NULL,
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
);
CREATE TABLE benoeming (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  kandidaat_id INTEGER NOT NULL REFERENCES kandidaat(id),
  soort TEXT NOT NULL CHECK (soort IN ('uitslag','vacature')),
  vacature_id INTEGER REFERENCES vacature(id),
  datum TEXT NOT NULL,            -- datum van het besluit / de kennisgeving
  termijn_dagen INTEGER NOT NULL,
  uiterste_datum TEXT NOT NULL,
  uitgesloten TEXT NOT NULL DEFAULT '[]', -- JSON: kandidaten die volgens W 2 buiten beschouwing bleven
  status TEXT NOT NULL DEFAULT 'open',    -- open, aangenomen, niet_aangenomen, toegelaten, niet_toegelaten
  status_datum TEXT NOT NULL DEFAULT '',
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
, mededeling_datum TEXT, mededeling_vindplaats TEXT NOT NULL DEFAULT '', afschrift_datum TEXT, onthouden_lijst_id INTEGER REFERENCES lijst(id));
CREATE TABLE bestand (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  soort TEXT NOT NULL,
  naam TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  inhoud BLOB NOT NULL,
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
);
CREATE TABLE csb (
  id INTEGER PRIMARY KEY,
  naam TEXT NOT NULL,                 -- bijv. Centraal stembureau voor de verkiezing van de gemeenteraad van Juinen
  korte_naam TEXT NOT NULL,           -- bijv. CSB Juinen
  voorzitter TEXT NOT NULL DEFAULT '',
  plaatsvervanger TEXT NOT NULL DEFAULT '',
  adres TEXT NOT NULL DEFAULT '',     -- meerdere regels
  plaats TEXT NOT NULL DEFAULT '',    -- plaats in de datering van brieven
  aangemaakt TEXT NOT NULL
);
CREATE TABLE deelname (
  id INTEGER PRIMARY KEY,
  plan_id INTEGER NOT NULL REFERENCES verkiezing_plan(id),
  aanduiding_id INTEGER REFERENCES aanduiding(id),
  naam TEXT NOT NULL DEFAULT '',
  lijstnummer INTEGER,
  logo BLOB,
  logo_naam TEXT NOT NULL DEFAULT '',
  logo_mime TEXT NOT NULL DEFAULT '',
  toelichting TEXT NOT NULL DEFAULT '',
  UNIQUE (plan_id, aanduiding_id)
);
CREATE TABLE document (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  benoeming_id INTEGER REFERENCES benoeming(id),
  sjabloon TEXT NOT NULL,
  titel TEXT NOT NULL,
  bestandsnaam TEXT NOT NULL,
  docx BLOB NOT NULL,
  pdf BLOB,
  ontvanger_adres TEXT NOT NULL DEFAULT '',
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
, kandidaat_id INTEGER REFERENCES kandidaat(id), vacature_id INTEGER REFERENCES vacature(id));
CREATE TABLE document_controle (
  id INTEGER PRIMARY KEY,
  document_id INTEGER NOT NULL REFERENCES document(id) ON DELETE CASCADE,
  gevraagd_door INTEGER NOT NULL REFERENCES gebruiker(id),
  gevraagd_op TEXT NOT NULL,
  controleur_id INTEGER REFERENCES gebruiker(id),   -- leeg = iedere collega met toegang tot het orgaan
  toelichting TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open',
  opmerking TEXT NOT NULL DEFAULT '',
  beoordeeld_door INTEGER REFERENCES gebruiker(id),
  beoordeeld_op TEXT
);
CREATE TABLE gebruiker (
  id INTEGER PRIMARY KEY,
  gebruikersnaam TEXT NOT NULL UNIQUE COLLATE NOCASE,
  naam TEXT NOT NULL,
  wachtwoord TEXT NOT NULL,
  is_appbeheerder INTEGER NOT NULL DEFAULT 0,
  actief INTEGER NOT NULL DEFAULT 1,
  aangemaakt TEXT NOT NULL
, totp_geheim TEXT NOT NULL DEFAULT '', totp_stap INTEGER NOT NULL DEFAULT 0, herstelcodes TEXT NOT NULL DEFAULT '');
CREATE TABLE instelling (
  sleutel TEXT PRIMARY KEY,
  waarde TEXT NOT NULL
);
INSERT INTO "instelling" VALUES('w7_meldingen_vanaf','0000-00-00');
CREATE TABLE kandidaat (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  lijst_id INTEGER NOT NULL REFERENCES lijst(id) ON DELETE CASCADE,
  positie INTEGER NOT NULL,
  voorletters TEXT NOT NULL DEFAULT '',
  voornaam TEXT NOT NULL DEFAULT '',
  tussenvoegsel TEXT NOT NULL DEFAULT '',
  achternaam TEXT NOT NULL DEFAULT '',
  geboortedatum TEXT NOT NULL DEFAULT '',
  geslacht TEXT NOT NULL DEFAULT '',
  woonplaats_kandidatenlijst TEXT NOT NULL DEFAULT '',
  woonland TEXT NOT NULL DEFAULT '',
  korte_code TEXT NOT NULL DEFAULT '',
  stemmen INTEGER,
  rang INTEGER,
  gekozen INTEGER NOT NULL DEFAULT 0,       -- gekozen bij de uitslag
  status TEXT NOT NULL DEFAULT 'kandidaat', -- kandidaat, benoemd, lid, niet_aangenomen, niet_toegelaten, vertrokken
  overleden INTEGER NOT NULL DEFAULT 0,
  wil_niet INTEGER NOT NULL DEFAULT 0,      -- W 2 lid 1 f
  niet_benoembaar INTEGER NOT NULL DEFAULT 0, vervanger_van INTEGER REFERENCES tijdelijk_ontslag(id), onverenigbaar TEXT NOT NULL DEFAULT '', onverenigbaar_toelichting TEXT NOT NULL DEFAULT '', persoon TEXT NOT NULL DEFAULT '', stemmen_groep INTEGER, p16_onthouden_lijst_id INTEGER REFERENCES lijst(id), lid_tot_opvolger INTEGER REFERENCES vacature(id), -- W 2 lid 1 h
  UNIQUE (lijst_id, positie)
);
CREATE TABLE lijst (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  nr INTEGER NOT NULL,
  naam TEXT NOT NULL,
  type TEXT NOT NULL DEFAULT '',
  stemmen INTEGER,
  zetels INTEGER,
  kieskringen TEXT NOT NULL DEFAULT '',
  groep INTEGER NOT NULL DEFAULT 0,
  -- een lijstengroep heeft meer lijsten met hetzelfde nummer, elk in eigen kieskring(en)
  UNIQUE (periode_id, nr, kieskringen)
);
CREATE TABLE logboek (
  id INTEGER PRIMARY KEY,
  gebruiker_id INTEGER REFERENCES gebruiker(id),
  periode_id INTEGER,
  actie TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '',
  op TEXT NOT NULL
);
CREATE TABLE naamcorrectie (
  id INTEGER PRIMARY KEY,
  kandidaat_id INTEGER NOT NULL REFERENCES kandidaat(id) ON DELETE CASCADE,
  oud TEXT NOT NULL,            -- JSON: voorletters, voornaam, tussenvoegsel, achternaam
  nieuw TEXT NOT NULL,          -- JSON, dezelfde velden
  bron TEXT NOT NULL,
  gebruiker_id INTEGER REFERENCES gebruiker(id),
  aangemaakt TEXT NOT NULL
);
CREATE TABLE orgaan (
  id INTEGER PRIMARY KEY,
  csb_id INTEGER NOT NULL REFERENCES csb(id),
  naam TEXT NOT NULL,                 -- bijv. de gemeenteraad van Juinen
  soort TEXT NOT NULL,                -- GR, PS, AB, TK, EK, EP, ER, KC
  domein_id TEXT NOT NULL DEFAULT '',
  voorzitter_aanhef TEXT NOT NULL DEFAULT '',  -- bijv. De voorzitter van de gemeenteraad van Juinen
  adres TEXT NOT NULL DEFAULT '',     -- postadres van het orgaan (griffie), voor de geloofsbrief
  aangemaakt TEXT NOT NULL
);
CREATE TABLE periode (
  id INTEGER PRIMARY KEY,
  orgaan_id INTEGER NOT NULL REFERENCES orgaan(id),
  verkiezing_id TEXT NOT NULL,
  verkiezing_naam TEXT NOT NULL,
  categorie TEXT NOT NULL,
  verkiezingsdatum TEXT NOT NULL DEFAULT '',
  zetels INTEGER NOT NULL DEFAULT 0,
  drempel_pct INTEGER NOT NULL DEFAULT 25,
  uitslag_datum TEXT NOT NULL DEFAULT '',
  eerste_vergadering TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'actief',
  aangemaakt TEXT NOT NULL, voorbeeld INTEGER NOT NULL DEFAULT 0, kieskringen TEXT NOT NULL DEFAULT '', stemwaarden TEXT NOT NULL DEFAULT '',
  UNIQUE (orgaan_id, verkiezing_id)
);
CREATE TABLE recht (
  id INTEGER PRIMARY KEY,
  gebruiker_id INTEGER NOT NULL REFERENCES gebruiker(id) ON DELETE CASCADE,
  csb_id INTEGER REFERENCES csb(id) ON DELETE CASCADE,
  orgaan_id INTEGER REFERENCES orgaan(id) ON DELETE CASCADE,
  rol TEXT NOT NULL CHECK (rol IN ('beheerder','medewerker','lezer')),
  CHECK ((csb_id IS NULL) <> (orgaan_id IS NULL))
);
CREATE TABLE register_instelling (
  orgaan_id INTEGER PRIMARY KEY REFERENCES orgaan(id),
  formaten TEXT NOT NULL DEFAULT 'jpeg',
  dpi INTEGER NOT NULL DEFAULT 300,
  min_breedte INTEGER NOT NULL DEFAULT 220,
  max_breedte INTEGER NOT NULL DEFAULT 443,
  max_hoogte INTEGER NOT NULL DEFAULT 112
);
CREATE TABLE sjabloon (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL,
  titel TEXT NOT NULL,
  ontvanger TEXT NOT NULL DEFAULT 'geen',   -- benoemde, orgaan, geen
  niveau TEXT NOT NULL CHECK (niveau IN ('installatie','csb','orgaan')),
  csb_id INTEGER REFERENCES csb(id) ON DELETE CASCADE,
  orgaan_id INTEGER REFERENCES orgaan(id) ON DELETE CASCADE,
  versie INTEGER NOT NULL,
  bron TEXT NOT NULL CHECK (bron IN ('upload','editor')),
  tekst TEXT,                     -- bij de editor: de tekst in de eenvoudige opmaak
  docx BLOB NOT NULL,
  actief INTEGER NOT NULL DEFAULT 1,
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
);
CREATE TABLE sjabloon_concept (
  id INTEGER PRIMARY KEY,
  scope TEXT NOT NULL,              -- installatie, csb:<id> of orgaan:<id>
  code TEXT NOT NULL DEFAULT '',    -- leeg = nieuw eigen sjabloon
  titel TEXT NOT NULL DEFAULT '',
  ontvanger TEXT NOT NULL DEFAULT 'benoemde',
  bestandsnaam TEXT NOT NULL DEFAULT '',
  docx BLOB NOT NULL,
  vorige BLOB,                      -- voor ongedaan maken
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
);
CREATE TABLE tijdelijk_ontslag (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  kandidaat_id INTEGER NOT NULL REFERENCES kandidaat(id),
  reden TEXT NOT NULL,            -- zwangerschap, ziekte
  besluit_datum TEXT NOT NULL,    -- besluit van de voorzitter van het orgaan
  ingangsdatum TEXT NOT NULL,
  einddatum TEXT NOT NULL,        -- dag waarop het lidmaatschap herleeft (ingang + 16 weken)
  bevallingsdatum TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'lopend',  -- lopend, afgelopen
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
);
CREATE TABLE vacature (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  lijst_id INTEGER NOT NULL REFERENCES lijst(id),
  kandidaat_id INTEGER NOT NULL REFERENCES kandidaat(id),  -- wie vertrekt / niet aanneemt
  reden TEXT NOT NULL,     -- niet_aangenomen, niet_toegelaten, ontslag, overlijden, einde_lidmaatschap
  datum TEXT NOT NULL,     -- datum waarop de plaats openvalt
  na_eerste_vergadering INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',  -- open, vervuld, geen_opvolger
  toelichting TEXT NOT NULL DEFAULT '',
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
, soort TEXT NOT NULL DEFAULT 'vast', tijdelijk_id INTEGER REFERENCES tijdelijk_ontslag(id), einddatum TEXT NOT NULL DEFAULT '', benoeming_id INTEGER REFERENCES benoeming(id));
CREATE TABLE verkiezing_plan (
  id INTEGER PRIMARY KEY,
  orgaan_id INTEGER NOT NULL REFERENCES orgaan(id),
  naam TEXT NOT NULL,
  datum TEXT NOT NULL,                 -- dag van stemming
  aangemaakt TEXT NOT NULL
);
CREATE TABLE verklaring (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id),
  kandidaat_id INTEGER NOT NULL REFERENCES kandidaat(id),
  reikwijdte TEXT NOT NULL CHECK (reikwijdte IN ('alle','plaats')),
  vacature_id INTEGER REFERENCES vacature(id),   -- bij 'plaats': de plaats waarvoor de verklaring geldt
  datum TEXT NOT NULL,                           -- datum van de verklaring (ondertekening of ontvangst)
  bestandsnaam TEXT NOT NULL,
  mime TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  inhoud BLOB NOT NULL,
  toelichting TEXT NOT NULL DEFAULT '',
  ingetrokken_op TEXT,
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
);
CREATE TABLE zetel_overgang (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id),
  vacature_id INTEGER NOT NULL UNIQUE REFERENCES vacature(id),
  van_lijst_id INTEGER NOT NULL REFERENCES lijst(id),
  naar_lijst_id INTEGER REFERENCES lijst(id),       -- NULL: geen opvolger
  stap TEXT NOT NULL,                               -- overschot, gemiddelde, handmatig, geen
  berekening TEXT NOT NULL DEFAULT '{}',
  loting INTEGER NOT NULL DEFAULT 0,
  loting_datum TEXT NOT NULL DEFAULT '',
  loting_tijd TEXT NOT NULL DEFAULT '',
  loting_lijsten TEXT NOT NULL DEFAULT '[]',
  loting_aanwezig TEXT NOT NULL DEFAULT '',
  toelichting TEXT NOT NULL DEFAULT '',
  besluit_datum TEXT NOT NULL DEFAULT '',
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
);
CREATE INDEX naamcorrectie_kandidaat ON naamcorrectie(kandidaat_id);
CREATE INDEX document_controle_document ON document_controle(document_id);
CREATE INDEX logboek_op ON logboek(op);
CREATE INDEX logboek_periode ON logboek(periode_id);
COMMIT;
PRAGMA user_version = 18;
