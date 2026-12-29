"""Zetelwacht: webapp voor benoemingen en opvolging bij centrale stembureaus (Starlette).

De routes staan per onderwerp in app/routes_*.py; gedeelde hulpfuncties in app/web.py. Hier: foutafhandeling,
middleware en het opbouwen van de app."""
from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import time
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.sessions import SessionMiddleware
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from . import backup, db, logboek as logmod, termijnen, versie
from .routes_account import (dashboard, favicon, inloggen, inloggen_code, inloggen_inrichten, installeren, tweestaps,
                             uitloggen, wachtwoord)
from .routes_beheer import (
    backup_download,
    backup_pagina,
    beheer,
    csb_handtekening,
    csb_instellingen,
    feestdagen_pagina,
    logboek_beheer,
    versie_pagina,
)
from .routes_periode import (
    alle_kennisgevingen,
    benoeming,
    bestand_download,
    bulk,
    agenda_download,
    document_download,
    document_pagina,
    download_documenten,
    inlezen,
    kandidaat,
    logboek,
    orgaan,
    periode,
    tussentijds,
    vacature,
    verklaring_download,
    vernietigen,
    zetels,
)
from .routes_register import (
    aanduiding_besluit,
    aanduiding_bewerk,
    aanduiding_logo,
    aankomende_verkiezing,
    drukker_download,
    register_inlezen,
    register_overzicht,
    register_publicatie,
    register_testbestand,
    register_testgegevens,
    register_voorbeeldbestand,
)
from .routes_sjablonen import (
    sjablonen_overzicht,
    sjabloon_actie,
    sjabloon_brief,
    sjabloon_brief_upload,
    sjabloon_download,
    sjabloon_editor,
)
from .web import fout, HIER, HTTPS_AAN, onverwachte_fout, PREFIX, secret_key


class Submap:
    """Laat de app werken onder een submap (BENOEMINGEN_PREFIX), ook achter een proxy.

    Werkt in beide gevallen: de proxy stuurt het pad mét de submap door (/benoemingen/inloggen),
    of hij haalt de submap er zelf af (/inloggen).
    """

    def __init__(self, app, prefix: str):
        self.app, self.prefix = app, prefix

    async def __call__(self, scope, receive, send):
        if self.prefix and scope["type"] in ("http", "websocket"):
            pad = scope.get("path", "")
            if pad == self.prefix or pad.startswith(self.prefix + "/"):
                rest = pad[len(self.prefix):] or "/"
                scope = dict(scope, path=rest, raw_path=rest.encode())
        return await self.app(scope, receive, send)


class Beveiligingskoppen:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def s(msg):
            if msg["type"] == "http.response.start":
                h = msg.setdefault("headers", [])
                h += [(b"x-frame-options", b"DENY"), (b"x-content-type-options", b"nosniff"),
                      (b"referrer-policy", b"same-origin"),
                      (b"content-security-policy", b"default-src 'self'; style-src 'self'; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'")]
            await send(msg)
        return await self.app(scope, receive, s)


def ruim_uploads_op(max_uur=24):
    map_ = os.path.join(db.DATA_DIR, "upload")
    if not os.path.isdir(map_):
        return
    grens = time.time() - max_uur * 3600
    for n in os.listdir(map_):
        p = os.path.join(map_, n)
        if os.path.getmtime(p) < grens:
            shutil.rmtree(p, ignore_errors=True)


def maak_app():
    logmod.stel_in()
    con = db.connect()
    db.init(con)
    con.close()
    ruim_uploads_op()
    routes = [
        Route("/", dashboard),
        Route("/installeren", installeren, methods=["GET", "POST"]),
        Route("/favicon.ico", favicon),
        Route("/inloggen", inloggen, methods=["GET", "POST"]),
        Route("/uitloggen", uitloggen, methods=["POST"]),
        Route("/wachtwoord", wachtwoord, methods=["GET", "POST"]),
        Route("/inloggen/code", inloggen_code, methods=["GET", "POST"]),
        Route("/inloggen/inrichten", inloggen_inrichten, methods=["GET", "POST"]),
        Route("/tweestaps", tweestaps, methods=["GET", "POST"]),
        Route("/beheer", beheer, methods=["GET", "POST"]),
        Route("/beheer/backup", backup_pagina, methods=["GET", "POST"]),
        Route("/beheer/backup/{naam:str}", backup_download),
        Route("/versie", versie_pagina),
        Route("/csb/{id:int}", csb_instellingen, methods=["GET", "POST"]),
        Route("/csb/{id:int}/handtekening.png", csb_handtekening),
        Route("/orgaan/{id:int}", orgaan, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/inlezen", inlezen, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/register", register_overzicht, methods=["GET", "POST"]),
        Route("/orgaan/{oid:int}/register/nieuw", aanduiding_bewerk, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/register/inlezen", register_inlezen, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/register/publicatie", register_publicatie),
        Route("/orgaan/{id:int}/register/verkiezing", aankomende_verkiezing, methods=["GET", "POST"]),
        Route("/orgaan/{id:int}/register/verkiezing/{plan:int}/drukker.{vorm:str}", drukker_download),
        Route("/orgaan/{id:int}/register/voorbeeld.csv", register_voorbeeldbestand),
        Route("/orgaan/{id:int}/register/testbestand.{vorm:str}", register_testbestand),
        Route("/orgaan/{id:int}/register/testgegevens", register_testgegevens, methods=["POST"]),
        Route("/aanduiding/{id:int}", aanduiding_bewerk, methods=["GET", "POST"]),
        Route("/aanduiding/{id:int}/logo", aanduiding_logo),
        Route("/aanduiding/{id:int}/besluit", aanduiding_besluit),
        Route("/periode/{id:int}", periode, methods=["GET", "POST"]),
        Route("/periode/{id:int}/kennisgevingen", alle_kennisgevingen, methods=["POST"]),
        Route("/periode/{id:int}/tussentijds", tussentijds, methods=["GET", "POST"]),
        Route("/periode/{id:int}/logboek", logboek),
        Route("/periode/{id:int}/zetels", zetels),
        Route("/periode/{id:int}/vernietigen", vernietigen, methods=["POST"]),
        Route("/periode/{id:int}/bulk", bulk, methods=["POST"]),
        Route("/periode/{id:int}/download", download_documenten, methods=["GET", "POST"]),
        Route("/kandidaat/{id:int}", kandidaat, methods=["GET", "POST"]),
        Route("/benoeming/{id:int}", benoeming, methods=["GET", "POST"]),
        Route("/vacature/{id:int}", vacature, methods=["GET", "POST"]),
        Route("/document/{id:int}", document_pagina, methods=["GET", "POST"]),
        Route("/document/{id:int}.{fmt:str}", document_download),
        Route("/agenda/{soort:str}/{id:int}.ics", agenda_download),
        Route("/bestand/{id:int}", bestand_download),
        Route("/verklaring/{id:int}", verklaring_download),
        Route("/sjablonen", sjablonen_overzicht),
        Route("/sjablonen/bewerk", sjabloon_editor, methods=["GET", "POST"]),
        Route("/sjablonen/actie", sjabloon_actie, methods=["POST"]),
        Route("/sjablonen/download", sjabloon_download),
        Route("/sjablonen/brief", sjabloon_brief_upload, methods=["POST"]),
        Route("/beheer/feestdagen", feestdagen_pagina, methods=["GET", "POST"]),
        Route("/beheer/logboek", logboek_beheer, methods=["GET", "POST"]),
        Route("/sjablonen/brief/{id:int}", sjabloon_brief, methods=["GET", "POST"]),
        Route("/sjablonen/{naam:str}.docx", sjabloon_download),
        Mount("/static", StaticFiles(directory=os.path.join(HIER, "static")), name="static"),
    ]
    secure = HTTPS_AAN
    @contextlib.asynccontextmanager
    async def levensloop(app):
        taken = []
        if os.environ.get("BENOEMINGEN_BACKUP_PLANNER", "1") != "0":
            taken.append(asyncio.create_task(backup.planner()))
        if termijnen.online_aan():
            taken.append(asyncio.create_task(termijnen.planner()))
        taken.append(asyncio.create_task(logmod.planner()))
        logmod.log.info("Zetelwacht %s gestart (data %s, submap %s, https %s, back-upplanner %s, feestdagen online %s)",
                        versie.VERSIE, os.path.dirname(db.DB_PATH), PREFIX or "-", "aan" if HTTPS_AAN else "uit",
                        "aan" if os.environ.get("BENOEMINGEN_BACKUP_PLANNER", "1") != "0" else "uit",
                        "aan" if termijnen.online_aan() else "uit")
        try:
            yield
        finally:
            for t in taken:
                t.cancel()

    return Starlette(routes=routes, exception_handlers={HTTPException: fout, Exception: onverwachte_fout}, lifespan=levensloop,
                     middleware=[Middleware(Submap, prefix=PREFIX), Middleware(Beveiligingskoppen),
                                 Middleware(SessionMiddleware, secret_key=secret_key(), session_cookie="benoemingen",
                                            path=PREFIX or "/", max_age=8 * 3600, same_site="strict", https_only=secure)])


app = maak_app()
