"""Doorloop de app via HTTP, zoals een gebruiker. Start eerst de app:

    BENOEMINGEN_DATA=/tmp/bdata uvicorn app.main:app --port 8765
    BENOEMINGEN_DATA=/tmp/bdata python3 tests/e2e.py http://127.0.0.1:8765
"""
import http.cookiejar
import os
import re
import sys
import urllib.parse
import urllib.request
import uuid

from PIL import Image, ImageDraw
import html as html_mod
import io

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765").rstrip("/")
PFX = urllib.parse.urlparse(BASE).path  # bijv. /benoemingen als de app in een submap draait
TD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "testdata")


class Browser:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = ""
        self.url = ""

    def _lees(self, r):
        body = r.read()
        self.url = r.geturl()
        if r.headers.get_content_type() == "text/html":
            t = body.decode()
            self.ruw = t
            if PFX:  # links in de pagina beginnen met de submap; voor de controles hieronder halen we die weg
                t = t.replace(f'="{PFX}/', '="/')
            m = re.search(r'name="csrf" value="([^"]+)"', t)
            if m:
                self.csrf = m.group(1)
            return t
        return body

    def get(self, pad):
        return self._lees(self.op.open(BASE + pad))

    def post(self, pad, velden: dict):
        data = urllib.parse.urlencode({"csrf": self.csrf, **velden}, doseq=True).encode()
        return self._lees(self.op.open(urllib.request.Request(BASE + pad, data=data)))

    def upload(self, pad, velden: dict, bestanden: list, veldnaam="bestanden"):
        grens = uuid.uuid4().hex
        delen = []
        for k, v in {"csrf": self.csrf, **velden}.items():
            delen.append(f'--{grens}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        for naam, data in bestanden:
            delen.append(f'--{grens}\r\nContent-Disposition: form-data; name="{veldnaam}"; filename="{naam}"\r\n'
                         f'Content-Type: text/xml\r\n\r\n'.encode() + data + b"\r\n")
        body = b"".join(delen) + f"--{grens}--\r\n".encode()
        req = urllib.request.Request(BASE + pad, data=body, headers={"Content-Type": f"multipart/form-data; boundary={grens}"})
        return self._lees(self.op.open(req))


def melding(html):
    m = re.search(r'<div class="melding (\w+)" role="status">(.*?)</div>', html, re.S)
    return (m.group(1), re.sub(r"\s+", " ", m.group(2)).strip()) if m else None


def check(cond, tekst):
    print(("OK   " if cond else "FOUT ") + tekst)
    if not cond:
        sys.exit(1)


def naar_benoemde(br, h):
    """Na benoemen staat u op de vacaturepagina bij de brieven; ga naar de pagina van de benoemde."""
    check('id="brieven"' in h and "Brieven maken" in h, "na benoemen: stap Brieven op de vacaturepagina")
    return br.get("/kandidaat/" + re.search(r'Benoemd: <a href="/kandidaat/(\d+)"', h).group(1))


b = Browser()
b.get("/installeren")
h = b.post("/installeren", {"gebruikersnaam": "beheer", "naam": "Appbeheerder", "wachtwoord": "kort", "wachtwoord2": "kort"})
check("minstens 12" in h, "te kort wachtwoord geweigerd")
h = b.post("/installeren", {"gebruikersnaam": "beheer", "naam": "Appbeheerder", "wachtwoord": "geheim-wachtwoord-1", "wachtwoord2": "geheim-wachtwoord-1"})
check("/beheer" in b.url, "applicatiebeheerder aangemaakt")
if PFX:
    check(f'href="{PFX}/static/style.css' in b.ruw and f'action="{PFX}/uitloggen"' in b.ruw and b.url.startswith(BASE + "/"),
          f"links en doorverwijzingen gebruiken de submap {PFX}")

# drie CSB's: gemeente Juinen (GR), provincie bij dezelfde gemeente (PS), Kiesraad
for kn, nm in [("CSB Juinen", "Centraal stembureau voor de verkiezing van de gemeenteraad van Juinen"),
               ("CSB Provincie", "Centraal stembureau voor de verkiezing van Provinciale Staten"),
               ("Kiesraad", "De Kiesraad als centraal stembureau")]:
    b.post("/beheer", {"actie": "csb", "naam": nm, "korte_naam": kn, "voorzitter": "J. Voorzitter", "adres": "Postbus 1\n9100 AA Juinen", "plaats": "Juinen"})
b.post("/beheer", {"actie": "orgaan", "csb_id": "1", "naam": "de gemeenteraad van Juinen", "soort": "GR", "domein_id": "0124",
                   "voorzitter_aanhef": "de voorzitter van de gemeenteraad van Juinen", "adres": "Griffie\nPostbus 2\n9100 AB Juinen"})
b.post("/beheer", {"actie": "orgaan", "csb_id": "2", "naam": "Provinciale Staten van Fictiefland", "soort": "PS"})
for nm, s in [("de Tweede Kamer der Staten-Generaal", "TK"), ("de Eerste Kamer der Staten-Generaal", "EK"), ("het Europees Parlement", "EP")]:
    b.post("/beheer", {"actie": "orgaan", "csb_id": "3", "naam": nm, "soort": s})
b.post("/beheer", {"actie": "gebruiker", "gebruikersnaam": "griffie", "naam": "Medewerker griffie", "wachtwoord": "griffie-wachtwoord"})
h = b.post("/beheer", {"actie": "recht", "gebruiker_id": "2", "doel": "orgaan:1", "rol": "medewerker"})
check("Medewerker" in h or "griffie" in h, "gebruiker en recht aangemaakt")
h = b.get("/")
check(h.count('class="paneel"') >= 5 and "Tweede Kamer" in h and "Provinciale Staten" in h, "appbeheerder ziet alle 5 organen")

# medewerker ziet alleen de GR
m = Browser()
m.get("/inloggen")
h = m.post("/inloggen", {"gebruikersnaam": "griffie", "wachtwoord": "fout-wachtwoord"})
check("klopt niet" in h, "fout wachtwoord geweigerd")
h = m.post("/inloggen", {"gebruikersnaam": "griffie", "wachtwoord": "griffie-wachtwoord"})
check("gemeenteraad van Juinen" in h and "Tweede Kamer" not in h and "Provinciale" not in h, "medewerker ziet alleen de gemeenteraad")
try:
    m.get("/orgaan/2")
    check(False, "medewerker geweigerd bij PS")
except urllib.error.HTTPError as e:
    check(e.code == 403, "medewerker geweigerd bij PS (403)")
try:
    m.get("/beheer")
    check(False, "medewerker geweigerd bij beheer")
except urllib.error.HTTPError as e:
    check(e.code == 403, "medewerker geweigerd bij beheer (403)")

# uitslag inlezen
m.get("/orgaan/1/inlezen")
namen = ["Verkiezingsdefinitie_GR2026_Juinen.eml.xml", "Totaallijsten_GR2026_Juinen.eml.xml", "Kandidatenlijsten_GR2026_Juinen.eml.xml",
         "Totaaltelling_GR2026_Juinen.eml.xml", "Uitslag_GR2026_Juinen.eml.xml"]
lees = lambda n: open(os.path.join(TD, n), "rb").read()  # noqa: E731
# één voor één: eerst alleen de 110a
h = m.upload("/orgaan/1/inlezen", {}, [(namen[0], lees(namen[0]))])
token = re.search(r'name="token" value="([^"]+)"', h).group(1)
check("nog nodig" in h and "Inlezen en zittingsperiode maken" not in h, "alleen 110a: app meldt wat nog nodig is")
# daarna 230c en 230b, en een verkeerd bestand (110a opnieuw, vervangt de eerste)
h = m.upload("/orgaan/1/inlezen", {"token": token}, [(namen[1], lees(namen[1])), (namen[2], lees(namen[2]))])
check(h.count("<b>nog nodig</b>") == 1, "na 230c en 230b: alleen de 510d nog nodig")
# een losse tekst wordt niet toegevoegd
h = m.upload("/orgaan/1/inlezen", {"token": token}, [("notitie.xml", b"<geen-eml/>")])
check("notitie.xml" in h and h.count('value="Weghalen"') == 0 and h.count(">Weghalen<") == 3, "geen EML: niet toegevoegd")
# 510d en 520 samen in een zip
import io as _io, zipfile as _zf  # noqa: E401
buf = _io.BytesIO()
with _zf.ZipFile(buf, "w") as z:
    z.writestr("uitslag/" + namen[3], lees(namen[3]))
    z.writestr("uitslag/" + namen[4], lees(namen[4]))
    z.writestr("uitslag/leesmij.txt", "x")
h = m.upload("/orgaan/1/inlezen", {"token": token}, [("uitslag.zip", buf.getvalue())])
check("<b>nog nodig</b>" not in h and h.count(">Weghalen<") == 5, "zip met 510d en 520 toegevoegd")
buf = _io.BytesIO()
with _zf.ZipFile(buf, "w") as z:
    for _i in range(501):
        z.writestr(f"x{_i}.txt", "")
_h = m.upload("/orgaan/1/inlezen", {"token": token}, [("veel.zip", buf.getvalue())])
check(melding(_h) and "meer dan 500 bestanden" in melding(_h)[1], "zip met te veel bestanden geweigerd")
# 520 weghalen en weer toevoegen
best520 = re.search(r'name="bestand" value="(520__[^"]+)"', h).group(1)
h = m.post("/orgaan/1/inlezen", {"stap": "verwijder", "token": token, "bestand": best520})
check(h.count(">Weghalen<") == 4 and "Er is geen 520" in h, "520 weggehaald: zetels met de hand")
h = m.upload("/orgaan/1/inlezen", {"token": token}, [(namen[4], lees(namen[4]))])
check("230c" in h and "Inlezen en zittingsperiode maken" in h, "bestanden herkend, klaar om in te lezen")
check("zonder correspondentieadres" in h, "melding: kandidaat zonder correspondentieadres")
token = re.search(r'name="token" value="([^"]+)"', h).group(1)
h = m.post("/orgaan/1/inlezen", {"stap": "bevestig", "token": token})
check("/periode/1" in m.url and "ingelezen" in (melding(h) or ("", ""))[1], "zittingsperiode gemaakt")
check(h.count('label gekozen') == 23, "23 gekozen kandidaten")

# provinciale staten met twee kieskringen (stellen gelijkluidende lijsten)
_ps = os.path.join(TD, "ps")
buf = _io.BytesIO()
with _zf.ZipFile(buf, "w") as z:
    for _n in sorted(os.listdir(_ps)):
        z.writestr(_n, open(os.path.join(_ps, _n), "rb").read())
h = b.upload("/orgaan/2/inlezen", {}, [("ps.zip", buf.getvalue())])
check("Inlezen en zittingsperiode maken" in h, "PS: bestanden herkend")
_tok = re.search(r'name="token" value="([^"]+)"', h).group(1)
h = b.post("/orgaan/2/inlezen", {"stap": "bevestig", "token": _tok})
check("ingelezen" in (melding(h) or ("", ""))[1] and h.count('label gekozen') == 39, "PS: 39 gekozen kandidaten")
check("stel gelijkluidende lijsten" in h or "kieskring" in h.lower(), "PS: kieskringen zichtbaar")

# provinciale staten met lijstengroepen (drie kieskringen)
b.post("/beheer", {"actie": "orgaan", "csb_id": "2", "naam": "Provinciale Staten van Oostmark", "soort": "PS"})
_og = re.search(r'/orgaan/(\d+)">Provinciale Staten van Oostmark', b.get("/"))
_psg = os.path.join(TD, "ps-groep")
buf = _io.BytesIO()
with _zf.ZipFile(buf, "w") as z:
    for _n in sorted(os.listdir(_psg)):
        z.writestr(_n, open(os.path.join(_psg, _n), "rb").read())
h = b.upload(f"/orgaan/{_og.group(1)}/inlezen", {}, [("ps-groep.zip", buf.getvalue())])
check("Inlezen en zittingsperiode maken" in h and "lijstengroep" in h, "PS-groep: lijstengroepen herkend")
_tok = re.search(r'name="token" value="([^"]+)"', h).group(1)
h = b.post(f"/orgaan/{_og.group(1)}/inlezen", {"stap": "bevestig", "token": _tok})
check("ingelezen" in (melding(h) or ("", ""))[1] and h.count('label gekozen') == 39, "PS-groep: 39 gekozen kandidaten")
check("lijstengroep: kieskring 3 Veldhuizen" in h, "PS-groep: kieskring per lijst van de groep zichtbaar")
check("getoetst aan het proces-verbaal P 22" in h and "experimenteel" not in h, "PS-groep: verdeling getoetst, geen melding experimenteel")
_pg = re.search(r'/periode/(\d+)', b.url).group(1)

# Algemeen bestuur waterschap (fictieve zip)
b.post("/beheer", {"actie": "orgaan", "csb_id": "2", "naam": "Algemeen bestuur waterschap Lage Venen", "soort": "AB"})
_oab = re.search(r'/orgaan/(\d+)">Algemeen bestuur waterschap Lage Venen', b.get("/")).group(1)
h = b.upload(f"/orgaan/{_oab}/inlezen", {}, [("ab2027.zip", open(os.path.join(TD, "ab2027.zip"), "rb").read())])
check("Inlezen en zittingsperiode maken" in h and "ondersteunt" not in h, "AB: zip ingelezen")
_tok = re.search(r'name="token" value="([^"]+)"', h).group(1)
h = b.post(f"/orgaan/{_oab}/inlezen", {"stap": "bevestig", "token": _tok})
check(h.count('label gekozen') == 22, "AB: 22 gekozen kandidaten")
_kab = re.search(r'href="/kandidaat/(\d+)"', h).group(1)
_h = b.get(f"/kandidaat/{_kab}")
check("Waterschapswet" in _h and "Benoemd tot wethouder" not in _h, "AB: kandidaatpagina noemt de Waterschapswet, geen wethouder")

# 110a noemt meer zetels dan de 520 verdeelt: melding en handmatig aanpassen (de EML's zelf blijven zoals ze zijn)
import zipfile as _zf
_bron = _zf.ZipFile(os.path.join(TD, "ab2027.zip"))
_buf = io.BytesIO()
with _zf.ZipFile(_buf, "w") as _z:
    for _n in _bron.namelist():
        _z.writestr(_n, _bron.read(_n).replace(b"<kr:NumberOfSeats>22<", b"<kr:NumberOfSeats>25<"))
b.post("/beheer", {"actie": "orgaan", "csb_id": "2", "naam": "Waterschap met geborgde zetels", "soort": "AB"})
_ogz = re.search(r'/orgaan/(\d+)">Waterschap met geborgde zetels', b.get("/")).group(1)
h = b.upload(f"/orgaan/{_ogz}/inlezen", {}, [("ab25.zip", _buf.getvalue())])
h = b.post(f"/orgaan/{_ogz}/inlezen", {"stap": "bevestig", "token": re.search(r'name="token" value="([^"]+)"', h).group(1)})
check('name="actie" value="zetels"' in h and "de periode rekent met <b>25</b>" in h, "afwijkend aantal zetels: melding en formulier")
_pgz = re.search(r'/periode/(\d+)', b.url).group(1)
h = b.post(f"/periode/{_pgz}", {"actie": "zetels", "zetels": "22", "toelichting": "110a telt geborgde zetels mee"})
check("Het aantal te verdelen zetels is 22" in (melding(h) or ("", ""))[1] and 'value="zetels"' not in h, "aantal te verdelen zetels aangepast")

# naam corrigeren (bijv. voorletters volgens de BRP)
_h = b.post(f"/kandidaat/{_kab}", {"actie": "naam", "voorletters": "F.d.C.", "voornaam": "Fleur", "tussenvoegsel": "",
                                   "achternaam": "Testnaam", "bron": "uittreksel BRP"})
check("De naam is gecorrigeerd" in (melding(_h) or ("", ""))[1] and "In de kandidatenlijst:" in _h and "F.d.C. Testnaam" in _h,
      "naam gecorrigeerd, oude naam blijft zichtbaar")

# Tweede Kamer: 150 zetels, 20 kieskringen (fictieve zip)
b.post("/beheer", {"actie": "orgaan", "csb_id": "2", "naam": "Tweede Kamer der Staten-Generaal", "soort": "TK"})
_otk = re.search(r'/orgaan/(\d+)">Tweede Kamer der Staten-Generaal', b.get("/")).group(1)
h = b.upload(f"/orgaan/{_otk}/inlezen", {}, [("tk2027.zip", open(os.path.join(TD, "tk2027.zip"), "rb").read())])
check("Inlezen en zittingsperiode maken" in h and "lijstengroep" in h, "TK: zip ingelezen, lijstengroepen herkend")
_tok = re.search(r'name="token" value="([^"]+)"', h).group(1)
import time as _t
_t0 = _t.time()
h = b.post(f"/orgaan/{_otk}/inlezen", {"stap": "bevestig", "token": _tok})
check("ingelezen" in (melding(h) or ("", ""))[1] and h.count('label gekozen') == 150, "TK: 150 gekozen kandidaten")
check(_t.time() - _t0 < 10, f"TK: inlezen en periodepagina binnen 10 s ({_t.time() - _t0:.1f} s)")
_ktk = re.search(r'href="/kandidaat/(\d+)"', h).group(1)
_h = b.get(f"/kandidaat/{_ktk}")
check("Bijvoorbeeld een minister of staatssecretaris" in _h, "TK: kandidaatpagina noemt minister of staatssecretaris")
# Europees Parlement, Eerste Kamer en kiescollege (fictieve zips)
for _soort, _naam, _zipnaam, _aantal, _woord in (
        ("EP", "Europees Parlement", "ep2029.zip", 31, "Bijvoorbeeld een minister of staatssecretaris"),
        ("EK", "Eerste Kamer der Staten-Generaal", "ek2027.zip", 75, "Bijvoorbeeld een minister of staatssecretaris"),
        ("KC", "Kiescollege niet-ingezetenen", "kc2027.zip", 25, "Wet kiescollege niet-ingezetenen"),
        ("ER", "Eilandsraad Bonaire", "er2027.zip", 9, "eilandgedeputeerde")):
    b.post("/beheer", {"actie": "orgaan", "csb_id": "2", "naam": _naam, "soort": _soort})
    _o = re.search(rf'/orgaan/(\d+)">{_naam}<', b.get("/")).group(1)
    h = b.upload(f"/orgaan/{_o}/inlezen", {}, [(_zipnaam, open(os.path.join(TD, _zipnaam), "rb").read())])
    check("Inlezen en zittingsperiode maken" in h and "ondersteunt" not in h, f"{_soort}: zip ingelezen")
    _sw = {}
    if _soort == "EK":
        check(h.count('name="stemwaarde') == 16 and "Stemwaarden (artikel U 2)" in h, "EK: 16 velden voor de stemwaarden")
        _sw = {f"stemwaarde{i}": w for i, w in enumerate([139, 153, 117, 252, 109, 388, 283, 537, 692, 100, 478, 240, 27, 7, 4, 20], 1)}
    h = b.post(f"/orgaan/{_o}/inlezen", {"stap": "bevestig", "token": re.search(r'name="token" value="([^"]+)"', h).group(1), **_sw})
    if _soort == "EK":
        check("Stemwaarden (artikel U 2): Groningen 139" in h, "EK: stemwaarden op de periodepagina")
    check(h.count('label gekozen') == _aantal and "melding fout" not in h, f"{_soort}: {_aantal} gekozen kandidaten, geen fout")
    _h = b.get("/kandidaat/" + re.search(r'href="/kandidaat/(\d+)"', h).group(1))
    check(_woord in _h and "raadslid" not in _h, f"{_soort}: kandidaatpagina met de juiste voorbeelden")

# naam en favicon
import urllib.request as _ur
with _ur.urlopen(BASE + "/favicon.ico") as _r:
    check(_r.status == 200 and _r.headers.get("Content-Type") == "image/x-icon", "favicon.ico bereikbaar")
check("Zetel<span>wacht</span>" in b.get("/") and "favicon.svg" in b.get("/"), "naam Zetelwacht en favicon in de kop")
_h = b.get("/")
check(re.search(r'style\.css\?v=[0-9a-f]{10}"', _h) is not None, "stylesheet met versie in de link (geen oude cache)")
check('fill="#c4122f"' in _h, "rode zetel ook zonder stylesheet")
check("<script" not in re.search(r"<title>(.*?)</title>", b.get("/periode/1"), re.S).group(1), "geen script in de paginatitel")

# eerste vergadering en benoemingen na de uitslag
m.post("/periode/1", {"actie": "data", "eerste_vergadering": "2026-03-26"})
h = m.post("/periode/1", {"actie": "benoem_uitslag", "datum": "2026-03-23"})
check("23 benoemingen" in melding(h)[1], "23 benoemingen vastgelegd")
h = m.post("/periode/1/kennisgevingen", {})
mm = melding(h)
check(mm[0] == "let_op" and "geen correspondentieadres" in mm[1] and "45 documenten" in mm[1],
      "45 documenten gemaakt (23 geloofsbrieven, 22 kennisgevingen), 1 benoemde zonder adres overgeslagen: " + mm[1][:80])

# kandidaat zonder adres krijgt handmatig adres
h = m.get("/periode/1")
kid = re.search(r'href="/kandidaat/(\d+)">T\. Haverman', h).group(1)
h = m.post(f"/kandidaat/{kid}", {"actie": "adres", "soort": "correspondentie", "regels": "Postbus 77", "postcode": "9199zz",
                                 "plaats": "Juinen", "land": "", "ingangsdatum": "2026-03-23", "bron": "telefoon kandidaat 23-3"})
check("9199 ZZ Juinen" in h and "Geen correspondentieadres" not in h, "adres met de hand vastgelegd, postcode genormaliseerd")
bid = re.search(r'action="/benoeming/(\d+)"', h).group(1)
h = m.post(f"/benoeming/{bid}", {"actie": "document", "sjabloon": "kennisgeving_benoemde"})
check("document is gemaakt" in melding(h)[1], "kennisgeving voor deze kandidaat nu wel gemaakt")
did = re.search(r'href="/document/(\d+)\.docx"', h).group(1)
data = m.get(f"/document/{did}.docx")
check(data[:2] == b"PK", "Word-document te downloaden")
try:
    pdf = m.get(f"/document/{did}.pdf")
    check(pdf[:4] == b"%PDF", "PDF te downloaden")
except urllib.error.HTTPError:
    print("LET OP geen PDF (LibreOffice ontbreekt?)")

# lijst 1 nr 3 neemt niet aan -> vacature -> opvolger
h = m.get("/periode/1")
kid3 = re.search(r'href="/kandidaat/(\d+)">S\. Teeuwsen', h).group(1)
h = m.get(f"/kandidaat/{kid3}")
bid3 = re.search(r'action="/benoeming/(\d+)"', h).group(1)
h = m.post(f"/benoeming/{bid3}", {"actie": "niet_aangenomen", "datum": "2026-03-25"})
check("/vacature/" in m.url and "Komt in aanmerking" in h and "rang 10" in h, "vacature: opvolger met rang 10 voorgesteld")
check("binnen 14 dagen" in h and "<b>10 dagen</b>" in h, "termijnen 14 (CSB) en 10 dagen (vóór eerste vergadering)")
h = m.post(m.url.replace(BASE, ""), {"datum": "2026-03-25"})
_mm = melding(h)
h = naar_benoemde(m, h)
check("opvolger is benoemd" in _mm[1] and "besluit_w1-1" in h, "opvolger benoemd; besluit W 1-1 voorgesteld")
bid_o = re.search(r'action="/benoeming/(\d+)"', h).group(1)
h = m.post(f"/benoeming/{bid_o}", {"actie": "document", "sjabloon": "besluit_w1-1"})
check("document is gemaakt" in melding(h)[1], "besluit W 1-1 gemaakt")

# iedereen in één keer aannemen en toelaten (bulk)
import sqlite3  # noqa: E402
con = sqlite3.connect(os.path.join(os.environ.get("BENOEMINGEN_DATA", "/tmp/bdata"), "benoemingen.sqlite"))
_lidg = con.execute("SELECT k.id FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.periode_id=? AND l.groep=1 "
                    "AND k.gekozen=1 ORDER BY k.id LIMIT 1", (_pg,)).fetchone()[0]
con.execute("UPDATE kandidaat SET status='lid' WHERE id=?", (_lidg,))  # snelkoppeling: benoemd en toegelaten
con.commit()
h = b.post(f"/kandidaat/{_lidg}", {"actie": "vertrek", "reden": "ontslag", "datum": "2026-06-01", "toelichting": "test"})
check("Opengevallen plaats" in h and "nog experimenteel" in h, "PS-groep: vacature in een lijstengroep met melding experimenteel")
h = m.get("/periode/1")
open_ids = re.findall(r'name="benoeming" value="(\d+)" data-status="open"', h)
check(len(open_ids) == 23, "23 open benoemingen met een vinkje")
h = m.post("/periode/1/bulk", {"bulk": "status", "uitkomst": "toegelaten", "datum": "2026-03-26", "benoeming": open_ids})
check(melding(h)[0] == "let_op" and "0 van 23" in melding(h)[1], "toelaten vóór aannemen: overgeslagen met reden")
h = m.post("/periode/1/bulk", {"bulk": "status", "uitkomst": "aangenomen", "datum": "2026-03-26", "benoeming": open_ids})
check("23 van 23 benoemingen bijgewerkt" in melding(h)[1], "23 benoemingen in één keer aangenomen")
h = m.post("/periode/1/bulk", {"bulk": "status", "uitkomst": "toegelaten", "datum": "2026-03-26", "benoeming": open_ids})
check("23 van 23 benoemingen bijgewerkt" in melding(h)[1], "23 benoemingen in één keer toegelaten")
h = m.get("/")
check(">23 / 23<" in h, "23 van 23 leden op het dashboard")
# documenten in bulk en downloaden
h = m.post("/periode/1/bulk", {"bulk": "documenten", "sjabloon": "kennisgeving_orgaan", "benoeming": open_ids[:5]})
check("5 documenten gemaakt" in melding(h)[1] and "zojuist gemaakte documenten zijn al geselecteerd" in h,
      "5 geloofsbrieven in één keer gemaakt en geselecteerd")
gekozen = re.findall(r'name="d" value="(\d+)" checked', h)
check(len(gekozen) == 5, "de 5 nieuwe documenten staan aangevinkt")
qs = "&".join(f"d={x}" for x in gekozen)
import io as _io2, zipfile as _zf2  # noqa: E401
z = _zf2.ZipFile(_io2.BytesIO(m.get(f"/periode/1/download?vorm=zip&{qs}")))
check(sum(n.startswith("word/") for n in z.namelist()) == 5, "zip met 5 Word-documenten")
pdf = m.get(f"/periode/1/download?vorm=pdf&{qs}")
check(pdf[:4] == b"%PDF", "één PDF om af te drukken")
z = _zf2.ZipFile(_io2.BytesIO(m.post("/periode/1/download", {"vorm": "zip", "d": gekozen})))
check(len(z.namelist()) >= 5, "zip ook via het formulier (POST)")
# vier ogen: laten nakijken (niet verplicht)
h = m.get(f"/document/{gekozen[0]}")
check("Tip: laat een collega dit document nakijken" in h, "documentpagina met de tip over vier ogen")
h = m.post("/periode/1/download", {"vorm": "nakijken", "controleur": "", "d": gekozen[:2]})
check("2 document(en) ter controle voorgelegd" in melding(h)[1] and "ter controle</span>" in h, "2 documenten ter controle voorgelegd")
h = m.post(f"/document/{gekozen[0]}", {"actie": "akkoord"})
check(melding(h)[0] == "fout" and "niet nakijken" in melding(h)[1], "eigen document niet zelf goedkeuren")
h = b.get("/")
check("Nakijken (vier ogen)" in h and f'/document/{gekozen[0]}"' in h, "beheerder ziet het verzoek bij de meldingen")
h = b.post(f"/document/{gekozen[0]}", {"actie": "akkoord", "opmerking": ""})
check("Nagekeken: akkoord" in melding(h)[1] and "nagekeken</span>" in h, "akkoord gegeven")
h = b.post(f"/document/{gekozen[1]}", {"actie": "opmerking", "opmerking": "Aanhef klopt niet"})
check("Aanhef klopt niet" in h, "opmerking teruggestuurd")
h = m.get("/")
check("opmerking van" in h, "medewerker ziet de opmerking bij de meldingen")
h = m.post(f"/document/{gekozen[1]}", {"actie": "vraag", "controleur": "", "toelichting": "Aanhef aangepast"})
check("Het document ligt ter controle" in melding(h)[1] and "Eerder" in h, "opnieuw voorgelegd, met geschiedenis")

# ontslag na de eerste vergadering -> 28 dagen, W 1-3
kid1 = con.execute("SELECT k.id FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=2 AND k.positie=1").fetchone()[0]
h = m.post("/periode/1/tussentijds", {"kandidaat_id": kid1, "soort": "geen", "reden": "ontslag", "datum": "2026-06-01"})
check(melding(h) and melding(h)[0] == "fout" and "vaste opvolging of een tijdelijke" in melding(h)[1],
      "tussentijds: zonder soort een melding")
h = m.post("/periode/1/tussentijds", {"kandidaat_id": kid1, "soort": "vast", "reden": "ontslag", "datum": "2026-06-01",
                                      "reden_tijdelijk": "ziekte", "besluit_datum": "", "ingangsdatum": "", "bevallingsdatum": "",
                                      "toelichting": "benoemd tot wethouder"})
check("<b>28 dagen</b>" in h and "Opengevallen plaats" in h, "tussentijds vast: na de eerste vergadering 28 dagen")
h = naar_benoemde(m, m.post(m.url.replace(BASE, ""), {"datum": "2026-06-04"}))
check("besluit_w1-3" in h, "besluit W 1-3 voorgesteld")
bid_o = re.search(r'action="/benoeming/(\d+)"', h).group(1)
# handtekening van de voorzitter (beheerder van het CSB), daarna komt die in het besluit
_img = Image.new("RGB", (800, 300), (250, 250, 250))
ImageDraw.Draw(_img).line([(200, 200), (300, 100), (400, 200), (500, 100)], fill=(20, 40, 140), width=6)
_buf = _io.BytesIO()
_img.save(_buf, "PNG")
h = b.upload("/csb/1", {"actie": "handtekening"}, [("handtekening.png", _buf.getvalue())], veldnaam="handtekening")
check("opgeslagen en staat aan" in melding(h)[1] and "/csb/1/handtekening.png" in h and "Uitzetten" in h,
      "handtekening voorzitter opgeslagen")
check(b.get("/csb/1/handtekening.png")[:8] == b"\x89PNG\r\n\x1a\n", "handtekening als PNG te zien")
try:
    m.get("/csb/1/handtekening.png")
    check(False, "medewerker mag de handtekening niet ophalen")
except urllib.error.HTTPError as e:
    check(e.code == 403, "medewerker mag de handtekening niet ophalen (403)")
_h = b.upload("/csb/1", {"actie": "handtekening"}, [("leeg.txt", b"geen afbeelding")], veldnaam="handtekening")
check(melding(_h) and melding(_h)[0] == "fout" and "leesbare afbeelding" in melding(_h)[1], "geen afbeelding geweigerd")
h = m.post(f"/benoeming/{bid_o}", {"actie": "document", "sjabloon": "besluit_w1-3"})
check("document is gemaakt" in melding(h)[1], "besluit W 1-3 gemaakt")
_did = re.findall(r'href="/document/(\d+)\.docx"', h)[-1]
with _zf.ZipFile(_io.BytesIO(m.get(f"/document/{_did}.docx"))) as _z:
    _xml = _z.read("word/document.xml").decode()
    check(any(n.startswith("word/media/") for n in _z.namelist()) and "Naam voorzitter:" in _xml,
          "besluit W 1-3 met de ondertekening als tabel en de handtekening")
h = b.post("/csb/1", {"actie": "handtekening_uit"})
check("staat uit" in melding(h)[1] and "Aanzetten" in h, "handtekening uitgezet")

# tijdelijk ontslag wegens ziekte voor lijst 3 nr 1 -> vervanger (10 dagen, ook na de eerste vergadering)
kid31 = con.execute("SELECT k.id FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=3 AND k.positie=1").fetchone()[0]
h = m.get(f"/kandidaat/{kid31}")
check("<b>Tijdelijk ontslag</b>" in h and "0 van de 3 keer" in h, "formulier tijdelijk ontslag op de pagina van een lid")
check("tussentijds?lid=" in h, "pagina van een lid verwijst naar de tussentijdse benoeming")
# via de stappen: lid kiezen, tijdelijk, W 2 van de eerste kandidaat, vervanger benoemen, brieven
h = m.get("/periode/1")
check("Tussentijdse benoeming starten" in h, "periodepagina: knop tussentijdse benoeming")
_l3 = con.execute("SELECT lijst_id FROM kandidaat WHERE id=?", (kid31,)).fetchone()[0]
check(f"tussentijds?lijst={_l3}" in h and f"tussentijds?lid={kid31}" in h, "periodepagina: tussentijdse benoeming per lijst en per lid")
h = m.get(f"/periode/1/tussentijds?lijst={_l3}")
check(h.count("<optgroup") == 1 and "Alle lijsten tonen" in h, "tussentijds: alleen de leden van de gekozen lijst")
h = m.get(f"/periode/1/tussentijds?lid={kid31}")
check(f'<option value="{kid31}" selected' in h and 'aria-current="step"' in h and "Vast of tijdelijk" in h,
      "tussentijds stap 1: lid voorgeselecteerd, stappenbalk")
h = m.post("/periode/1/tussentijds", {"kandidaat_id": kid31, "soort": "tijdelijk", "reden_tijdelijk": "ziekte",
                                      "besluit_datum": "2026-06-10", "ingangsdatum": "2026-06-11", "bevallingsdatum": "",
                                      "reden": "ontslag", "datum": "", "toelichting": ""})
check("Tijdelijke vervanging" in h and "<b>10 dagen</b>" in h and "1 oktober 2026" in h,
      "tijdelijk ontslag: vervanger gezocht, 10 dagen, einde 1 oktober 2026")
_vac = re.search(r"/vacature/(\d+)", m.url).group(1)
_eerste = re.search(r'Komt in aanmerking</h2>.*?href="/kandidaat/(\d+)">([^<]+)</a>', h, re.S)
h = m.post(f"/vacature/{_vac}", {"actie": "w2_maken", "kandidaat_id": _eerste.group(1)})
check("Formulier W 2 maken" in h and "Verklaring W 2 –" in h, "tussentijds: formulier W 2 gemaakt op de vacaturepagina")
h = m.upload(f"/vacature/{_vac}", {"actie": "w2_upload", "kandidaat_id": _eerste.group(1), "reikwijdte": "plaats",
                                   "datum": "2026-06-11", "toelichting": "neemt niet aan"},
             [("w2.pdf", b"%PDF-1.4 verklaring")], veldnaam="bestand")
_tweede = re.search(r'Komt in aanmerking</h2>.*?href="/kandidaat/(\d+)">([^<]+)</a>', h, re.S)
check("is vastgelegd" in melding(h)[1] and _tweede and _tweede.group(1) != _eerste.group(1) and "neemt niet aan" not in _tweede.group(2),
      "tussentijds: na de verklaring W 2 komt de volgende kandidaat in aanmerking")
h = m.post(f"/vacature/{_vac}", {"datum": "2026-06-12"})
check("vervanger is benoemd" in melding(h)[1] and 'aria-current="step"' in h and "W 1-3, met de einddatum" in h,
      "tussentijds: vervanger benoemd, stap Brieven")
h = m.post(f"/vacature/{_vac}", {"actie": "brieven"})
check(melding(h)[1].startswith("3 document(en) gemaakt"), "tussentijds: besluit, kennisgeving en geloofsbrief in één keer")
h = m.post(f"/vacature/{_vac}", {"actie": "brieven"})
check("geen nieuw document" in melding(h)[1] and "Bestond al" in melding(h)[1], "tussentijds: brieven niet dubbel gemaakt")
h = naar_benoemde(m, h)
check("besluit_w1-3" in h and "einde_vervanging" in h, "vervanger benoemd; besluit W 1-3 en brief einde vervanging beschikbaar")
bid_v = re.search(r'action="/benoeming/(\d+)"', h).group(1)
for sj in ("besluit_w1-3", "kennisgeving_benoemde", "kennisgeving_orgaan", "einde_vervanging"):
    h = m.post(f"/benoeming/{bid_v}", {"actie": "document", "sjabloon": sj})
    check("document is gemaakt" in melding(h)[1], f"document {sj} gemaakt")
    if sj == "besluit_w1-3":
        _did = re.findall(r'href="/document/(\d+)\.docx"', h)[-1]
        with _zf.ZipFile(_io.BytesIO(m.get(f"/document/{_did}.docx"))) as _z:
            _xml = _z.read("word/document.xml").decode()
        check("De benoeming geldt tot en met 30 september 2026." in _xml and "tijdelijk ontslag genomen wegens ziekte (artikel X 10" in _xml,
              "besluit W 1-3 bij tijdelijke vervanging: tot en met 30 september 2026")
m.post(f"/benoeming/{bid_v}", {"actie": "aangenomen", "datum": "2026-06-15"})
m.post(f"/benoeming/{bid_v}", {"actie": "toegelaten", "datum": "2026-06-16"})
h = m.get("/periode/1")
# vandaag ligt na 1 oktober 2026: het lidmaatschap is van rechtswege herleefd en de vervanger is geen lid meer
check("is met ingang van 01-10-2026 herleefd" in h and "geen lid meer (einde tijdelijke vervanging)" in h,
      "einde van rechtswege verwerkt bij het openen van de periode")
check(con.execute("SELECT status FROM kandidaat WHERE id=?", (kid31,)).fetchone()[0] == "lid", "lid met tijdelijk ontslag is weer lid")

# CSRF
try:
    urllib.request.build_opener(urllib.request.HTTPCookieProcessor(m.jar)).open(
        urllib.request.Request(BASE + "/periode/1", data=b"actie=data&eerste_vergadering=2026-01-01&csrf=fout"))
    check(False, "CSRF geweigerd")
except urllib.error.HTTPError as e:
    check(e.code == 400, "formulier zonder geldig CSRF-token geweigerd")
h = m.get("/periode/1/logboek")
check("opvolger benoemd" in h and "adres vastgelegd" in h, "logboek bijgehouden")
# voorbeeld Juinen laden, archiveren en vernietigen (als applicatiebeheerder)
h = b.post("/beheer", {"actie": "voorbeeld", "met_benoemingen": "1"})
check("Voorbeeld.</b>" in h and "voorbeeld Juinen is geladen" in h, "voorbeeld Juinen geladen, met melding op de pagina")
vpid = re.search(r"/periode/(\d+)", b.url).group(1)
h = b.post(f"/periode/{vpid}/kennisgevingen", {})
check("45 documenten" in melding(h)[1], "kennisgevingen in het voorbeeld gemaakt")
void = con.execute("SELECT orgaan_id FROM periode WHERE id=?", (vpid,)).fetchone()[0]
h = b.get(f"/orgaan/{void}/register")
check("Testgegevens Juinen" in h and "testbestand.xlsx" in h, "knop testregister bij het voorbeeld Juinen")
check(b.get(f"/orgaan/{void}/register/testbestand.xlsx")[:2] == b"PK", "testbestand als Excel")
h = b.post(f"/orgaan/{void}/register/testgegevens", {})
check("7 registraties" in melding(h)[1] and "Juinen Liberaal" in h and "niet meegedaan" in h and "gold nog niet" in h,
      "testregister ingeladen; controle toont schrapadvies en te laat verzoek")
check("Testgegevens Juinen" not in b.get("/orgaan/1/register"), "geen testknop bij een echt orgaan")
h = b.post(f"/periode/{vpid}", {"actie": "archief"})
check("gearchiveerd" in melding(h)[1] and "Definitief vernietigen" in h and "Benoemingen vastleggen" not in h,
      "gearchiveerd: alleen bekijken, vernietigen mogelijk")
h = b.post(f"/periode/{vpid}", {"actie": "data", "eerste_vergadering": "2026-04-01"})
check("alleen worden bekeken" in melding(h)[1], "wijzigen in een gearchiveerde periode geweigerd")
h = b.post(f"/periode/{vpid}/vernietigen", {"bevestiging": "fout"})
check("verkiezingscode" in melding(h)[1], "vernietigen zonder juiste bevestiging geweigerd")
h = b.post(f"/periode/{vpid}/vernietigen", {"bevestiging": "GR2026_Juinen"})
check("is vernietigd" in melding(h)[1] and "/orgaan/" in b.url, "voorbeeld vernietigd")
try:
    b.get(f"/periode/{vpid}")
    check(False, "vernietigde periode is weg")
except urllib.error.HTTPError as e:
    check(e.code == 404, "vernietigde periode is weg (404)")
h = b.get("/periode/1")
check("23 benoemingen" not in h and "GR2026_Juinen" in h, "de echte periode van CSB Juinen is er nog")

# sjablonen: editor, voorbeeld, opslaan, eigen sjabloon, uploaden, versie terugzetten
h = b.get("/sjablonen?niveau=orgaan:1")
check("Kennisgeving van benoeming aan de benoemde" in h and "standaard" in h, "sjablonenoverzicht per orgaan")
h = b.get("/sjablonen/bewerk?niveau=orgaan:1&code=kennisgeving_benoemde")
check('data-veld="kandidaat_naam"' in h and "Briefhoofd" in h and "<mark" in h, "editor met veldkiezer, werkbalk en voorbeeld")
h = b.post("/sjablonen/bewerk", {"niveau": "orgaan:1", "code": "kennisgeving_benoemde", "actie": "voorbeeld",
                                  "tekst": "Beste {{kandidaat_naam}} {{verzonnen}}"})
check("onbekend-veld" in h and "Onbekende velden" in h, "voorbeeld toont onbekend veld")
h = b.post("/sjablonen/bewerk", {"niveau": "orgaan:1", "code": "kennisgeving_benoemde", "actie": "opslaan",
                                  "tekst": "Beste {{kandidaat_naam}} {{verzonnen}}"})
check("Niet opgeslagen" in h, "opslaan met onbekend veld geweigerd")
td = b.post("/sjablonen/bewerk", {"niveau": "orgaan:1", "code": "", "titel": "Uitnodiging beëdiging", "ontvanger": "benoemde",
                                   "actie": "testdocument", "tekst": "[briefhoofd]\n{{aanhef}},\nWelkom.\n[ondertekening]"})
check(td[:2] == b"PK", "testdocument als Word")
h = b.post("/sjablonen/bewerk", {"niveau": "orgaan:1", "code": "", "titel": "Uitnodiging beëdiging", "ontvanger": "benoemde",
                                  "actie": "opslaan", "tekst": "[briefhoofd]\n{{aanhef}},\nWelkom bij de beëdiging.\n[ondertekening]"})
check("is opgeslagen" in melding(h)[1] and "eigen_uitnodiging" in h, "eigen sjabloon opgeslagen")
h = b.get(f"/kandidaat/{kid31}")
check("Eigen sjablonen" in h and "Uitnodiging beëdiging" in h, "eigen sjabloon te kiezen bij de kandidaat")
code = re.search(r'value="(eigen_[a-z0-9_]+)"', h).group(1)
bid31 = re.search(r'action="/benoeming/(\d+)"', h).group(1)
h = b.post(f"/benoeming/{bid31}", {"actie": "document", "sjabloon": code})
check("document is gemaakt" in melding(h)[1], "document uit eigen sjabloon gemaakt")
w = b.get("/sjablonen/download?code=kennisgeving_orgaan&niveau=orgaan:1")
check(w[:2] == b"PK", "sjabloon downloaden als Word")
h = b.upload("/sjablonen/actie", {"niveau": "orgaan:1", "code": "kennisgeving_orgaan", "actie": "upload"},
             [("geloofsbrief.docx", w)], veldnaam="bestand")
check("nieuwe versie" in melding(h)[1], "Word-sjabloon geüpload als nieuwe versie")
h = b.upload("/sjablonen/actie", {"niveau": "orgaan:1", "code": "kennisgeving_orgaan", "actie": "upload"},
             [("fout.docx", b"geen word")], veldnaam="bestand")
check("geen Word-bestand" in melding(h)[1], "ongeldig bestand geweigerd")
b.upload("/sjablonen/actie", {"niveau": "orgaan:1", "code": "kennisgeving_orgaan", "actie": "upload"}, [("g2.docx", w)], veldnaam="bestand")
h = b.get("/sjablonen?niveau=orgaan:1")
v1 = re.search(r'name="versie_id" value="(\d+)"', h).group(1)
h = b.post("/sjablonen/actie", {"niveau": "orgaan:1", "code": "kennisgeving_orgaan", "actie": "activeer", "versie_id": v1})
check("Versie 1 geldt nu" in melding(h)[1], "oudere versie teruggezet")
h = b.post("/sjablonen/actie", {"niveau": "orgaan:1", "code": "kennisgeving_orgaan", "actie": "uitzetten"})
check("uitgezet" in melding(h)[1], "eigen versie uitgezet")

# samenstelling en tijdlijn
_pid = con.execute("SELECT id FROM periode WHERE status='actief' ORDER BY id LIMIT 1").fetchone()[0]
h = b.get(f"/periode/{_pid}/zetels")
check("Samenstelling per lijst" in h and "Tijdlijn per zetel" in h, "samenstelling en tijdlijn")

# raadslid wordt wethouder: blijft lid tot de toelating van de opvolger (art. 13 lid 2 onder b Gemeentewet)
_w = con.execute("SELECT k.id FROM kandidaat k JOIN periode p ON p.id=k.periode_id WHERE p.categorie='GR' AND k.status='lid' "
                 "AND p.status='actief' ORDER BY k.id DESC LIMIT 1").fetchone()
if _w:
    h = b.post(f"/kandidaat/{_w[0]}", {"actie": "vertrek", "reden": "wethouder", "datum": "2026-11-02", "toelichting": ""})
    h = b.get(f"/kandidaat/{_w[0]}")
    check("blijft lid tot de toelating van de opvolger" in h, "wethouder blijft lid tot de toelating van de opvolger")

# feestdagen en meldingen
h = b.get("/beheer/feestdagen")
check("Algemene termijnenwet" in h and "Goede Vrijdag" in h and "Tweede Pinksterdag" in h, "feestdagenpagina")
h = b.post("/beheer/feestdagen", {"actie": "toevoegen", "datum": "2027-06-01", "naam": "Testdag"})
check("toegevoegd" in melding(h)[1] and "Testdag" in h, "extra feestdag toegevoegd")
h = b.post("/beheer/feestdagen", {"actie": "verwijderen", "datum": "2027-06-01"})
check("verwijderd" in melding(h)[1] and "Testdag" not in h, "extra feestdag verwijderd")
h = b.get("/")
check('id="meldingen-kop"' in h, "meldingenkader op het dashboard")

# bestaande brief uploaden, invulplekken vervangen, opslaan als eigen sjabloon
from docx import Document as _Doc  # noqa: E402
_d = _Doc()
_d.add_paragraph("Geachte heer Jansen,")
_d.add_paragraph("U bent benoemd tot lid van <naam orgaan>. Antwoord voor <datum>.")
_buf = io.BytesIO()
_d.save(_buf)
h = b.upload("/sjablonen/brief", {"niveau": "orgaan:1", "doel": "", "titel": "Oude benoemingsbrief", "ontvanger": "benoemde"},
             [("oude brief.docx", _buf.getvalue())], veldnaam="bestand")
check("is ingelezen" in melding(h)[1] and "&lt;naam orgaan&gt;" in h and "invulplek" in h, "bestaande brief ingelezen met voorstellen")
cid = con.execute("SELECT max(id) FROM sjabloon_concept").fetchone()[0]
velden_vs = {"actie": "voorstellen"}
for i, (tekst, veld) in enumerate(re.findall(r'name="tekst_(?:\d+)" value="([^"]+)".*?<option value="([a-z_]*)" [^>]*selected', h, re.S)):
    velden_vs.update({f"tekst_{i}": html_mod.unescape(tekst), f"veld_{i}": veld, f"mee_{i}": "1"})
h = b.post(f"/sjablonen/brief/{cid}", velden_vs)
check("vervangingen gedaan" in melding(h)[1] and "{{orgaan_naam}}" in h and "{{aanhef}}" in h, "voorstellen toegepast")
h = b.post(f"/sjablonen/brief/{cid}", {"actie": "vervang", "zoek": "Antwoord voor", "veld": "bestaat_niet"})
check(melding(h)[0] == "fout", "onbekend veld geweigerd")
h = b.post(f"/sjablonen/brief/{cid}", {"actie": "opslaan"})
check("Oude benoemingsbrief" in melding(h)[1], "brief opgeslagen als eigen sjabloon")
check(con.execute("SELECT bron FROM sjabloon WHERE code='eigen_oude_benoemingsbrief'").fetchone()[0] == "upload", "eigen sjabloon is Word-bestand")
h = b.post("/sjablonen/actie", {"niveau": "orgaan:1", "code": "kennisgeving_orgaan", "actie": "aanpassen"})
check("geopend om aan te passen" in melding(h)[1] and "Kennisgeving" in h, "bestaand sjabloon in Word-vorm aanpassen")

# verklaring W 2: formulier maken, ondertekend uploaden, intrekken
kw2 = con.execute("SELECT k.id FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE k.periode_id=1 AND l.nr=1 "
                  "AND k.status='kandidaat' AND k.gekozen=0 ORDER BY k.rang LIMIT 1").fetchone()[0]
h = b.get(f"/kandidaat/{kw2}")
check("Verklaring W 2" in h and 'value="w2_maken"' in h and 'value="w2_upload"' in h, "W 2-blok bij Voor opvolging")
h = b.post(f"/kandidaat/{kw2}", {"actie": "w2_maken", "vacature_id": ""})
check("formulier verklaring W 2 is gemaakt" in melding(h)[1] and "Verklaring W 2 –" in h, "formulier W 2 gemaakt en in de documentenlijst")
did = re.search(r'href="/document/(\d+)\.docx">Word</a>', h).group(1)
check(b.get(f"/document/{did}.pdf")[:4] == b"%PDF", "formulier W 2 als PDF")
h = b.upload(f"/kandidaat/{kw2}", {"actie": "w2_upload", "reikwijdte": "alle", "datum": "2026-06-01", "toelichting": "per post"},
             [("verklaring.txt", b"geen pdf")], veldnaam="bestand")
check(melding(h)[0] == "fout", "verkeerd bestandstype geweigerd")
h = b.upload(f"/kandidaat/{kw2}", {"actie": "w2_upload", "reikwijdte": "alle", "datum": "2026-06-01", "toelichting": "per post"},
             [("ondertekend.pdf", b"%PDF-1.4 test")], veldnaam="bestand")
check("is vastgelegd" in melding(h)[1] and "ondertekend.pdf" in h and "voor alle plaatsen (W 2, eerste lid, onder f): <b>ja</b>" in h,
      "ondertekende verklaring geüpload; kandidaat buiten beschouwing")
rid = re.search(r'href="/verklaring/(\d+)"', h).group(1)
check(b.get(f"/verklaring/{rid}")[:4] == b"%PDF", "geüploade verklaring te downloaden")
h = b.post(f"/kandidaat/{kw2}", {"actie": "w2_intrekken", "verklaring_id": rid, "datum": "2026-06-05"})
check("ingetrokken" in melding(h)[1] and "voor alle plaatsen (W 2, eerste lid, onder f): <b>nee</b>" in h, "verklaring ingetrokken")

# lijstuitputting (23 zetels: W 4, tweede lid)
l5 = con.execute("SELECT id FROM lijst WHERE periode_id=1 AND nr=5").fetchone()[0]
con.execute("UPDATE kandidaat SET wil_niet=1 WHERE lijst_id=? AND status IN ('kandidaat', 'vertrokken')", (l5,))
con.commit()
lid5 = con.execute("SELECT id FROM kandidaat WHERE lijst_id=? AND status='lid' ORDER BY rang DESC LIMIT 1", (l5,)).fetchone()
if lid5 is None:
    check(False, "lid op lijst 5 gevonden")
h = b.post(f"/kandidaat/{lid5[0]}", {"actie": "vertrek", "reden": "ontslag", "datum": "2026-07-01", "toelichting": "verhuisd"})
vid5 = con.execute("SELECT id FROM vacature WHERE kandidaat_id=? ORDER BY id DESC", (lid5[0],)).fetchone()[0]
h = b.get(f"/vacature/{vid5}")
check("Lijstuitputting" in h and "W 4, tweede lid" in h, "vacaturepagina toont lijstuitputting en W 4, tweede lid")
h = b.post(f"/vacature/{vid5}", {"actie": "geen_opvolger", "datum": "2026-07-03", "toelichting": ""})
check("geen opvolger" in melding(h)[1], "besluit geen opvolger vastgelegd")
h = b.post(f"/vacature/{vid5}", {"actie": "document", "sjabloon": "besluit_w4"})
check("document is gemaakt" in melding(h)[1] and "Besluit geen opvolger (W 4)" in h, "besluit W 4 gemaakt")
did = re.search(r'href="/document/(\d+)\.pdf"', h).group(1)
check(b.get(f"/document/{did}.pdf")[:4] == b"%PDF", "besluit W 4 als PDF")
check("Versie " in h, "versienummer onderaan de pagina")

# register van aanduidingen
from PIL import Image as _Img  # noqa: E402
_buf = _io2.BytesIO()
_Img.new("RGB", (300, 100), "white").save(_buf, "JPEG", dpi=(300, 300))
h = b.get("/orgaan/1/register")
check("Register van aanduidingen" in h and "Controle na de verkiezing" in h, "registerpagina met controle")
h = b.upload("/orgaan/1/register/nieuw", {"actie": "opslaan", "nr": "", "aanduiding": "Lokaal Vooruit", "gemachtigde": "A. de Vries",
                                         "pv_gemachtigde": "B. Jansen", "verzoek_datum": "2025-12-01", "besluit_datum": "2025-12-08",
                                         "logo_besluit_datum": "2025-12-08"}, [("logo.jpg", _buf.getvalue())], veldnaam="logo")
check("opgenomen" in melding(h)[1] and "Voldoet aan de ingestelde eisen" in h, "aanduiding met logo geregistreerd")
aid = re.search(r'/aanduiding/(\d+)/logo', h).group(1)
check(b.get(f"/aanduiding/{aid}/logo")[:3] == b"\xff\xd8\xff", "logo te bekijken")
csv_ = "Partijnaam;Gemachtigde;Datum verzoek\nWeg Partij;C. Pieters;01-12-2021\nVeel Te Lange Partijnaam Voor Het Stembiljet Juinen;D. Smit;01-12-2021\n".encode()
h = b.upload("/orgaan/1/register/inlezen", {}, [("register.csv", csv_)], veldnaam="bestand")
check('value="aanduiding" selected' in h and "Weg Partij" in h, "inlezen: kolommen herkend")
token = re.search(r'name="token" value="([^"]+)"', h).group(1)
h = b.post("/orgaan/1/register/inlezen", {"stap": "toewijzen", "token": token, "kolom0": "aanduiding", "kolom1": "gemachtigde",
                                          "kolom2": "verzoek_datum", "bestaand": "overslaan"})
check("2 registraties toegevoegd" in melding(h)[1] and "tekens" in h, "register ingelezen, waarschuwing te lange naam zonder blokkade")
check("niet meegedaan" in h and "Weg Partij" in h, "controle: niet-deelnemende partij gesignaleerd")
h = b.get("/periode/1")
check("geregistreerde partij(en) deden niet mee" in h, "advies over schrappen op de pagina van de periode")
wid = con.execute("SELECT id FROM aanduiding WHERE aanduiding='Weg Partij'").fetchone()[0]
h = b.post(f"/aanduiding/{wid}", {"actie": "schrappen", "grond": "d", "datum": "2026-03-25", "toelichting": "geen lijst GR 2026"})
check("geschrapt" in melding(h)[1], "aanduiding geschrapt")
check(b.get(f"/aanduiding/{wid}/besluit?soort=schrapping&vorm=pdf")[:4] == b"%PDF", "besluit tot schrapping als PDF")
check(b.get(f"/aanduiding/{aid}/besluit?soort=registratie")[:2] == b"PK", "besluit tot registratie als Word")
pub = b.get("/orgaan/1/register/publicatie?vorm=csv&verkiezingsdatum=2026-03-18&gemachtigden=1").decode("utf-8")
check("Lokaal Vooruit" in pub and "Weg Partij" not in pub, "publicatie (CSV) zonder geschrapte partij")
check(b.get("/orgaan/1/register/publicatie?vorm=pdf")[:4] == b"%PDF", "publicatie als PDF")
h = b.post(f"/aanduiding/{wid}", {"actie": "vernietigen", "bevestiging": "Weg Partij"})
check("vernietigd" in melding(h)[1], "geschrapte registratie vernietigd")

# logo's publiceren en pakket voor de drukker
z = b.get("/orgaan/1/register/publicatie?vorm=logos")
check(z[:2] == b"PK" and b"logos/" in z, "logo's als zip te publiceren")
h = b.post("/orgaan/1/register/verkiezing", {"actie": "nieuw", "naam": "Gemeenteraadsverkiezing 2030", "datum": "2030-03-13"})
check("is aangemaakt" in melding(h)[1], "aankomende verkiezing aangemaakt")
plan_id = re.search(r'name="plan" value="(\d+)"', h).group(1)
lv = con.execute("SELECT id FROM aanduiding WHERE aanduiding='Lokaal Vooruit' AND orgaan_id=1").fetchone()[0]
h = b.post("/orgaan/1/register/verkiezing", {"actie": "bewaren", "plan": plan_id, f"mee_{lv}": "1", f"nr_{lv}": "1"})
check("opgeslagen" in melding(h)[1] and "in orde" in h, "deelname en lijstnummer opgeslagen")
h = b.upload("/orgaan/1/register/verkiezing", {"actie": "extra", "plan": plan_id, "naam": "Landelijke Partij", "lijstnummer": "2"},
             [("lp.jpg", _buf.getvalue())], veldnaam="logo")
check("toegevoegd" in melding(h)[1] and "buiten register" in h, "lijst buiten het register met logo toegevoegd")
z = b.get(f"/orgaan/1/register/verkiezing/{plan_id}/drukker.zip")
check(z[:2] == b"PK" and b"lijst_01_lokaal_vooruit" in z and b"lijst_02_landelijke_partij" in z, "pakket voor de drukker")
check(b.get(f"/orgaan/1/register/verkiezing/{plan_id}/drukker.pdf")[:4] == b"%PDF", "overzicht logo's als PDF")
_kl = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "testdata", "Kandidatenlijsten_GR2026_Juinen.eml.xml"), "rb").read()
h = b.upload("/orgaan/1/register/verkiezing", {"actie": "kandidatenlijsten", "plan": plan_id}, [("kl.xml", _kl)], veldnaam="bestand")
check(melding(h) and "lijsten ingelezen" in melding(h)[1] and "andere dan bij deze verkiezing" in melding(h)[1],
      "deelname overgenomen uit de kandidatenlijsten (230b), met melding over de datum")

# back-up en herstel
h = b.get("/versie")
check("1." in h and "Back-up en herstel" in h, "versiepagina met wijzigingen")
try:
    m.get("/beheer/backup")
    check(False, "back-up alleen voor de appbeheerder")
except urllib.error.HTTPError as e:
    check(e.code == 403, "back-up alleen voor de appbeheerder (403)")
h = b.post("/beheer/backup", {"actie": "maken", "wachtwoord": "kort"})
check(melding(h)[0] == "fout", "te kort wachtwoord voor back-up geweigerd")
h = b.post("/beheer/backup", {"actie": "maken", "wachtwoord": "back-up-wachtwoord-1"})
check("is gemaakt" in melding(h)[1] and "versleuteld" in h, "versleutelde back-up gemaakt")
bnaam = re.search(r'href="/beheer/backup/(benoemingen-backup-[^"]+)"', h).group(1)
check(b.get(f"/beheer/backup/{bnaam}")[:5] == b"BCSB-", "back-up te downloaden")
aantal_voor = con.execute("SELECT COUNT(*) FROM aanduiding").fetchone()[0]
con.execute("DELETE FROM aanduiding_log")
con.execute("DELETE FROM aanduiding")
con.commit()
h = b.post("/beheer/backup", {"actie": "terugzetten", "naam": bnaam, "wachtwoord": "back-up-wachtwoord-1", "bevestiging": "nee"})
check(melding(h)[0] == "fout", "terugzetten zonder bevestiging geweigerd")
h = b.post("/beheer/backup", {"actie": "terugzetten", "naam": bnaam, "wachtwoord": "verkeerd-wachtwoord", "bevestiging": "TERUGZETTEN"})
check("wachtwoord klopt niet" in melding(h)[1], "verkeerd wachtwoord geweigerd")
h = b.post("/beheer/backup", {"actie": "terugzetten", "naam": bnaam, "wachtwoord": "back-up-wachtwoord-1", "bevestiging": "TERUGZETTEN"})
check("Back-up teruggezet" in h and "voor-herstel" in h, "back-up teruggezet met veiligheidsback-up")
check(con.execute("SELECT COUNT(*) FROM aanduiding").fetchone()[0] == aantal_voor, "gegevens zijn terug")
h = b.get("/beheer/backup")
check('name="wachtwoord"' in h and "Inloggen" in h and "Back-ups" not in h, "na terugzetten uitgelogd")
h = b.post("/inloggen", {"gebruikersnaam": "beheer", "wachtwoord": "geheim-wachtwoord-1"})
check("Back-ups" in b.get("/beheer/backup"), "opnieuw ingelogd na terugzetten")

# logboek: mislukte inlogpoging, overzicht, CSV, bewaartermijn
b3 = Browser()
b3.get("/inloggen")
h = b3.post("/inloggen", {"gebruikersnaam": "beheer", "wachtwoord": "fout-wachtwoord-99"})
check("klopt niet" in h, "mislukte inlogpoging")
h = b.get("/beheer/logboek?soort=inloggen")
check("inloggen mislukt" in h and "ingelogd" in h and '"ip"' in h.replace("&#34;", '"'), "logboek toont inlogpogingen met IP-adres")
h = b.get("/beheer/logboek?q=gebruiker+aangemaakt")
check("gebruiker aangemaakt" in h and "inloggen mislukt" not in h, "zoeken in het logboek")
csvdata = b.get("/beheer/logboek?soort=inloggen&vorm=csv")
csvdata = csvdata.decode("utf-8-sig") if isinstance(csvdata, bytes) else csvdata
check(csvdata.lstrip("\ufeff").startswith("id;wanneer;gebruiker") and "inloggen mislukt" in csvdata, "logboek als CSV")
h = b.post("/beheer/logboek", {"actie": "bewaren", "inlog": "6", "algemeen": "0"})
check(melding(h) and "Bewaartermijn opgeslagen" in melding(h)[1] and 'name="inlog" value="6"' in h, "bewaartermijn opgeslagen")
h = b.post("/beheer/logboek", {"actie": "opruimen"})
check(melding(h) and melding(h)[1].startswith("Opgeruimd"), "logboek nu opgeruimd")
check(b3.get("/beheer/logboek").count("Logboek") == 0 or "Inloggen" in b3.get("/beheer/logboek"), "logboek niet zonder inloggen")
for _i in range(5):
    h = b3.post("/inloggen", {"gebruikersnaam": "niemand", "wachtwoord": "fout-wachtwoord-99"})
check("klopt niet" in h, "vijf mislukte pogingen")
h = b3.post("/inloggen", {"gebruikersnaam": "niemand", "wachtwoord": "fout-wachtwoord-99"})
check("Te veel mislukte pogingen" in h, "zesde poging geblokkeerd (telt uit het logboek)")
h = b3.post("/inloggen", {"gebruikersnaam": "beheer", "wachtwoord": "geheim-wachtwoord-1"})
check("Te veel" not in h and "klopt niet" not in h, "andere gebruiker kan gewoon inloggen")

# termijn als agenda-afspraak (.ics)
r = con.execute("SELECT id, kandidaat_id FROM benoeming WHERE status='open' AND uiterste_datum >= date('now') LIMIT 1").fetchone()
if r is None:
    r = con.execute("SELECT id, kandidaat_id FROM benoeming WHERE status='open' LIMIT 1").fetchone()
    con.execute("UPDATE benoeming SET uiterste_datum=date('now', '+5 days') WHERE id=?", (r[0],))
    con.commit()
h = m.get(f"/kandidaat/{r[1]}")
check(f'/agenda/benoeming/{r[0]}.ics' in h and "In agenda zetten" in h, "kandidaat: knop In agenda zetten")
ics_data = m.get(f"/agenda/benoeming/{r[0]}.ics")
ics_data = ics_data.decode() if isinstance(ics_data, bytes) else ics_data
check(ics_data.startswith("BEGIN:VCALENDAR") and "DTSTART;VALUE=DATE:" in ics_data and "BEGIN:VALARM" in ics_data
      and f"/kandidaat/{r[1]}" in ics_data.replace("\r\n ", ""), "agenda-afspraak (.ics) met herinnering en link")
check(f'/agenda/benoeming/{r[0]}.ics' in m.get("/"), "agenda-link ook op het overzicht")

# tweestapsverificatie (TOTP): zelf aanzetten, inloggen met code of herstelcode, verplicht stellen
import time as _t  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import auth as _auth  # noqa: E402


def _sleutel(h):
    return re.search(r'<code class="sleutel">([A-Z2-7 ]+)</code>', h).group(1).replace(" ", "")


def _code(geheim, verschuif=0):
    return _auth.totp(geheim, int(_t.time() // 30) + verschuif)


h = m.get("/tweestaps")
check('src="data:image/svg+xml' in h and "Sleutel:" in h, "tweestaps: QR-code en sleutel")
geheim_m = _sleutel(h)
h = m.post("/tweestaps", {"actie": "aanzetten", "code": "000000" if _code(geheim_m) != "000000" else "111111"})
check("klopt niet" in h, "tweestaps: verkeerde code bij koppelen geweigerd")
h = m.post("/tweestaps", {"actie": "aanzetten", "code": _code(geheim_m)})
codes_m = re.findall(r"<li><code>([a-z0-9]{4}-[a-z0-9]{4})</code></li>", h)
check(len(codes_m) == 10, "tweestaps aan: tien herstelcodes getoond")
m2 = Browser()
m2.get("/inloggen")
h = m2.post("/inloggen", {"gebruikersnaam": "griffie", "wachtwoord": "griffie-wachtwoord"})
check("Code uit de app" in h and m2.url.endswith("/inloggen/code"), "na het wachtwoord: vraag om de code")
check("/inloggen" in m2.url and "Overzicht</h1>" not in m2.get("/"), "zonder code nog niet ingelogd")
m2.get("/inloggen/code")
h = m2.post("/inloggen/code", {"code": "12345"})
check("klopt niet" in h, "verkeerde code geweigerd")
h = m2.post("/inloggen/code", {"code": _code(geheim_m, 1)})
check("Overzicht</h1>" in h, "ingelogd met de code uit de app")
m3 = Browser()
m3.get("/inloggen")
m3.post("/inloggen", {"gebruikersnaam": "griffie", "wachtwoord": "griffie-wachtwoord"})
h = m3.post("/inloggen/code", {"code": _code(geheim_m, 1)})
check("klopt niet" in h, "dezelfde code werkt geen tweede keer")
h = m3.post("/inloggen/code", {"code": codes_m[0].upper()})
check("herstelcode" in h and "nog 9 over" in h, "ingelogd met een herstelcode, nog 9 over")
h = b.post("/beheer", {"actie": "tweestaps_verplicht", "verplicht": "1"})
check(melding(h)[0] == "fout" and "eerst tweestapsverificatie voor uzelf" in melding(h)[1], "verplicht stellen kan pas als de beheerder het zelf heeft")
h = b.get("/tweestaps")
geheim_b = _sleutel(h)
b.post("/tweestaps", {"actie": "aanzetten", "code": _code(geheim_b)})
h = b.post("/beheer", {"actie": "tweestaps_verplicht", "verplicht": "1"})
check("Opgeslagen" in melding(h)[1] and 'name="verplicht" value="1" checked' in h, "tweestaps verplicht gesteld")
b.post("/beheer", {"actie": "gebruiker", "gebruikersnaam": "nieuw", "naam": "Nieuwe collega", "wachtwoord": "nieuw-wachtwoord-1"})
n = Browser()
n.get("/inloggen")
h = n.post("/inloggen", {"gebruikersnaam": "nieuw", "wachtwoord": "nieuw-wachtwoord-1"})
check("Tweestapsverificatie inrichten" in h, "verplicht: nieuwe gebruiker richt het in na het wachtwoord")
h = n.post("/inloggen/inrichten", {"code": _code(_sleutel(h))})
check(len(re.findall(r"<li><code>", h)) == 10 and "Ik heb ze bewaard" in h, "ingericht en ingelogd, herstelcodes getoond")
uid_m = re.search(r'name="actie" value="tweestaps_weg"><input type="hidden" name="gebruiker_id" value="(\d+)"', b.get("/beheer")).group(1)
h = b.post("/beheer", {"actie": "tweestaps_weg", "gebruiker_id": uid_m})
check("Opgeslagen" in melding(h)[1], "beheerder zet tweestaps van een gebruiker uit (verloren telefoon)")
h = m2.get("/")
check("Tweestapsverificatie is verplicht" in h, "verplicht en uitgezet: eerst opnieuw inrichten")
h = b.post("/beheer", {"actie": "tweestaps_verplicht"})
check('name="verplicht" value="1" checked' not in h, "tweestaps niet meer verplicht")
print("Alles goed.")
