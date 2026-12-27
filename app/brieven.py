"""Velden voor de documenten van een benoeming, en het maken en bewaren ervan.

Adresregel: brieven aan de benoemde gaan naar het correspondentieadres, of als er een
gemachtigde is naar de gemachtigde. Nooit naar de woonplaats van de kandidatenlijst.
Zonder adres maakt de app geen brief aan de benoemde.
"""
from __future__ import annotations

import json
from datetime import date

from . import db, documenten, handtekening, opmaak, register, sjablonen


class GeenAdres(ValueError):
    pass


def _lnaam(l, kk: dict) -> str:
    """Naam van de lijst voor in een brief; bij een lijstengroep met de kieskring(en)."""
    t = l["naam"] or "blanco"
    if l["groep"]:
        t += register.lijst_label(l, kk)[len(f"lijst {l['nr']} ({t})"):]
    return t


INLEIDING_UITGESLOTEN = ("Volgens artikel W 2 van de Kieswet worden de volgende kandidaten buiten beschouwing gelaten voor "
                         "benoeming (waarbij als woonplaats is genoemd de plaats die staat vermeld op de kandidatenlijst):")


def uitgesloten_in_besluit(uit: list[dict]) -> list[dict]:
    """De kandidaten die in het besluit staan: zonder de zittende of benoemde leden en zonder wie de plaats openliet.

    Benoemingen van vóór 1.18.0 bewaarden alleen deze kandidaten (zonder 'soort').
    """
    return [x for x in uit if x.get("soort", "overig") == "overig"]


def tabel_uitgesloten(uit: list[dict]) -> opmaak.Tabel:
    """De kandidaten als tabel. Benoemingen van vóór 1.18.0 bewaarden de plaats op de lijst niet: dan geen kolom Nr."""
    met_nr = any(x.get("positie") for x in uit)
    rijen = []
    for x in uit:
        reden = x["reden"][:1].upper() + x["reden"][1:]
        rijen.append(([str(x.get("positie") or "")] if met_nr else []) + [x["naam"], x["woonplaats"], reden])
    if met_nr:
        return opmaak.Tabel(["Nr.", "Naam", "Woonplaats", "Reden"], rijen, [1.1, 4.6, 3.4, None])
    return opmaak.Tabel(["Naam", "Woonplaats", "Reden"], rijen, [5.2, 3.6, None])


def _naam(k):
    return " ".join(x for x in (k["voorletters"], k["tussenvoegsel"], k["achternaam"]) if x)


STIPPEL = "......................................................"


def _achternaam(k):
    return " ".join(x for x in (k["tussenvoegsel"], k["achternaam"]) if x)


def _op_een_regel(adres):
    return ", ".join(r.strip() for r in (adres or "").splitlines() if r.strip())


def aanhef(k) -> str:
    achter = " ".join(x for x in (k["tussenvoegsel"], k["achternaam"]) if x)
    achter = achter[:1].upper() + achter[1:]
    if k["geslacht"] == "female":
        return f"Geachte mevrouw {achter}"
    if k["geslacht"] == "male":
        return f"Geachte heer {achter}"
    return f"Geachte {_naam(k)}"


BLAD_W7 = {"GR": "het gemeenteblad", "PS": "het provinciaal blad", "AB": "het waterschapsblad"}


def blad_w7(categorie: str, orgaan: str = "") -> str:
    """Waar de mededeling van een benoeming (W 7) verschijnt. Eilandsraad en kiescollege van een openbaar lichaam
    (Bonaire, Sint Eustatius, Saba): het afkondigingsblad. Het kiescollege niet-ingezetenen: de Staatscourant, zoals de
    bekendmaking van de uitslag (artikel Pa 5 Kiesbesluit). Overig: tabel; anders de Staatscourant."""
    if categorie == "ER" or (categorie == "KC" and "niet-ingezetenen" not in (orgaan or "").lower()):
        return "het afkondigingsblad van het openbaar lichaam"
    return BLAD_W7.get(categorie, "de Staatscourant")


def bekendmaking_zin(categorie: str, orgaan: str) -> str:
    """W 7: van iedere benoeming wordt terstond mededeling gedaan; afschrift van het besluit aan het orgaan."""
    blad = blad_w7(categorie, orgaan)
    return (f"Van deze benoeming wordt terstond mededeling gedaan in {blad} (artikel W 7, eerste lid, van de Kieswet). "
            f"Een afschrift van dit besluit gaat naar {orgaan} (artikel W 7, tweede lid).")


def _onverenigbaar_zin(k, b, voor: str, categorie: str = "GR") -> str:
    """Alinea in de kennisgeving als de benoemde een met het lidmaatschap onverenigbare functie heeft (leeg = vervalt)."""
    f = register.onverenigbaar(k, categorie)
    if not f:
        return ""
    w = register.orgaanwet(categorie)
    if b["soort"] == "uitslag" and register.is_bestuurder(k, w) and w["tijdelijk_tot"]:
        if voor == "benoemde":
            return f"U bent {f}. Na de verkiezing mag u tijdelijk {w['lid']} en {f} zijn, {w['tijdelijk_tot']}."
        return f"De benoemde is {f}. Hij of zij mag tijdelijk {w['lid']} en {f} zijn, {w['tijdelijk_tot']}."
    extra = (" " + w["ontslag"].replace("Een " + w["bestuurder"], "Als " + w["bestuurder"] + " kunt u").replace(" kan ", " ")
             if register.is_bestuurder(k, w) else "")
    if voor == "benoemde":
        return (f"Volgens onze gegevens bent u {f}. Die functie is onverenigbaar met het lidmaatschap van {{orgaan}} "
                f"({w['onverenigbaar_bron']}). Neemt u de benoeming aan, dan moet u de functie neerleggen "
                "voordat over uw toelating wordt beslist (artikel V 4, eerste lid, van de Kieswet)." + extra
                + " Wilt u niet terugkeren, dan kunt u de benoeming niet aannemen.")
    return (f"Volgens onze gegevens is de benoemde {f}. Die functie is onverenigbaar met het lidmaatschap "
            f"({w['onverenigbaar_bron']}). Wilt u dit betrekken bij het onderzoek van de geloofsbrief (artikel V 4, eerste lid, "
            "van de Kieswet)?")


def context(con, benoeming_id: int) -> dict:
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (benoeming_id,)).fetchone()
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (b["kandidaat_id"],)).fetchone()
    l = con.execute("SELECT * FROM lijst WHERE id=?", (k["lijst_id"],)).fetchone()
    p = con.execute("SELECT * FROM periode WHERE id=?", (b["periode_id"],)).fetchone()
    o = con.execute("SELECT * FROM orgaan WHERE id=?", (p["orgaan_id"],)).fetchone()
    c = con.execute("SELECT * FROM csb WHERE id=?", (o["csb_id"],)).fetchone()
    v = con.execute("SELECT * FROM vacature WHERE id=?", (b["vacature_id"],)).fetchone() if b["vacature_id"] else None
    weg = con.execute("SELECT * FROM kandidaat WHERE id=?", (v["kandidaat_id"],)).fetchone() if v else None
    tijdelijk = v is not None and v["soort"] == "tijdelijk"
    t = con.execute("SELECT * FROM tijdelijk_ontslag WHERE id=?", (v["tijdelijk_id"],)).fetchone() if tijdelijk else None
    vervangen = con.execute("SELECT * FROM kandidaat WHERE id=?", (t["kandidaat_id"],)).fetchone() if t else None
    t_reden = register.REDENEN_TIJDELIJK.get(t["reden"], (t["reden"],))[0] if t else ""
    einde = documenten.lange_datum(t["einddatum"]) if t else ""
    # de vervanger is lid tot en met de dag vóór het herleven van het lidmaatschap van het vervangen lid (X 12, tweede lid)
    laatste_dag = (documenten.lange_datum(register.plus_dagen(v["einddatum"] or t["einddatum"], -1))
                   if tijdelijk and t else "")
    # aanleiding: neutraal (derde persoon), ook bruikbaar in de geloofsbrief aan het orgaan
    if b["soort"] == "uitslag":
        aanleiding = (f"Het centraal stembureau heeft op {documenten.lange_datum(p['uitslag_datum'] or b['datum'])} de uitslag "
                      f"vastgesteld van de verkiezing van de leden van {o['naam']}, gehouden op "
                      f"{documenten.lange_datum(p['verkiezingsdatum'])}.")
        reden = aanleiding
    elif tijdelijk:
        aanleiding = (f"{_naam(vervangen)} heeft met ingang van {documenten.lange_datum(t['ingangsdatum'])} tijdelijk ontslag "
                      f"als lid van {o['naam']} wegens {t_reden} (artikel X 10 van de Kieswet).")
        if v["reden"] != "tijdelijk_ontslag":
            aanleiding += f" De eerder benoemde vervanger, {_naam(weg)}, {register.REDENEN_VACATURE[v['reden']]}."
        reden = (aanleiding + " Volgens artikel X 12 van de Kieswet komt u in aanmerking voor benoeming als vervanger. "
                 f"Uw lidmaatschap eindigt van rechtswege met ingang van {einde}.")
    else:
        aanleiding = f"In {o['naam']} is een plaats open, omdat {_naam(weg)} {register.REDENEN_VACATURE[v['reden']]}."
        reden = aanleiding + " Volgens artikel W 1 van de Kieswet komt u als opvolger in aanmerking."
    vl = con.execute("SELECT * FROM lijst WHERE id=?", (v["lijst_id"],)).fetchone() if v else l
    ov = con.execute("SELECT * FROM zetel_overgang WHERE vacature_id=?", (v["id"],)).fetchone() if v else None
    kk = register.kieskring_namen(p)
    lu_zin, artikel = "", "artikel W 1"
    if ov is not None and ov["naar_lijst_id"] and ov["naar_lijst_id"] != vl["id"]:
        w3 = ov["stap"] == "w3"
        artikel = "de artikelen W 1 en W 3" if w3 else "de artikelen W 1 en W 4"
        lu_zin = (f"Op {register.lijst_label(vl, kk)} komt geen kandidaat meer voor benoeming in aanmerking "
                  "(lijstuitputting). "
                  + ("Die lijst maakt deel uit van een lijstengroep. Volgens artikel W 3 en artikel P 13 van de Kieswet gaat "
                     "de plaats over op een andere lijst van de groep: " if w3 else
                     "Volgens artikel W 4, eerste lid, en artikel P 10 van de Kieswet gaat de plaats over op ")
                  + register.lijst_label(l, kk)
                  + (f", na loting in de openbare zitting van het centraal stembureau van "
                     f"{documenten.lange_datum(ov['loting_datum'])} (artikel W 5)" if ov["loting"] else "") + ".")
    elif v and l["id"] != vl["id"] and vl["groep"]:
        # lijstengroep: W 1, tweede, derde of vijfde lid
        lid = "derde lid" if b["onthouden_lijst_id"] else ("tweede lid" if weg and weg["p16_onthouden_lijst_id"] == l["id"]
                                                          else "vijfde lid")
        artikel = f"artikel W 1, {lid},"
        lu_zin = (f"{register._hoofd(register.lijst_label(vl, kk))} maakt deel uit van een lijstengroep. Volgens artikel W 1, {lid}, van de "
                  f"Kieswet komt een kandidaat van {register.lijst_label(l, kk)} als opvolger in aanmerking"
                  + (": een kandidaat die op de gezamenlijke lijsten van de groep meer stemmen kreeg dan de voorkeurdrempel en "
                     "niet gekozen is." if lid == "derde lid" else
                     ", omdat aan die lijst eerder een zetel werd onthouden."))
    if lu_zin and not tijdelijk and b["soort"] != "uitslag":
        reden = aanleiding + " " + lu_zin + " U komt als opvolger in aanmerking."
    uit = uitgesloten_in_besluit(json.loads(b["uitgesloten"] or "[]"))
    blok = ""
    if uit:
        blok = ("Volgens artikel W 2 van de Kieswet blijven de volgende kandidaten buiten beschouwing "
                "(met de woonplaats zoals vermeld op de kandidatenlijst):\n"
                + "\n".join(f"– {x['naam']} te {x['woonplaats']}, omdat deze {x['reden']}" for x in uit))
    return {
        "csb_naam": c["naam"], "csb_adres": c["adres"], "csb_plaats": c["plaats"], "voorzitter": c["voorzitter"], "handtekening": handtekening.afbeelding(con, c["id"]),
        "orgaan_naam": o["naam"], "orgaan_voorzitter": o["voorzitter_aanhef"] or f"de voorzitter van {o['naam']}",
        "orgaan_adres": o["adres"],
        "verkiezing_naam": p["verkiezing_naam"], "verkiezingsdatum": documenten.lange_datum(p["verkiezingsdatum"]),
        "datum": documenten.lange_datum(b["datum"]), "uiterste_datum": documenten.lange_datum(b["uiterste_datum"]),
        "termijn_dagen": b["termijn_dagen"], "kenmerk": f"{'VOORBEELD-' if p['voorbeeld'] else ''}{p['verkiezing_id']}-B{b['id']:04d}",
        "kandidaat_naam": _naam(k), "kandidaat_woonplaats": k["woonplaats_kandidatenlijst"],
        "kandidaat_voorletters": k["voorletters"] or "", "kandidaat_achternaam": _achternaam(k),
        "csb_adres_regel": _op_een_regel(c["adres"]),
        "voormalig_lid": _naam(weg) if weg else STIPPEL,
        "lijst_nr": l["nr"], "lijst_naam": _lnaam(l, kk),
        "vertrokken_lijst_nr": vl["nr"], "vertrokken_lijst_naam": _lnaam(vl, kk),
        "lijstuitputting_zin": lu_zin, "artikel_opvolging": artikel,
        "reden_benoeming": reden, "aanleiding": aanleiding,
        "vervangen_naam": _naam(vervangen) if vervangen else "",
        "vervangen_woonplaats": vervangen["woonplaats_kandidatenlijst"] if vervangen else "",
        "tijdelijk_reden": t_reden, "tijdelijk_ingang": documenten.lange_datum(t["ingangsdatum"]) if t else "",
        "vervanging_einde": einde,
        "besluit_datum": documenten.lange_datum(b["datum"]),
        "tijdelijk_zin_mededeling": (f" ter tijdelijke vervanging van {_naam(vervangen)}, tot en met {laatste_dag}"
                                     if tijdelijk and vervangen and v else ""),
        "tijdelijk_tot_en_met": laatste_dag,
        # model W 1-3, tekstblok 5: alleen bij tijdelijk ontslag
        "benoeming_geldt_zin": f"De benoeming geldt tot en met {laatste_dag}." if laatste_dag else "",
        "tijdelijk_zin_besluit": (f"Het gaat om de tijdelijke vervanging van {_naam(vervangen)} te "
                                  f"{vervangen['woonplaats_kandidatenlijst']} (artikel X 12 van de Kieswet)."
                                  if tijdelijk and vervangen else ""),
        "tijdelijk_zin_orgaan": (f"Het gaat om een tijdelijke vervanging van {_naam(vervangen)}. Het lidmaatschap van de "
                                 f"benoemde eindigt van rechtswege met ingang van {einde} (artikel X 12, tweede lid, van de "
                                 "Kieswet).") if tijdelijk else "",
        "onverenigbare_functie": register.onverenigbaar(k, p["categorie"]),
        "onverenigbaar_zin": _onverenigbaar_zin(k, b, "benoemde", p["categorie"]).replace("{orgaan}", o["naam"]),
        "onverenigbaar_zin_orgaan": _onverenigbaar_zin(k, b, "orgaan", p["categorie"]),
        "vertrokken_naam": _naam(weg) if weg else "", "vertrokken_woonplaats": weg["woonplaats_kandidatenlijst"] if weg else "",
        "vacature_reden": (f"heeft tijdelijk ontslag genomen wegens {t_reden} (artikel X 10 van de Kieswet)" if tijdelijk and t and v["reden"] == "tijdelijk_ontslag"
                           else register.REDENEN_VACATURE[v["reden"]] if v else ""),
        "vacature_datum": documenten.lange_datum(v["datum"]) if v else "",
        "tekstblok_uitgesloten": blok,
        "inleiding_uitgesloten": INLEIDING_UITGESLOTEN if uit else "",
        "tabel_uitgesloten": tabel_uitgesloten(uit),
        "kop_uitgesloten": "Kandidaten die buiten beschouwing blijven" if blok else "",
        "bekendmaking": bekendmaking_zin(p["categorie"], o["naam"]),
        "onderwerp": (f"Benoeming tot lid van {o['naam']} ter tijdelijke vervanging" if tijdelijk
                      else f"Benoeming tot lid van {o['naam']}"),
        "_kandidaat": k, "_orgaan": o, "_csb": c, "_periode": p, "_benoeming": b, "_vacature": v,
    }


def adresblok_benoemde(con, k, op_datum: str) -> tuple[str, str, bool]:
    """(adresblok, gemachtigde_zin, is_gemachtigde). Fout als er geen adres is."""
    a = register.huidig_adres(con, k["id"], op_datum) or register.huidig_adres(con, k["id"])
    if a is None:
        raise GeenAdres(f"{_naam(k)} heeft geen correspondentieadres en geen gemachtigde. Vul eerst een adres in; "
                        "de woonplaats van de kandidatenlijst is geen postadres.")
    regels = register.adres_regels(a)
    if a["soort"] == "gemachtigde":
        blok = "\n".join([a["t_a_v"], *regels])
        zin = (f"U ontvangt deze brief als gemachtigde van {_naam(k)} (artikel V 1, tweede lid, van de Kieswet). "
               "Wilt u de brief en het antwoordformulier aan de benoemde doorgeven?")
        return blok, zin, True
    return "\n".join([_naam(k), *regels]), "", False


def _adressering(con, ctx, e, k, o, op_datum, sjabloon=""):
    """Adres en aanhef volgen uit de ontvanger van het sjabloon."""
    if e["ontvanger"] == "benoemde":
        blok, zin, gem = adresblok_benoemde(con, k, op_datum)
        ctx["adresblok"], ctx["gemachtigde_zin"] = blok, zin
        ctx["aanhef"] = "Geachte heer, mevrouw" if gem else aanhef(k)
    elif e["ontvanger"] == "orgaan":
        if not o["adres"]:
            raise GeenAdres("Het postadres van het orgaan (griffie) ontbreekt. Vul het in bij de instellingen van het orgaan.")
        ctx["adresblok"] = "\n".join([ctx["orgaan_voorzitter"][:1].upper() + ctx["orgaan_voorzitter"][1:], o["adres"]])
        if sjabloon == "kennisgeving_orgaan":
            ctx["onderwerp"] = f"Geloofsbrief {ctx['kandidaat_naam']}"
        ctx["gemachtigde_zin"], ctx["aanhef"] = "", "Geachte voorzitter"
    else:
        ctx["adresblok"] = ctx["gemachtigde_zin"] = ctx["aanhef"] = ""


# Documenten die bij een kandidaat horen en niet bij een benoeming.
KANDIDAAT_SJABLONEN = {"verklaring_w2": "Verklaring W 2 (niet in aanmerking willen komen)"}


def context_kandidaat(con, kandidaat_id: int, vacature_id: int | None = None) -> dict:
    """Velden voor een document over een kandidaat, los van een benoeming (bijv. de verklaring W 2)."""
    k = con.execute("SELECT * FROM kandidaat WHERE id=?", (kandidaat_id,)).fetchone()
    l = con.execute("SELECT * FROM lijst WHERE id=?", (k["lijst_id"],)).fetchone()
    p = con.execute("SELECT * FROM periode WHERE id=?", (k["periode_id"],)).fetchone()
    o = con.execute("SELECT * FROM orgaan WHERE id=?", (p["orgaan_id"],)).fetchone()
    c = con.execute("SELECT * FROM csb WHERE id=?", (o["csb_id"],)).fetchone()
    v = weg = None
    if vacature_id:
        v = con.execute("SELECT * FROM vacature WHERE id=? AND periode_id=?", (vacature_id, p["id"])).fetchone()
        if v is None:
            raise ValueError("Deze opengevallen plaats hoort niet bij deze zittingsperiode.")
        weg = con.execute("SELECT * FROM kandidaat WHERE id=?", (v["kandidaat_id"],)).fetchone()
    ctx = {x: "" for x in documenten.veldenlijst()}
    ctx.update({
        "csb_naam": c["naam"], "csb_adres": c["adres"], "csb_adres_regel": _op_een_regel(c["adres"]), "csb_plaats": c["plaats"],
        "voorzitter": c["voorzitter"], "handtekening": handtekening.afbeelding(con, c["id"]), "orgaan_naam": o["naam"],
        "orgaan_voorzitter": o["voorzitter_aanhef"] or f"de voorzitter van {o['naam']}", "orgaan_adres": o["adres"],
        "verkiezing_naam": p["verkiezing_naam"], "verkiezingsdatum": documenten.lange_datum(p["verkiezingsdatum"]),
        "datum": documenten.lange_datum(date.today().isoformat()),
        "kenmerk": f"{'VOORBEELD-' if p['voorbeeld'] else ''}{p['verkiezing_id']}-K{k['id']:04d}",
        "kandidaat_naam": _naam(k), "kandidaat_voorletters": k["voorletters"] or "", "kandidaat_achternaam": _achternaam(k),
        "kandidaat_woonplaats": k["woonplaats_kandidatenlijst"], "lijst_nr": l["nr"], "lijst_naam": l["naam"] or "blanco",
        "vertrokken_naam": _naam(weg) if weg else "", "voormalig_lid": _naam(weg) if weg else STIPPEL,
        "vertrokken_woonplaats": weg["woonplaats_kandidatenlijst"] if weg else "",
        "vacature_reden": register.REDENEN_VACATURE[v["reden"]] if v else "",
        "vacature_datum": documenten.lange_datum(v["datum"]) if v else "",
        "onderwerp": f"Verklaring niet in aanmerking willen komen voor benoeming als lid van {o['naam']}",
    })
    ctx.update({"_kandidaat": k, "_orgaan": o, "_csb": c, "_periode": p})
    return ctx


def maak_voor_kandidaat(con, kandidaat_id: int, sjabloon: str, gebruiker_id: int, vacature_id: int | None = None,
                        pdf: bool = True) -> int:
    if sjabloon not in KANDIDAAT_SJABLONEN:
        raise ValueError("Kies welk document u wilt maken.")
    ctx = context_kandidaat(con, kandidaat_id, vacature_id)
    k, o, c, p = ctx["_kandidaat"], ctx["_orgaan"], ctx["_csb"], ctx["_periode"]
    e = sjablonen.effectief(con, sjabloon, c["id"], o["id"])
    _adressering(con, ctx, e, k, o, date.today().isoformat(), sjabloon)
    velden = {x: y for x, y in ctx.items() if not x.startswith("_")}
    docx, _ = documenten.vul(e["docx"], velden)
    pdfdata = documenten.naar_pdf(docx) if pdf else None
    titel = f"Verklaring W 2 – {ctx['kandidaat_naam']}" + (f" (plaats van {ctx['vertrokken_naam']})" if vacature_id else "")
    with db.transactie(con):
        did = con.execute(
            "INSERT INTO document (periode_id, benoeming_id, kandidaat_id, sjabloon, titel, bestandsnaam, docx, pdf, ontvanger_adres,"
            " door, op) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (p["id"], None, k["id"], sjabloon, titel, f"{ctx['kenmerk']}_{sjabloon}", docx, pdfdata, ctx.get("adresblok", ""),
             gebruiker_id, db.nu())).lastrowid
        db.log(con, gebruiker_id, p["id"], "document gemaakt",
               {"titel": titel, "sjabloon": sjabloon, "bron": e["niveau"] + (f" v{e['versie']}" if e.get("versie") else "")})
    return did


VACATURE_SJABLONEN = {"besluit_w4": "Besluit geen opvolger (W 4)", "pv_loting_w5": "Proces-verbaal loting (W 5)"}


def context_vacature(con, vacature_id: int) -> dict:
    v = con.execute("SELECT * FROM vacature WHERE id=?", (vacature_id,)).fetchone()
    weg = con.execute("SELECT * FROM kandidaat WHERE id=?", (v["kandidaat_id"],)).fetchone()
    ctx = context_kandidaat(con, weg["id"], vacature_id)
    vl = con.execute("SELECT * FROM lijst WHERE id=?", (v["lijst_id"],)).fetchone()
    p = ctx["_periode"]
    ov = con.execute("SELECT * FROM zetel_overgang WHERE vacature_id=?", (vacature_id,)).fetchone()
    naar = con.execute("SELECT * FROM lijst WHERE id=?", (ov["naar_lijst_id"],)).fetchone() if ov and ov["naar_lijst_id"] else None
    ld = documenten.lange_datum
    gelijk = []
    if ov and ov["loting"]:
        for lid in json.loads(ov["loting_lijsten"] or "[]"):
            x = con.execute("SELECT * FROM lijst WHERE id=?", (lid,)).fetchone()
            if x:
                gelijk.append(register.lijst_label(x, register.kieskring_namen(p)))
    if p["zetels"] >= register.W4_GRENS:
        w4 = (f"{ctx['orgaan_naam'][:1].upper() + ctx['orgaan_naam'][1:]} telt {p['zetels']} leden. Artikel W 4, eerste lid, van de "
              "Kieswet geldt alleen voor een orgaan met minder dan negentien leden; de plaats gaat daarom niet over op een "
              "andere lijst.")
    else:
        w4 = "Ook op de andere lijsten komt geen kandidaat meer voor benoeming in aanmerking (artikel W 4, eerste lid)."
    if vl["groep"]:
        w4 = ("De lijst maakt deel uit van een lijstengroep; ook op de andere lijsten van de groep komt geen kandidaat meer "
              "voor benoeming in aanmerking (artikel W 3). " + w4)
    kk = register.kieskring_namen(p)
    ctx.update({
        "datum": ld(ov["besluit_datum"]) if ov and ov["besluit_datum"] else ctx["datum"],
        "kenmerk": f"{'VOORBEELD-' if p['voorbeeld'] else ''}{p['verkiezing_id']}-V{vacature_id:04d}",
        "vertrokken_lijst_nr": vl["nr"], "vertrokken_lijst_naam": _lnaam(vl, kk),
        "naar_lijst_nr": naar["nr"] if naar else "", "naar_lijst_naam": _lnaam(naar, kk) if naar else "",
        "w4_overweging": w4,
        "loting_datum": ld(ov["loting_datum"]) if ov and ov["loting_datum"] else "",
        "loting_tijd": f" om {ov['loting_tijd'].replace(':', '.')} uur" if ov and ov["loting_tijd"] else "",
        "loting_lijsten": " en ".join([", ".join(gelijk[:-1]), gelijk[-1]] if len(gelijk) > 1 else gelijk),
        "loting_maatstaf": ("gelijk overschot" if ov and ov["stap"] == "overschot" else "gelijk gemiddelde aantal stemmen per zetel"),
        "loting_toelichting": ov["toelichting"] if ov and ov["loting"] else "",
        "loting_aanwezig": ov["loting_aanwezig"] if ov else "",
        "onderwerp": f"Opengevallen plaats van {ctx['vertrokken_naam']}",
    })
    return ctx


def maak_voor_vacature(con, vacature_id: int, sjabloon: str, gebruiker_id: int, pdf: bool = True) -> int:
    if sjabloon not in VACATURE_SJABLONEN:
        raise ValueError("Kies welk document u wilt maken.")
    ov = con.execute("SELECT * FROM zetel_overgang WHERE vacature_id=?", (vacature_id,)).fetchone()
    if sjabloon == "besluit_w4" and (ov is None or ov["naar_lijst_id"]):
        raise register.RegisterFout("Leg eerst het besluit vast dat geen opvolger kan worden benoemd.")
    if sjabloon == "pv_loting_w5" and (ov is None or not ov["loting"]):
        raise register.RegisterFout("Voor deze plaats is geen loting vastgelegd.")
    ctx = context_vacature(con, vacature_id)
    o, c, p = ctx["_orgaan"], ctx["_csb"], ctx["_periode"]
    e = sjablonen.effectief(con, sjabloon, c["id"], o["id"])
    ctx["adresblok"] = ctx["gemachtigde_zin"] = ctx["aanhef"] = ""
    velden = {x: y for x, y in ctx.items() if not x.startswith("_")}
    docx, _ = documenten.vul(e["docx"], velden)
    pdfdata = documenten.naar_pdf(docx) if pdf else None
    titel = f"{VACATURE_SJABLONEN[sjabloon]} – plaats van {ctx['vertrokken_naam']}"
    with db.transactie(con):
        did = con.execute(
            "INSERT INTO document (periode_id, benoeming_id, vacature_id, sjabloon, titel, bestandsnaam, docx, pdf, ontvanger_adres,"
            " door, op) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (p["id"], None, vacature_id, sjabloon, titel, f"{ctx['kenmerk']}_{sjabloon}", docx, pdfdata, "", gebruiker_id,
             db.nu())).lastrowid
        db.log(con, gebruiker_id, p["id"], "document gemaakt", {"titel": titel, "sjabloon": sjabloon})
    return did


KORTE_TITELS = {"kennisgeving_benoemde": "Kennisgeving benoeming", "kennisgeving_orgaan": "Geloofsbrief",
                "einde_vervanging": "Einde vervanging"}


def maak(con, benoeming_id: int, sjabloon: str, gebruiker_id: int, pdf: bool = True) -> int:
    ctx = context(con, benoeming_id)
    k, o, c, b = ctx["_kandidaat"], ctx["_orgaan"], ctx["_csb"], ctx["_benoeming"]
    e = sjablonen.effectief(con, sjabloon, c["id"], o["id"])
    # controles per standaardsjabloon
    if sjabloon == "einde_vervanging" and not ctx["vervanging_einde"]:
        raise ValueError("Deze brief hoort bij een benoeming als tijdelijk vervanger.")
    if sjabloon.startswith("besluit_") and b["soort"] != "vacature":
        raise ValueError("Een benoemingsbesluit hoort bij een benoeming in een opengevallen plaats.")
    if sjabloon == "einde_vervanging":
        ctx["onderwerp"] = "Einde tijdelijke vervanging"
        ctx["datum"] = documenten.lange_datum(date.today().isoformat())
        ctx["benoeming_datum"] = documenten.lange_datum(b["datum"])
    if sjabloon.startswith("eigen_"):
        ctx["onderwerp"] = e["titel"]
    _adressering(con, ctx, e, k, o, b["datum"], sjabloon)
    ctx.setdefault("benoeming_datum", documenten.lange_datum(b["datum"]))
    titel = f"{KORTE_TITELS.get(sjabloon, e['titel'].split(' (')[0])} – {ctx['kandidaat_naam']}"
    velden = {x: y for x, y in ctx.items() if not x.startswith("_")}
    docx, onbekend = documenten.vul(e["docx"], velden)
    pdfdata = documenten.naar_pdf(docx) if pdf else None
    naam = f"{ctx['kenmerk']}_{sjabloon}"
    with db.transactie(con):
        did = con.execute(
            "INSERT INTO document (periode_id, benoeming_id, sjabloon, titel, bestandsnaam, docx, pdf, ontvanger_adres, door, op)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (b["periode_id"], benoeming_id, sjabloon, titel, naam, docx, pdfdata, ctx.get("adresblok", ""), gebruiker_id,
             db.nu())).lastrowid
        db.log(con, gebruiker_id, b["periode_id"], "document gemaakt",
               {"titel": titel, "sjabloon": sjabloon, "bron": f"{e['niveau']} {e['bron']} v{e['versie'] or '-'}",
                "onbekende_velden": onbekend})
    return did


def besluitsjabloon(con, benoeming_id: int) -> str | None:
    b = con.execute("SELECT * FROM benoeming WHERE id=?", (benoeming_id,)).fetchone()
    if b["soort"] != "vacature":
        return None
    v = con.execute("SELECT reden, soort FROM vacature WHERE id=?", (b["vacature_id"],)).fetchone()
    # ook bij tijdelijk ontslag model W 1-3 (met "De benoeming geldt tot en met ...")
    return {"niet_aangenomen": "besluit_w1-1", "geacht_niet_aangenomen": "besluit_w1-1",
            "niet_toegelaten": "besluit_w1-2"}.get(v["reden"], "besluit_w1-3")


BULK_SJABLONEN = {
    "kennisgeving_benoemde": "Kennisgeving aan de benoemde",
    "kennisgeving_orgaan": "Geloofsbrief aan het orgaan",
    "besluit": "Benoemingsbesluit (W 1-1, W 1-2 of W 1-3, per benoeming)",
    "einde_vervanging": "Brief einde tijdelijke vervanging",
}


TUSSENTIJDS = ("besluit", "kennisgeving_benoemde", "kennisgeving_orgaan")


def maak_tussentijds(con, benoeming_id: int, gebruiker_id: int):
    """De brieven bij een benoeming in een opengevallen plaats: het besluit (W 1-1, W 1-2 of W 1-3), de kennisgeving
    aan de benoemde en de geloofsbrief aan het orgaan. Wat al bestaat, wordt niet opnieuw gemaakt.
    Geeft (document-ids, [reden waarom overgeslagen], [titels die al bestonden])."""
    gemaakt, overgeslagen, al = [], [], []
    for keuze in TUSSENTIJDS:
        sj = besluitsjabloon(con, benoeming_id) if keuze == "besluit" else keuze
        if sj is None:
            continue
        r = con.execute("SELECT titel FROM document WHERE benoeming_id=? AND sjabloon=? ORDER BY id DESC LIMIT 1",
                        (benoeming_id, sj)).fetchone()
        if r:
            al.append(r["titel"])
            continue
        g_, o_ = maak_bulk(con, [benoeming_id], keuze, gebruiker_id)
        gemaakt += g_
        overgeslagen += o_
    return gemaakt, overgeslagen, al


def maak_bulk(con, benoeming_ids: list[int], keuze: str, gebruiker_id: int, pdf: bool = True):
    """Maakt voor elke benoeming het gekozen document. Geeft (document-ids, [reden waarom overgeslagen])."""
    if keuze not in BULK_SJABLONEN and not keuze.startswith("eigen_"):
        raise ValueError("Kies welk document u wilt maken.")
    gemaakt, overgeslagen = [], []
    for bid in benoeming_ids:
        b = con.execute("SELECT b.*, k.voorletters, k.tussenvoegsel, k.achternaam FROM benoeming b "
                        "JOIN kandidaat k ON k.id=b.kandidaat_id WHERE b.id=?", (bid,)).fetchone()
        sj = keuze
        if keuze == "besluit":
            sj = besluitsjabloon(con, bid)
            if sj is None:
                overgeslagen.append(f"{_naam(b)}: bij een benoeming na de uitslag hoort geen benoemingsbesluit")
                continue
        try:
            gemaakt.append(maak(con, bid, sj, gebruiker_id, pdf=False))
        except GeenAdres as e:
            overgeslagen.append(str(e))  # de melding noemt de naam al
        except ValueError as e:
            overgeslagen.append(f"{_naam(b)}: {e}")
    if pdf and gemaakt:
        rijen = con.execute(f"SELECT id, docx FROM document WHERE id IN ({','.join('?' * len(gemaakt))})", gemaakt).fetchall()
        pdfs = documenten.naar_pdf_veel([r["docx"] for r in rijen])
        with db.transactie(con):
            for r, data in zip(rijen, pdfs):
                if data:
                    con.execute("UPDATE document SET pdf=? WHERE id=?", (data, r["id"]))
    return gemaakt, overgeslagen
