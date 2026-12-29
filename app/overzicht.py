"""Overzicht per zittingsperiode: samenstelling per lijst, de volgende in aanmerking komende kandidaten, de tijdlijn
per zetel, en het signaal dat dezelfde persoon ook bij een ander orgaan voorkomt."""
from __future__ import annotations

from . import auth, register

NIET_DOORGEGAAN = ("niet_aangenomen", "niet_toegelaten")
VERTREK = ("ontslag", "overlijden", "einde_lidmaatschap") + register.REDENEN_BESTUURDER
BENOEMING_STATUS = {"open": "benoemd, nog geen antwoord", "aangenomen": "aangenomen, toelating nog niet besloten",
                    "toegelaten": "toegelaten", "niet_aangenomen": "niet aangenomen", "niet_toegelaten": "niet toegelaten"}


def _naam(k) -> str:
    return register._naam(k)


def _dag(iso: str | None) -> str:
    return f"{iso[8:10]}-{iso[5:7]}-{iso[:4]}" if iso else ""


# ------------------------------------------------------------------ samenstelling

def volgende(con, lijst_id: int, aantal: int = 3) -> list:
    """De eerstvolgende kandidaten die bij een nieuwe (vaste) plaats van deze lijst in aanmerking komen."""
    proef = {"id": -1, "soort": "vast", "reden": "ontslag", "kandidaat_id": -1, "benoeming_id": None, "datum": "9999-12-31"}
    uit = []
    for k in con.execute("SELECT * FROM kandidaat WHERE lijst_id=? ORDER BY rang", (lijst_id,)):
        if k["gekozen"] and k["status"] == "kandidaat":
            continue
        if register.uitsluitingsreden(con, k, proef) is None:
            uit.append(k)
            if len(uit) >= aantal:
                break
    return uit


def samenstelling(con, pid: int) -> list[dict]:
    rijen = []
    for l in con.execute("SELECT * FROM lijst WHERE periode_id=? ORDER BY nr", (pid,)).fetchall():
        bij = con.execute("SELECT COUNT(*) FROM zetel_overgang WHERE periode_id=? AND naar_lijst_id=?", (pid, l["id"])).fetchone()[0]
        af = con.execute("SELECT COUNT(*) FROM zetel_overgang WHERE periode_id=? AND van_lijst_id=? AND "
                         "(naar_lijst_id IS NULL OR naar_lijst_id<>van_lijst_id)", (pid, l["id"])).fetchone()[0]
        leden = con.execute("SELECT * FROM kandidaat WHERE lijst_id=? AND status='lid' ORDER BY rang", (l["id"],)).fetchall()
        tijdelijk = con.execute("SELECT * FROM kandidaat WHERE lijst_id=? AND status='tijdelijk_ontslag' ORDER BY rang",
                                (l["id"],)).fetchall()
        benoemd = con.execute(
            "SELECT k.*, b.status AS b_status FROM kandidaat k JOIN benoeming b ON b.kandidaat_id=k.id "
            "WHERE k.lijst_id=? AND b.status IN ('open','aangenomen') ORDER BY k.rang", (l["id"],)).fetchall()
        open_ = con.execute("SELECT COUNT(*) FROM vacature WHERE lijst_id=? AND status='open'", (l["id"],)).fetchone()[0]
        if not (l["zetels"] or leden or tijdelijk or benoemd or bij):
            continue
        rijen.append({"l": l, "zetels_uitslag": l["zetels"] or 0, "zetels_nu": (l["zetels"] or 0) + bij - af,
                      "leden": leden, "tijdelijk": tijdelijk, "benoemd": benoemd, "open": open_,
                      "volgende": volgende(con, l["id"])})
    return rijen


# ------------------------------------------------------------------ tijdlijn per zetel

def _vacature_na_benoeming(con, b, gebruikt: set):
    """De vacature die ontstond doordat benoeming b niet doorging."""
    v = con.execute("SELECT * FROM vacature WHERE benoeming_id=? ORDER BY id LIMIT 1", (b["id"],)).fetchone()
    if v is None:  # vacatures van vóór 1.13.0
        v = con.execute("SELECT * FROM vacature WHERE kandidaat_id=? AND reden IN ('niet_aangenomen','geacht_niet_aangenomen',"
                        "'niet_toegelaten') AND soort=? ORDER BY id", (b["kandidaat_id"], "vast" if b["vacature_id"] is None
                        else _soort(con, b))).fetchall()
        v = next((x for x in v if x["id"] not in gebruikt), None)
    return v


def _soort(con, b) -> str:
    v = con.execute("SELECT soort FROM vacature WHERE id=?", (b["vacature_id"],)).fetchone()
    return v["soort"] if v else "vast"


def _benoeming_in(con, v):
    return con.execute("SELECT * FROM benoeming WHERE vacature_id=? ORDER BY id LIMIT 1", (v["id"],)).fetchone()


def _kand(con, kid):
    return con.execute("SELECT k.*, l.nr AS lijst_nr FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE k.id=?",
                       (kid,)).fetchone()


def _vacature_stap(con, v, gebruikt, gebeurtenissen):
    gebruikt.add(v["id"])
    weg = _kand(con, v["kandidaat_id"])
    if v["reden"] not in ("niet_aangenomen", "geacht_niet_aangenomen", "niet_toegelaten"):
        gebeurtenissen.append({"datum": v["datum"], "soort": "open",
                               "tekst": f"Plaats open: {_naam(weg)} {register.REDENEN_VACATURE.get(v['reden'], v['reden'])}.",
                               "link": f"/vacature/{v['id']}"})
    ov = con.execute("SELECT zo.*, l.nr FROM zetel_overgang zo LEFT JOIN lijst l ON l.id=zo.naar_lijst_id WHERE vacature_id=?",
                     (v["id"],)).fetchone()
    if ov is not None and ov["naar_lijst_id"] and ov["naar_lijst_id"] != ov["van_lijst_id"]:
        gebeurtenissen.append({"datum": v["datum"], "soort": "overgang",
                               "tekst": f"Lijstuitputting: de zetel gaat over naar lijst {ov['nr']} (W 4, eerste lid)"
                               + (" na loting (W 5)" if ov["loting"] else "") + ".", "link": f"/vacature/{v['id']}"})
    if v["status"] == "geen_opvolger":
        gebeurtenissen.append({"datum": v["datum"], "soort": "einde", "tekst": "Geen opvolger benoemd (W 4, tweede lid).",
                               "link": f"/vacature/{v['id']}"})
        return None
    return _benoeming_in(con, v)


def _volg(con, b, gebruikt: set, gebeurtenissen: list, diepte=0, stand: dict | None = None):
    """Volgt een (vaste) zetel vanaf benoeming b. Geeft het lid (kandidaat) of None.
    Is dat lid nu tijdelijk ontslagen (X 10) en is de vervanger toegelaten, dan komt die in stand["vervanger"]."""
    stand = {} if stand is None else stand
    while b is not None and diepte < 200:
        diepte += 1
        k = _kand(con, b["kandidaat_id"])
        wanneer = "na de uitslag" if b["soort"] == "uitslag" else "in de opengevallen plaats"
        gebeurtenissen.append({"datum": b["datum"], "soort": "benoeming", "kandidaat_id": k["id"],
                               "tekst": f"{_naam(k)} (lijst {k['lijst_nr']}, nr. {k['positie']}) benoemd {wanneer}: "
                                        f"{BENOEMING_STATUS.get(b['status'], b['status'])}"
                                        + (f" op {_dag(b['status_datum'])}" if b["status_datum"] and b["status"] != "open" else "")
                                        + ".", "link": f"/kandidaat/{k['id']}"})
        if b["status"] in ("open", "aangenomen"):
            return None
        if b["status"] in NIET_DOORGEGAAN:
            v = _vacature_na_benoeming(con, b, gebruikt)
            if v is None:
                return None
            b = _vacature_stap(con, v, gebruikt, gebeurtenissen)
            continue
        # toegelaten: lid tot vertrek; tijdelijke ontslagen tussendoor
        vertrek = None
        for v in con.execute("SELECT * FROM vacature WHERE kandidaat_id=? AND soort='vast' AND datum>=? ORDER BY datum, id",
                             (k["id"], b["datum"])).fetchall():
            if v["id"] not in gebruikt and v["reden"] not in ("niet_aangenomen", "geacht_niet_aangenomen", "niet_toegelaten"):
                vertrek = v
                break
        tot = vertrek["datum"] if vertrek else "9999-12-31"
        stand.pop("vervanger", None)
        for t in con.execute("SELECT * FROM tijdelijk_ontslag WHERE kandidaat_id=? AND ingangsdatum>=? AND ingangsdatum<=? "
                             "ORDER BY ingangsdatum", (k["id"], b["datum"], tot)).fetchall():
            gebeurtenissen.append({"datum": t["ingangsdatum"], "soort": "tijdelijk",
                                   "tekst": f"Tijdelijk ontslag van {_naam(k)} "
                                            f"({register.REDENEN_TIJDELIJK.get(t['reden'], (t['reden'],))[0]}) tot {_dag(t['einddatum'])}"
                                            + (" (afgelopen)." if t["status"] == "afgelopen" else "."), "link": f"/kandidaat/{k['id']}"})
            for vv in con.execute("SELECT * FROM vacature WHERE tijdelijk_id=? ORDER BY id", (t["id"],)).fetchall():
                gebruikt.add(vv["id"])
                bv = _benoeming_in(con, vv)
                if bv is not None:
                    kv = _kand(con, bv["kandidaat_id"])
                    gebeurtenissen.append({"datum": bv["datum"], "soort": "vervanger", "kandidaat_id": kv["id"],
                                           "tekst": f"Vervanger: {_naam(kv)} (lijst {kv['lijst_nr']}, nr. {kv['positie']}): "
                                                    f"{BENOEMING_STATUS.get(bv['status'], bv['status'])}.",
                                           "link": f"/kandidaat/{kv['id']}"})
                    if t["status"] != "afgelopen" and bv["status"] == "toegelaten":
                        stand["vervanger"] = {"kandidaat": kv, "lid": k, "tot": t["einddatum"]}
        if vertrek is None:
            return k
        if k["status"] == "lid" and k["lid_tot_opvolger"] == vertrek["id"]:
            # wethouder of gedeputeerde: blijft lid tot de toelating van de opvolger (art. 13 lid 2 onder b)
            gebeurtenissen.append({"datum": vertrek["datum"], "soort": "tijdelijk",
                                   "tekst": f"{_naam(k)} blijft lid tot de toelating van de opvolger.",
                                   "link": f"/kandidaat/{k['id']}"})
            b = _vacature_stap(con, vertrek, gebruikt, gebeurtenissen)
            nu = _volg(con, b, gebruikt, gebeurtenissen, diepte, stand) if b is not None else None
            return nu or k
        b = _vacature_stap(con, vertrek, gebruikt, gebeurtenissen)
    return None


def tijdlijnen(con, pid: int) -> list[dict]:
    gebruikt: set = set()
    zetels = []
    for b in con.execute("SELECT b.* FROM benoeming b JOIN kandidaat k ON k.id=b.kandidaat_id WHERE b.periode_id=? "
                         "AND b.soort='uitslag' ORDER BY (SELECT nr FROM lijst WHERE id=k.lijst_id), k.rang", (pid,)).fetchall():
        start = _kand(con, b["kandidaat_id"])
        gebeurtenissen: list = []
        stand: dict = {}
        nu = _volg(con, b, gebruikt, gebeurtenissen, stand=stand)
        zetels.append({"lijst_nr": start["lijst_nr"], "nu": nu, "vervanger": stand.get("vervanger") if nu else None,
                       "gebeurtenissen": gebeurtenissen,
                       "wisselingen": sum(1 for g in gebeurtenissen if g["soort"] == "benoeming") - 1})
    for i, z in enumerate(zetels, 1):
        z["nr"] = i
    return zetels


# ------------------------------------------------------------------ dezelfde persoon bij een ander orgaan

def andere_organen(con, k, gebruiker) -> list[dict]:
    """Kandidaten in actieve periodes van andere organen met dezelfde naam, voorletters en geboortedatum.
    Een link alleen als de gebruiker dat orgaan mag zien."""
    if not k["geboortedatum"] or not k["achternaam"]:
        return []
    eigen_orgaan = con.execute("SELECT orgaan_id FROM periode WHERE id=?", (k["periode_id"],)).fetchone()["orgaan_id"]
    zichtbaar = {o["id"] for o in auth.zichtbare_organen(con, gebruiker)}
    uit = []
    for r in con.execute(
            "SELECT k.id, k.status, o.id AS orgaan_id, o.naam AS orgaan, p.verkiezing_id FROM kandidaat k "
            "JOIN periode p ON p.id=k.periode_id JOIN orgaan o ON o.id=p.orgaan_id "
            "WHERE p.status='actief' AND o.id<>? AND k.geboortedatum=? AND lower(k.achternaam)=lower(?) "
            "AND lower(replace(k.voorletters,' ',''))=lower(replace(?,' ','')) AND lower(k.tussenvoegsel)=lower(?)",
            (eigen_orgaan, k["geboortedatum"], k["achternaam"], k["voorletters"], k["tussenvoegsel"])):
        uit.append({"orgaan": r["orgaan"], "verkiezing": r["verkiezing_id"], "status": r["status"],
                    "kandidaat_id": r["id"] if r["orgaan_id"] in zichtbaar else None})
    return uit


# ------------------------------------------------------------------ geschiedenis per kandidaat (periodepagina)

KORT_VERTREK = {"ontslag": "ontslag", "overlijden": "overleden", "einde_lidmaatschap": "einde lidmaatschap (X 1)",
                "wethouder": "ontslag: benoemd tot wethouder", "gedeputeerde": "ontslag: benoemd tot gedeputeerde",
                "minister": "ontslag: benoemd tot minister of staatssecretaris",
                "eilandgedeputeerde": "ontslag: benoemd tot eilandgedeputeerde"}


def geschiedenis(con, pid: int) -> dict[int, list[dict]]:
    """Per kandidaat de gebeurtenissen in deze periode, op datum: benoemingen en hun afloop, vertrek, tijdelijk ontslag
    en verklaringen W 2. Alleen kandidaten met minstens één gebeurtenis staan erin."""
    uit: dict[int, list[dict]] = {}

    def voeg(kid, datum, tekst, toelichting=""):
        uit.setdefault(kid, []).append({"datum": datum or "", "tekst": tekst, "toelichting": toelichting})

    for b in con.execute("SELECT b.*, v.soort AS vsoort FROM benoeming b LEFT JOIN vacature v ON v.id=b.vacature_id "
                         "WHERE b.periode_id=? ORDER BY b.id", (pid,)):
        wat = ("benoemd na de uitslag" if b["soort"] == "uitslag" else
               "benoemd als tijdelijk vervanger" if b["vsoort"] == "tijdelijk" else "benoemd in opengevallen plaats")
        voeg(b["kandidaat_id"], b["datum"], wat)
        if b["status"] != "open":
            voeg(b["kandidaat_id"], b["status_datum"], BENOEMING_STATUS.get(b["status"], b["status"]).split(",")[0])
    for v in con.execute("SELECT * FROM vacature WHERE periode_id=? AND soort='vast' ORDER BY id", (pid,)):
        if v["reden"] in KORT_VERTREK:
            voeg(v["kandidaat_id"], v["datum"], KORT_VERTREK[v["reden"]], v["toelichting"])
    for t in con.execute("SELECT * FROM tijdelijk_ontslag WHERE periode_id=? ORDER BY id", (pid,)):
        reden = register.REDENEN_TIJDELIJK.get(t["reden"], (t["reden"],))[0]
        voeg(t["kandidaat_id"], t["ingangsdatum"], f"tijdelijk ontslag ({reden}) tot {_dag(t['einddatum'])}"
             + (", afgelopen" if t["status"] == "afgelopen" else ""))
    for r in con.execute("SELECT r.*, w.voorletters, w.tussenvoegsel, w.achternaam FROM verklaring r "
                         "LEFT JOIN vacature v ON v.id=r.vacature_id LEFT JOIN kandidaat w ON w.id=v.kandidaat_id "
                         "WHERE r.periode_id=? ORDER BY r.id", (pid,)):
        wat = "verklaring W 2: alle plaatsen" if r["reikwijdte"] == "alle" else f"verklaring W 2: plaats van {_naam(r)}"
        voeg(r["kandidaat_id"], r["datum"], wat + (f" (ingetrokken {_dag(r['ingetrokken_op'][:10])})" if r["ingetrokken_op"] else ""),
             r["toelichting"])
    for lijst in uit.values():
        lijst.sort(key=lambda x: x["datum"])
    return uit


def restzetels(con, pid: int) -> dict[int, int]:
    """Per lijst (niet in een lijstengroep) het aantal restzetels: zetels min volle zetels (stemcijfer gedeeld door de
    kiesdeler, naar beneden afgerond). Zonder stemcijfers of zetels: leeg."""
    p = con.execute("SELECT zetels FROM periode WHERE id=?", (pid,)).fetchone()
    lijsten = con.execute("SELECT * FROM lijst WHERE periode_id=?", (pid,)).fetchall()
    totaal = sum(l["stemmen"] or 0 for l in lijsten)
    if not totaal or not p["zetels"] or any(l["stemmen"] is None for l in lijsten):
        return {}
    return {l["id"]: max(0, (l["zetels"] or 0) - (l["stemmen"] * p["zetels"]) // totaal)
            for l in lijsten if not l["groep"] and l["zetels"] is not None}
