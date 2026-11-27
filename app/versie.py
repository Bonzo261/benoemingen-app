"""Versienummer van de app.

Het versienummer volgt semantische versies (MAJOR.MINOR.PATCH). Verhoog het in dezelfde pull request als de
wijziging en vul WIJZIGINGEN.md aan. Na het mergen krijgt de commit op main een git-tag vX.Y.Z; de workflow
publiceert het image dan ook onder dat versienummer op Docker Hub.
"""
from __future__ import annotations

import os
import re

VERSIE = "1.15.0"


def bouw() -> str:
    """Korte commit-hash uit de build-arg (of 'ontwikkel' bij draaien vanaf de broncode)."""
    v = os.environ.get("BENOEMINGEN_VERSIE", "")
    if re.fullmatch(r"[0-9a-f]{40}", v):
        return v[:7]
    if re.fullmatch(r"v?\d+\.\d+\.\d+.*", v):
        return ""  # gebouwd vanaf een tag: het versienummer zegt genoeg
    return v or "ontwikkel"


def bouwdatum() -> str:
    d = os.environ.get("BENOEMINGEN_BOUWDATUM", "")[:10]
    return f"{d[8:10]}-{d[5:7]}-{d[:4]}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else ""


def volledig() -> str:
    """Bijvoorbeeld: 1.7.0 · 1a2b3c4 · 25-11-2026."""
    return " · ".join(x for x in (VERSIE, bouw(), bouwdatum()) if x)


def wijzigingen() -> list[dict]:
    """De versies uit WIJZIGINGEN.md: [{versie, datum, punten: [...]}], nieuwste eerst."""
    pad = os.path.join(os.path.dirname(__file__), "WIJZIGINGEN.md")
    uit, huidig = [], None
    for regel in open(pad, encoding="utf-8").read().splitlines():
        m = re.match(r"^## (\S+)(?: – (.+))?$", regel)
        if m:
            huidig = {"versie": m.group(1), "datum": m.group(2) or "", "punten": []}
            uit.append(huidig)
        elif huidig is not None and regel.startswith("- "):
            huidig["punten"].append(regel[2:].strip())
        elif huidig is not None and regel.startswith("  ") and huidig["punten"]:
            huidig["punten"][-1] += " " + regel.strip()
    return uit
