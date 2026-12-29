"""Vier ogen: een collega laten nakijken wat de app heeft gemaakt.

Niet verplicht. Een medewerker kan een document ter controle voorleggen aan een collega, of aan iedere collega met
toegang tot het orgaan. Die zet er "akkoord" of een opmerking bij. Wie het document maakte of het voorlegde, kan het
zelf niet goedkeuren. Het laatste verzoek per document geeft de stand.
"""
from __future__ import annotations

from . import auth, db

STAND = {
    "open": "ter controle",
    "akkoord": "nagekeken",
    "opmerking": "opmerking",
    "ingetrokken": "ingetrokken",
}


class NakijkFout(ValueError):
    pass


def collega_s(con, orgaan_id: int, behalve: int) -> list:
    """Actieve gebruikers met toegang tot het orgaan (ook lezers en de appbeheerders), zonder de gebruiker zelf."""
    return con.execute(
        "SELECT DISTINCT g.id, g.gebruikersnaam, g.naam FROM gebruiker g "
        "LEFT JOIN recht r ON r.gebruiker_id=g.id LEFT JOIN orgaan o ON o.id=? "
        "WHERE g.actief=1 AND g.id<>? AND (g.is_appbeheerder=1 OR r.orgaan_id=o.id OR r.csb_id=o.csb_id) "
        "ORDER BY g.naam COLLATE NOCASE", (orgaan_id, behalve)).fetchall()


def laatste(con, document_id: int):
    return con.execute(
        "SELECT c.*, v.naam AS vrager, n.naam AS controleur, b.naam AS beoordelaar FROM document_controle c "
        "JOIN gebruiker v ON v.id=c.gevraagd_door LEFT JOIN gebruiker n ON n.id=c.controleur_id "
        "LEFT JOIN gebruiker b ON b.id=c.beoordeeld_door WHERE c.document_id=? ORDER BY c.id DESC LIMIT 1",
        (document_id,)).fetchone()


def geschiedenis(con, document_id: int) -> list:
    return con.execute(
        "SELECT c.*, v.naam AS vrager, n.naam AS controleur, b.naam AS beoordelaar FROM document_controle c "
        "JOIN gebruiker v ON v.id=c.gevraagd_door LEFT JOIN gebruiker n ON n.id=c.controleur_id "
        "LEFT JOIN gebruiker b ON b.id=c.beoordeeld_door WHERE c.document_id=? ORDER BY c.id DESC", (document_id,)).fetchall()


def standen(con, document_ids) -> dict:
    """{document_id: stand} voor een lijst documenten; documenten zonder verzoek ontbreken."""
    ids = [int(x) for x in document_ids]
    if not ids:
        return {}
    uit = {}
    for i in range(0, len(ids), 500):
        deel = ids[i:i + 500]
        for r in con.execute(
                f"SELECT document_id, status FROM document_controle WHERE id IN (SELECT MAX(id) FROM document_controle "
                f"WHERE document_id IN ({','.join('?' * len(deel))}) GROUP BY document_id)", deel):
            uit[r["document_id"]] = r["status"]
    return uit


def vraag(con, document_ids, gebruiker_id: int, controleur_id: int | None, toelichting: str = "") -> int:
    """Legt documenten ter controle voor. controleur_id None = iedere collega. Geeft het aantal terug."""
    toelichting = (toelichting or "").strip()[:1000]
    n = 0
    for did in document_ids:
        d = con.execute("SELECT d.id, d.periode_id, d.titel, p.orgaan_id FROM document d JOIN periode p ON p.id=d.periode_id "
                        "WHERE d.id=?", (int(did),)).fetchone()
        if d is None:
            continue
        if controleur_id is not None:
            if controleur_id == gebruiker_id:
                raise NakijkFout("Kies een collega: u kunt uw eigen verzoek niet nakijken.")
            if controleur_id not in {c["id"] for c in collega_s(con, d["orgaan_id"], gebruiker_id)}:
                raise NakijkFout("Deze collega heeft geen toegang tot dit orgaan.")
        oud = laatste(con, d["id"])
        if oud and oud["status"] == "open":
            con.execute("UPDATE document_controle SET status='ingetrokken', beoordeeld_op=? WHERE id=?", (db.nu(), oud["id"]))
        con.execute("INSERT INTO document_controle (document_id, gevraagd_door, gevraagd_op, controleur_id, toelichting, status) "
                    "VALUES (?,?,?,?,?, 'open')", (d["id"], gebruiker_id, db.nu(), controleur_id, toelichting))
        db.log(con, gebruiker_id, d["periode_id"], "document ter controle", {"document": d["titel"], "controleur": controleur_id})
        n += 1
    return n


def mag_beoordelen(con, c, gebruiker) -> bool:
    if c is None or c["status"] != "open" or c["gevraagd_door"] == gebruiker["id"]:
        return False
    if c["controleur_id"] is not None and c["controleur_id"] != gebruiker["id"]:
        return False
    d = con.execute("SELECT d.door, p.orgaan_id FROM document d JOIN periode p ON p.id=d.periode_id WHERE d.id=?",
                    (c["document_id"],)).fetchone()
    if d is None or d["door"] == gebruiker["id"]:
        return False
    return auth.mag(auth.rol_voor_orgaan(con, gebruiker, d["orgaan_id"]), "lezer")


def beoordeel(con, document_id: int, gebruiker, akkoord: bool, opmerking: str = "") -> None:
    c = laatste(con, document_id)
    if not mag_beoordelen(con, c, gebruiker):
        raise NakijkFout("U kunt dit document niet nakijken: het ligt niet bij u ter controle, of u hebt het zelf gemaakt "
                         "of voorgelegd.")
    opmerking = (opmerking or "").strip()[:2000]
    if not akkoord and not opmerking:
        raise NakijkFout("Schrijf bij een opmerking wat er moet veranderen.")
    con.execute("UPDATE document_controle SET status=?, opmerking=?, beoordeeld_door=?, beoordeeld_op=? WHERE id=?",
                ("akkoord" if akkoord else "opmerking", opmerking, gebruiker["id"], db.nu(), c["id"]))
    p = con.execute("SELECT periode_id, titel FROM document WHERE id=?", (document_id,)).fetchone()
    db.log(con, gebruiker["id"], p["periode_id"], "document nagekeken" if akkoord else "opmerking bij document",
           {"document": p["titel"], **({"opmerking": opmerking} if opmerking else {})})


def trek_in(con, document_id: int, gebruiker_id: int) -> None:
    c = laatste(con, document_id)
    if c is None or c["status"] != "open":
        raise NakijkFout("Er loopt geen verzoek om dit document na te kijken.")
    con.execute("UPDATE document_controle SET status='ingetrokken', beoordeeld_op=? WHERE id=?", (db.nu(), c["id"]))
    p = con.execute("SELECT periode_id, titel FROM document WHERE id=?", (document_id,)).fetchone()
    db.log(con, gebruiker_id, p["periode_id"], "verzoek om controle ingetrokken", {"document": p["titel"]})


def voor_mij(con, gebruiker) -> list:
    """Open verzoeken die deze gebruiker mag nakijken, oudste eerst."""
    rijen = con.execute(
        "SELECT c.*, d.titel, d.periode_id, d.door, v.naam AS vrager, o.naam AS orgaan FROM document_controle c "
        "JOIN document d ON d.id=c.document_id JOIN periode p ON p.id=d.periode_id JOIN orgaan o ON o.id=p.orgaan_id "
        "JOIN gebruiker v ON v.id=c.gevraagd_door WHERE c.status='open' AND c.id IN "
        "(SELECT MAX(id) FROM document_controle GROUP BY document_id) AND (c.controleur_id IS NULL OR c.controleur_id=?) "
        "ORDER BY c.gevraagd_op", (gebruiker["id"],)).fetchall()
    return [r for r in rijen if mag_beoordelen(con, r, gebruiker)]
