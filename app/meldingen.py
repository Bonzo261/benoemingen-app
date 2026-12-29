"""Meldingen voor het dashboard: wat verlopen is, wat binnenkort afloopt en wat nog moet gebeuren.

Meldingen worden telkens opnieuw berekend uit de gegevens. Ze verdwijnen vanzelf zodra de zaak is afgehandeld;
wegklikken is daarom niet nodig. Een medewerker ziet alleen meldingen over zijn eigen organen; de appbeheerder ziet
daarnaast meldingen over back-ups, externe opslag, feestdagen en niet opgeslagen brieven.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from . import aanduidingen, backup, db, deelname, extern, nakijken, overzicht, register, termijnen

NIVEAUS = {  # volgorde op het scherm
    "verlopen": "Verlopen",
    "binnenkort": "Binnenkort",
    "te_doen": "Te doen",
    "nakijken": "Nakijken (vier ogen)",
    "register": "Register van aanduidingen",
    "beheer": "Beheer",
}
BINNENKORT_DAGEN = 3          # aannemen en benoemen
BINNENKORT_VERVANGING = 14    # einde tijdelijke vervanging


def _naam(r) -> str:
    return " ".join(x for x in (r["voorletters"], r["tussenvoegsel"], r["achternaam"]) if x)


def _dag(iso: str) -> str:
    return f"{iso[8:10]}-{iso[5:7]}-{iso[:4]}" if iso else ""


def _m(uit, niveau, tekst, link, orgaan, datum="", soort=""):
    uit.append({"niveau": niveau, "tekst": tekst, "link": link, "orgaan": orgaan, "datum": datum or "", "soort": soort})


def voor_periode(con, o, p, vandaag: date) -> list[dict]:
    uit: list[dict] = []
    v = vandaag.isoformat()
    grens = (vandaag + timedelta(days=BINNENKORT_DAGEN)).isoformat()
    orgaan = o["naam"]

    for b in con.execute(
            "SELECT b.*, k.voorletters, k.tussenvoegsel, k.achternaam, k.onverenigbaar, k.onverenigbaar_toelichting "
            "FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id WHERE b.periode_id=? AND b.status IN ('open','aangenomen') "
            "ORDER BY b.uiterste_datum", (p["id"],)):
        link = f"/kandidaat/{b['kandidaat_id']}"
        if b["status"] == "open":
            if b["uiterste_datum"] < v:
                _m(uit, "verlopen", f"{_naam(b)}: de termijn om de benoeming aan te nemen is op {_dag(b['uiterste_datum'])} "
                   "verstreken. Leg vast of er bericht kwam; zonder bericht geldt de benoeming als niet aangenomen (V 2).",
                   link, orgaan, b["uiterste_datum"], "aannemen")
            elif b["uiterste_datum"] <= grens:
                _m(uit, "binnenkort", f"{_naam(b)}: uiterlijk {_dag(b['uiterste_datum'])} laten weten of de benoeming wordt "
                   "aangenomen.", link, orgaan, b["uiterste_datum"], "aannemen")
        else:
            _m(uit, "te_doen", f"{_naam(b)} heeft de benoeming aangenomen; het besluit over de toelating moet nog worden "
               "vastgelegd.", link, orgaan, b["status_datum"] or b["datum"], "toelating")
        kand = con.execute("SELECT * FROM kandidaat WHERE id=?", (b["kandidaat_id"],)).fetchone()
        elders = [a for a in overzicht.andere_organen(con, kand, {"is_appbeheerder": 1}) if a["status"] in ("lid", "benoemd")]
        if elders:
            _m(uit, "te_doen", f"{_naam(b)} is ook {elders[0]['status']} van {elders[0]['orgaan']}. Van belang voor de toelating "
               "(V 4 Kieswet).", link, orgaan, b["uiterste_datum"], "elders")
        functie = register.onverenigbaar(b)
        if functie:
            _m(uit, "te_doen", f"{_naam(b)} is {functie}. Benoemen mag; vóór de toelating moet de functie zijn neergelegd "
               "(V 4 Kieswet).", link, orgaan, b["uiterste_datum"], "onverenigbaar")

    for vac in con.execute(
            "SELECT v.*, k.voorletters, k.tussenvoegsel, k.achternaam, l.nr FROM vacature v JOIN kandidaat k ON k.id=v.kandidaat_id "
            "JOIN lijst l ON l.id=v.lijst_id WHERE v.periode_id=? AND v.status='open' ORDER BY v.datum", (p["id"],)):
        uiterst, _ = register.termijn_csb(con, vac)
        wie = "vervanger" if vac["soort"] == "tijdelijk" else "opvolger"
        link = f"/vacature/{vac['id']}"
        tekst = f"Lijst {vac['nr']}, plaats van {_naam(vac)}: {wie} benoemen uiterlijk {_dag(uiterst)} (W 1)."
        if uiterst < v:
            _m(uit, "verlopen", tekst.replace("benoemen uiterlijk", "de termijn om te benoemen verstreek op"), link, orgaan, uiterst, "benoemen")
        elif uiterst <= grens:
            _m(uit, "binnenkort", tekst, link, orgaan, uiterst, "benoemen")
        else:
            _m(uit, "te_doen", tekst, link, orgaan, uiterst, "benoemen")

    vanaf = db.instelling(con, "w7_meldingen_vanaf", "0000-00-00") or "0000-00-00"
    for b in con.execute(
            "SELECT b.*, k.voorletters, k.tussenvoegsel, k.achternaam FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id "
            "WHERE b.periode_id=? AND b.soort='vacature' AND b.datum >= ? AND (b.mededeling_datum IS NULL OR b.afschrift_datum IS NULL) "
            "ORDER BY b.datum", (p["id"], vanaf)):
        wat = " en ".join(x for x, ontbreekt in (("mededeling in het blad", b["mededeling_datum"] is None),
                                                  ("afschrift aan het orgaan", b["afschrift_datum"] is None)) if ontbreekt)
        _m(uit, "te_doen", f"Benoeming van {_naam(b)} op {_dag(b['datum'])}: {wat} nog vastleggen (W 7).",
           f"/kandidaat/{b['kandidaat_id']}", orgaan, b["datum"], "w7")

    grens_v = (vandaag + timedelta(days=BINNENKORT_VERVANGING)).isoformat()
    for x in register.lopende_vervangingen(con, p["id"]):
        if x["t"]["einddatum"] <= grens_v:
            _m(uit, "binnenkort", f"De tijdelijke vervanging van {_naam(x['lid'])} eindigt van rechtswege op "
               f"{_dag(x['t']['einddatum'])}; {_naam(x['lid'])} neemt dan de plaats weer in (X 13).",
               f"/kandidaat/{x['lid']['id']}", orgaan, x["t"]["einddatum"], "vervanging")

    for k in con.execute("SELECT k.* FROM kandidaat k WHERE k.periode_id=? AND k.status IN ('benoemd','lid') AND NOT EXISTS "
                         "(SELECT 1 FROM adres a WHERE a.kandidaat_id=k.id)", (p["id"],)):
        _m(uit, "te_doen", f"{_naam(k)} heeft geen correspondentieadres; er kan geen brief worden gemaakt.",
           f"/kandidaat/{k['id']}", orgaan, "", "adres")

    try:
        ctl = aanduidingen.controle(con, p["id"])
    except Exception:  # noqa: BLE001 — een register zonder gegevens mag het dashboard niet breken
        ctl = None
    if ctl:
        for r in ctl["regels"]:
            if r["soort"] == "schrappen":
                _m(uit, "register", f"{r['a']['aanduiding']}: deed niet mee aan {p['verkiezing_id']}. Advies: schrappen "
                   "(zevende lid, onder d).", f"/periode/{p['id']}#register", orgaan, "", "schrappen")
            if r["waarborgsom"]:
                _m(uit, "register", f"{r['a']['aanduiding']}: de waarborgsom kan worden terugbetaald.",
                   f"/aanduiding/{r['a']['id']}", orgaan, "", "waarborgsom")
    return uit


def voor_plannen(con, o, vandaag: date) -> list[dict]:
    uit = []
    for p in deelname.plannen(con, o["id"]):
        if (p["datum"] or "") < vandaag.isoformat():
            continue
        r = deelname.regels(con, p)
        n = sum(len(x["waarschuwingen"]) for x in r["mee"])
        if n:
            _m(uit, "register", f"{p['naam']}: {n} waarschuwing{'en' if n != 1 else ''} bij de deelnemende partijen of logo's "
               "voor de drukker.", f"/orgaan/{o['id']}/register/verkiezing?plan={p['id']}", o["naam"], p["datum"], "drukker")
    return uit


def voor_beheer(con, vandaag: date) -> list[dict]:
    uit = []
    from . import logboek
    n = logboek.mislukt_recent(con)
    if n >= logboek.WAARSCHUW_MISLUKT_24U:
        _m(uit, "beheer", f"{n} mislukte of geblokkeerde inlogpogingen in de afgelopen 24 uur.",
           "/beheer/logboek?soort=inloggen&q=mislukt", "", "", "inloggen")
    b = backup.instellingen(con)
    if b.get("laatste_fout"):
        _m(uit, "beheer", f"De laatste automatische back-up is mislukt ({b['laatste_fout']}).", "/beheer/backup", "", "", "backup")
    elif b.get("backup_aan") == "1" and b.get("laatste"):
        try:
            laatst = datetime.fromisoformat(str(b["laatste"]).replace(" ", "T")[:19])
            if datetime.now() - laatst > timedelta(days=2):
                _m(uit, "beheer", f"De laatste automatische back-up is van {laatst:%d-%m-%Y}. Draait de app wel?",
                   "/beheer/backup", "", "", "backup")
        except ValueError:
            pass
    e = extern.instellingen(con)
    if e.get("aan") and e.get("laatste_fout"):
        _m(uit, "beheer", f"Kopiëren naar externe opslag is mislukt ({e['laatste_fout']}).", "/beheer/backup", "", "", "extern")
    c = termijnen.laatste_controle(con)
    if c and c.get("status") in ("afwijkend", "onbekend"):
        _m(uit, "beheer", "Feestdagen: " + c["tekst"], "/beheer/feestdagen", "", "", "feestdagen")
    elif c and c.get("status") == "fout" and termijnen.online_aan() and _fouten_op_rij(con) >= 3:
        _m(uit, "beheer", "De online controle van de feestdagen lukt al een paar keer niet. Heeft de server internet? Zet "
           "anders BENOEMINGEN_FEESTDAGEN_ONLINE=0. De app rekent intussen met de eigen lijst.", "/beheer/feestdagen", "",
           "", "feestdagen")
    oud = (vandaag - timedelta(days=7)).isoformat()
    n = con.execute("SELECT COUNT(*) FROM sjabloon_concept WHERE op < ?", (oud,)).fetchone()[0]
    if n:
        _m(uit, "beheer", f"{n} ingelezen brie{'ven' if n != 1 else 'f'} bij Sjablonen {'zijn' if n != 1 else 'is'} nog niet "
           "opgeslagen (wordt na 30 dagen opgeruimd).", "/sjablonen", "", "", "concept")
    return uit


def _fouten_op_rij(con) -> int:
    n = 0
    for r in con.execute("SELECT details FROM logboek WHERE actie='feestdagen online controle' ORDER BY id DESC LIMIT 5"):
        if '"fout"' in (r["details"] or ""):
            n += 1
        else:
            break
    return n


def voor_nakijken(con, gebruiker) -> list[dict]:
    """Documenten die bij deze gebruiker ter controle liggen, en opmerkingen op wat hij zelf voorlegde."""
    uit: list[dict] = []
    for c in nakijken.voor_mij(con, gebruiker):
        _m(uit, "nakijken", f"{c['titel']}: voorgelegd door {c['vrager']}" + (f" ({c['toelichting']})" if c["toelichting"] else "")
           + ".", f"/document/{c['document_id']}", c["orgaan"], c["gevraagd_op"][:10], "nakijken")
    for c in con.execute(
            "SELECT c.*, d.titel, b.naam AS beoordelaar, o.naam AS orgaan FROM document_controle c JOIN document d ON d.id=c.document_id "
            "JOIN periode p ON p.id=d.periode_id JOIN orgaan o ON o.id=p.orgaan_id LEFT JOIN gebruiker b ON b.id=c.beoordeeld_door "
            "WHERE c.status='opmerking' AND c.gevraagd_door=? AND p.status='actief' AND c.id IN "
            "(SELECT MAX(id) FROM document_controle GROUP BY document_id) ORDER BY c.beoordeeld_op", (gebruiker["id"],)):
        _m(uit, "nakijken", f"{c['titel']}: opmerking van {c['beoordelaar']}.", f"/document/{c['document_id']}", c["orgaan"],
           (c["beoordeeld_op"] or "")[:10], "opmerking")
    return uit


def meldingen(con, gebruiker, organen, vandaag: date | None = None) -> list[dict]:
    vandaag = vandaag or date.today()
    uit: list[dict] = []
    for o in organen:
        p = con.execute("SELECT * FROM periode WHERE orgaan_id=? AND status='actief' ORDER BY verkiezingsdatum DESC LIMIT 1",
                        (o["id"],)).fetchone()
        if p:
            uit += voor_periode(con, o, p, vandaag)
        uit += voor_plannen(con, o, vandaag)
    uit += voor_nakijken(con, gebruiker)
    if gebruiker["is_appbeheerder"]:
        uit += voor_beheer(con, vandaag)
    volgorde = list(NIVEAUS)
    uit.sort(key=lambda m: (volgorde.index(m["niveau"]), m["datum"] or "9999", m["orgaan"], m["tekst"]))
    return uit


def gegroepeerd(lijst: list[dict]) -> list[tuple[str, str, list[dict]]]:
    return [(k, t, [m for m in lijst if m["niveau"] == k]) for k, t in NIVEAUS.items() if any(m["niveau"] == k for m in lijst)]
