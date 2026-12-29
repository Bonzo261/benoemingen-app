"""SQLite-database. Eén bestand in de datamap (standaard /data/benoemingen.sqlite)."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime

DATA_DIR = os.environ.get("BENOEMINGEN_DATA", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data"))
DB_PATH = os.path.join(DATA_DIR, "benoemingen.sqlite")

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS gebruiker (
  id INTEGER PRIMARY KEY,
  gebruikersnaam TEXT NOT NULL UNIQUE COLLATE NOCASE,
  naam TEXT NOT NULL,
  wachtwoord TEXT NOT NULL,
  is_appbeheerder INTEGER NOT NULL DEFAULT 0,
  actief INTEGER NOT NULL DEFAULT 1,
  aangemaakt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS csb (
  id INTEGER PRIMARY KEY,
  naam TEXT NOT NULL,                 -- bijv. Centraal stembureau voor de verkiezing van de gemeenteraad van Juinen
  korte_naam TEXT NOT NULL,           -- bijv. CSB Juinen
  voorzitter TEXT NOT NULL DEFAULT '',
  plaatsvervanger TEXT NOT NULL DEFAULT '',
  adres TEXT NOT NULL DEFAULT '',     -- meerdere regels
  plaats TEXT NOT NULL DEFAULT '',    -- plaats in de datering van brieven
  aangemaakt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orgaan (
  id INTEGER PRIMARY KEY,
  csb_id INTEGER NOT NULL REFERENCES csb(id),
  naam TEXT NOT NULL,                 -- bijv. de gemeenteraad van Juinen
  soort TEXT NOT NULL,                -- GR, PS, AB, TK, EK, EP, ER, KC
  domein_id TEXT NOT NULL DEFAULT '',
  voorzitter_aanhef TEXT NOT NULL DEFAULT '',  -- bijv. De voorzitter van de gemeenteraad van Juinen
  adres TEXT NOT NULL DEFAULT '',     -- postadres van het orgaan (griffie), voor de geloofsbrief
  aangemaakt TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recht (
  id INTEGER PRIMARY KEY,
  gebruiker_id INTEGER NOT NULL REFERENCES gebruiker(id) ON DELETE CASCADE,
  csb_id INTEGER REFERENCES csb(id) ON DELETE CASCADE,
  orgaan_id INTEGER REFERENCES orgaan(id) ON DELETE CASCADE,
  rol TEXT NOT NULL CHECK (rol IN ('beheerder','medewerker','lezer')),
  CHECK ((csb_id IS NULL) <> (orgaan_id IS NULL))
);

CREATE TABLE IF NOT EXISTS periode (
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
  aangemaakt TEXT NOT NULL,
  UNIQUE (orgaan_id, verkiezing_id)
);

CREATE TABLE IF NOT EXISTS bestand (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  soort TEXT NOT NULL,
  naam TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  inhoud BLOB NOT NULL,
  door INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS lijst (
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

CREATE TABLE IF NOT EXISTS kandidaat (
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
  niet_benoembaar INTEGER NOT NULL DEFAULT 0, -- W 2 lid 1 h
  UNIQUE (lijst_id, positie)
);

-- Correctie van de naam van een kandidaat (bijv. voorletters volgens de BRP). De naam uit de kandidatenlijst blijft in
-- de eerste regel (oud) bewaard. Brieven en besluiten gebruiken de gecorrigeerde naam in kandidaat.
CREATE TABLE IF NOT EXISTS naamcorrectie (
  id INTEGER PRIMARY KEY,
  kandidaat_id INTEGER NOT NULL REFERENCES kandidaat(id) ON DELETE CASCADE,
  oud TEXT NOT NULL,            -- JSON: voorletters, voornaam, tussenvoegsel, achternaam
  nieuw TEXT NOT NULL,          -- JSON, dezelfde velden
  bron TEXT NOT NULL,
  gebruiker_id INTEGER REFERENCES gebruiker(id),
  aangemaakt TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS naamcorrectie_kandidaat ON naamcorrectie(kandidaat_id);

-- Correspondentieadres of gemachtigde, met ingangsdatum. Het meest recente geldt.
CREATE TABLE IF NOT EXISTS adres (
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

CREATE TABLE IF NOT EXISTS vacature (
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
);

CREATE TABLE IF NOT EXISTS benoeming (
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
);

CREATE TABLE IF NOT EXISTS document (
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
);

-- 1.30.0 vier ogen: een document ter controle voorleggen aan een collega (niet verplicht). Het laatste verzoek
-- per document geeft de stand: open, akkoord, opmerking of ingetrokken.
CREATE TABLE IF NOT EXISTS document_controle (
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
CREATE INDEX IF NOT EXISTS document_controle_document ON document_controle(document_id);

-- Instellingen van de installatie (sleutel/waarde), bijvoorbeeld voor de automatische back-up.
CREATE TABLE IF NOT EXISTS instelling (
  sleutel TEXT PRIMARY KEY,
  waarde TEXT NOT NULL
);

-- Lijstuitputting: de plaats gaat naar een andere lijst (W 4, eerste lid) of blijft onbezet (W 4, tweede lid).
CREATE TABLE IF NOT EXISTS zetel_overgang (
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

-- Register van aanduidingen (partijnamen) en logo's, per orgaan (artikel G 1, G 2, G 2a of G 3).
CREATE TABLE IF NOT EXISTS aanduiding (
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

CREATE TABLE IF NOT EXISTS aanduiding_log (
  id INTEGER PRIMARY KEY,
  orgaan_id INTEGER NOT NULL REFERENCES orgaan(id),
  aanduiding_id INTEGER,
  gebruiker_id INTEGER REFERENCES gebruiker(id),
  op TEXT NOT NULL,
  wat TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '{}'
);

-- Een aankomende verkiezing van het orgaan, om vast te leggen welke partijen meedoen (bijv. voor de drukker).
CREATE TABLE IF NOT EXISTS verkiezing_plan (
  id INTEGER PRIMARY KEY,
  orgaan_id INTEGER NOT NULL REFERENCES orgaan(id),
  naam TEXT NOT NULL,
  datum TEXT NOT NULL,                 -- dag van stemming
  aangemaakt TEXT NOT NULL
);

-- Partij die meedoet aan een aankomende verkiezing: uit het register, of een lijst die er niet in staat
-- (bijvoorbeeld door doorwerking van een landelijke registratie), dan met eigen naam en eventueel eigen logo.
CREATE TABLE IF NOT EXISTS deelname (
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

CREATE TABLE IF NOT EXISTS register_instelling (
  orgaan_id INTEGER PRIMARY KEY REFERENCES orgaan(id),
  formaten TEXT NOT NULL DEFAULT 'jpeg',
  dpi INTEGER NOT NULL DEFAULT 300,
  min_breedte INTEGER NOT NULL DEFAULT 220,
  max_breedte INTEGER NOT NULL DEFAULT 443,
  max_hoogte INTEGER NOT NULL DEFAULT 112
);

-- Ondertekende verklaring van een kandidaat dat hij of zij niet in aanmerking wil komen (model W 2).
CREATE TABLE IF NOT EXISTS verklaring (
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

-- Tijdelijk ontslag wegens zwangerschap en bevalling of ziekte (X 10, X 11).
CREATE TABLE IF NOT EXISTS tijdelijk_ontslag (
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

-- Sjablonen per installatie, CSB of orgaan, met versies (zie sjablonen.py).
CREATE TABLE IF NOT EXISTS sjabloon (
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

-- Bestaande brief die wordt klaargemaakt als sjabloon (nog niet opgeslagen als versie).
CREATE TABLE IF NOT EXISTS sjabloon_concept (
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

CREATE TABLE IF NOT EXISTS logboek (
  id INTEGER PRIMARY KEY,
  gebruiker_id INTEGER REFERENCES gebruiker(id),
  periode_id INTEGER,
  actie TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '',
  op TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS logboek_op ON logboek(op);
CREATE INDEX IF NOT EXISTS logboek_periode ON logboek(periode_id);
"""


def nu() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path, detect_types=0, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    # Verwijderde gegevens worden overschreven, niet alleen vrijgegeven (nodig bij vernietigen).
    con.execute("PRAGMA secure_delete = ON")
    return con


MIGRATIES = [
    # (tabel, kolom, definitie): kolommen die later zijn bijgekomen
    ("periode", "voorbeeld", "INTEGER NOT NULL DEFAULT 0"),   # fictieve voorbeeldverkiezing
    # fase 2: tijdelijke vervanging
    ("vacature", "soort", "TEXT NOT NULL DEFAULT 'vast'"),          # vast, tijdelijk
    ("vacature", "tijdelijk_id", "INTEGER REFERENCES tijdelijk_ontslag(id)"),
    ("vacature", "einddatum", "TEXT NOT NULL DEFAULT ''"),          # bij tijdelijk: einde van de vervanging
    ("kandidaat", "vervanger_van", "INTEGER REFERENCES tijdelijk_ontslag(id)"),  # lid als tijdelijk vervanger
    ("document", "kandidaat_id", "INTEGER REFERENCES kandidaat(id)"),  # document bij een kandidaat (verklaring W 2)
    ("document", "vacature_id", "INTEGER REFERENCES vacature(id)"),  # besluit W 4, proces-verbaal loting
    # functie die onverenigbaar is met het lidmaatschap (art. 13 Gemeentewet), bijv. wethouder; geen W 2-grond
    ("kandidaat", "onverenigbaar", "TEXT NOT NULL DEFAULT ''"),
    ("kandidaat", "onverenigbaar_toelichting", "TEXT NOT NULL DEFAULT ''"),
    # benoeming die niet doorging (niet aangenomen / niet toegelaten): dezelfde plaats, voor W 2 onder d
    ("vacature", "benoeming_id", "INTEGER REFERENCES benoeming(id)"),
    # kieskringen waarin de lijst (of het stel gelijkluidende lijsten, P 2) is ingeleverd, bijv. "1,2"
    ("lijst", "kieskringen", "TEXT NOT NULL DEFAULT ''"),
    # W 7: mededeling in het blad en afschrift aan het orgaan (alleen bij benoemingen volgens hoofdstuk W)
    ("benoeming", "mededeling_datum", "TEXT"),
    ("benoeming", "mededeling_vindplaats", "TEXT NOT NULL DEFAULT ''"),
    ("benoeming", "afschrift_datum", "TEXT"),
    # 1.17.0 lijstengroepen (P 12 – P 19, W 1 lid 2–5, W 3)
    ("periode", "kieskringen", "TEXT NOT NULL DEFAULT ''"),          # JSON [[nr, naam], ...] uit de 110a
    ("lijst", "groep", "INTEGER NOT NULL DEFAULT 0"),                # 1 = lijst (of stel) binnen een lijstengroep
    ("kandidaat", "persoon", "TEXT NOT NULL DEFAULT ''"),            # dezelfde persoon op meer lijsten van een groep
    ("kandidaat", "stemmen_groep", "INTEGER"),                       # stemmen op de gezamenlijke lijsten van de groep
    ("kandidaat", "p16_onthouden_lijst_id", "INTEGER REFERENCES lijst(id)"),  # P 16 lid 2: zetel onthouden aan die lijst
    ("benoeming", "onthouden_lijst_id", "INTEGER REFERENCES lijst(id)"),      # W 1 lid 3: zetel onthouden aan die lijst
    ("periode", "stemwaarden", "TEXT NOT NULL DEFAULT ''"),  # Eerste Kamer: JSON kieskring -> stemwaarde (U 2)
    # 1.27.0: wethouder of gedeputeerde blijft lid tot de toelating van de opvolger (art. 13 lid 2 onder b Gemeentewet,
    # Provinciewet; X 6 Kieswet). Verwijst naar de vacature van zijn plaats.
    ("kandidaat", "lid_tot_opvolger", "INTEGER REFERENCES vacature(id)"),
    # 1.30.0 tweestapsverificatie (TOTP); herstelcodes als JSON-lijst van SHA-256-hashes
    ("gebruiker", "totp_geheim", "TEXT NOT NULL DEFAULT ''"),
    ("gebruiker", "totp_stap", "INTEGER NOT NULL DEFAULT 0"),
    ("gebruiker", "herstelcodes", "TEXT NOT NULL DEFAULT ''"),
    # 1.32.0 ontslag tijdens tijdelijk ontslag: gaat in op de dag waarop het lidmaatschap herleeft (X 2, X 10)
    ("tijdelijk_ontslag", "ontslag_reden", "TEXT NOT NULL DEFAULT ''"),
    ("tijdelijk_ontslag", "ontslag_toelichting", "TEXT NOT NULL DEFAULT ''"),
    ("tijdelijk_ontslag", "ontslag_gemeld", "TEXT NOT NULL DEFAULT ''"),
]


# Verhoog bij elke wijziging van het schema. Een back-up met een hoger nummer komt van een nieuwere versie van de
# app en kan niet worden teruggezet.
SCHEMA_VERSIE = 19


def init(con: sqlite3.Connection):
    con.executescript(SCHEMA)
    for tabel, kolom, definitie in MIGRATIES:
        if kolom not in {r["name"] for r in con.execute(f"PRAGMA table_info({tabel})")}:
            con.execute(f"ALTER TABLE {tabel} ADD COLUMN {kolom} {definitie}")
    _lijst_uniek_per_kieskring(con)
    oud = con.execute("PRAGMA user_version").fetchone()[0]
    if 0 < oud < 12:
        # 1.12.0: uiterste datums volgens de Algemene termijnenwet. Alleen open benoemingen; een verlenging is altijd
        # in het voordeel van de benoemde.
        from . import termijnen
        for b in con.execute("SELECT id, datum, termijn_dagen, uiterste_datum FROM benoeming WHERE status='open'").fetchall():
            nieuw = termijnen.einde(b["datum"], b["termijn_dagen"], con)[0]
            if nieuw != b["uiterste_datum"]:
                con.execute("UPDATE benoeming SET uiterste_datum=? WHERE id=?", (nieuw, b["id"]))
                log(con, None, None, "termijn verlengd (Algemene termijnenwet)",
                    {"benoeming": b["id"], "was": b["uiterste_datum"], "wordt": nieuw})
    if oud < 13:
        # 1.13.0: meldingen over de mededeling (W 7) alleen voor benoemingen vanaf nu; oudere zijn al afgehandeld
        con.execute("INSERT OR IGNORE INTO instelling (sleutel, waarde) VALUES ('w7_meldingen_vanaf', date('now'))"
                    if oud > 0 else "INSERT OR IGNORE INTO instelling (sleutel, waarde) VALUES ('w7_meldingen_vanaf', '0000-00-00')")
    if oud < SCHEMA_VERSIE:
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSIE}")


def _lijst_uniek_per_kieskring(con):
    """1.17.0: de tabel lijst had UNIQUE (periode_id, nr). Bij een lijstengroep heeft hetzelfde nummer meer lijsten
    (per kieskring). SQLite kan een UNIQUE-regel niet wijzigen; de tabel wordt daarom opnieuw opgebouwd."""
    sql = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='lijst'").fetchone()
    if sql is None or "UNIQUE (periode_id, nr)" not in sql[0]:
        return
    con.execute("PRAGMA foreign_keys = OFF")
    try:
        con.execute("BEGIN")
        con.execute("""CREATE TABLE lijst_nieuw (
  id INTEGER PRIMARY KEY,
  periode_id INTEGER NOT NULL REFERENCES periode(id) ON DELETE CASCADE,
  nr INTEGER NOT NULL,
  naam TEXT NOT NULL,
  type TEXT NOT NULL DEFAULT '',
  stemmen INTEGER,
  zetels INTEGER,
  kieskringen TEXT NOT NULL DEFAULT '',
  groep INTEGER NOT NULL DEFAULT 0,
  UNIQUE (periode_id, nr, kieskringen)
)""")
        con.execute("INSERT INTO lijst_nieuw (id, periode_id, nr, naam, type, stemmen, zetels, kieskringen, groep) "
                    "SELECT id, periode_id, nr, naam, type, stemmen, zetels, kieskringen, groep FROM lijst")
        con.execute("DROP TABLE lijst")
        con.execute("ALTER TABLE lijst_nieuw RENAME TO lijst")
        fout = con.execute("PRAGMA foreign_key_check").fetchall()
        if fout:
            raise RuntimeError(f"foreign_key_check na ombouw lijst: {fout[:5]}")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.execute("PRAGMA foreign_keys = ON")


def instelling(con, sleutel: str, standaard: str = "") -> str:
    r = con.execute("SELECT waarde FROM instelling WHERE sleutel=?", (sleutel,)).fetchone()
    return r["waarde"] if r else standaard


def zet_instelling(con, sleutel: str, waarde) -> None:
    con.execute("INSERT INTO instelling (sleutel, waarde) VALUES (?,?) ON CONFLICT(sleutel) DO UPDATE SET waarde=excluded.waarde",
                (sleutel, str(waarde)))


@contextmanager
def transactie(con: sqlite3.Connection):
    con.execute("BEGIN")
    try:
        yield con
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def log(con, gebruiker_id, periode_id, actie, details=""):
    """Regel in het logboek. In de technische log komt alleen de actie, zonder details (geen persoonsgegevens)."""
    import logging
    logging.getLogger("zetelwacht").log(
        logging.WARNING if actie in ("inloggen mislukt", "inloggen geblokkeerd") else logging.INFO,
        "logboek: %s (gebruiker %s%s)", actie, gebruiker_id if gebruiker_id is not None else "-",
        f", periode {periode_id}" if periode_id is not None else "")
    if not isinstance(details, str):
        details = json.dumps(details, ensure_ascii=False)
    con.execute("INSERT INTO logboek (gebruiker_id, periode_id, actie, details, op) VALUES (?,?,?,?,?)",
                (gebruiker_id, periode_id, actie, details, nu()))
