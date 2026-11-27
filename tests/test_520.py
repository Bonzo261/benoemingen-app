"""De 520 zoals Abacus en OSV2020 hem maken: Id = volgorde van verkiezing, koppelen op naam of korte code."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import eml, register  # noqa: E402
from tests.test_kern import BESTANDEN, TD, con, importeer, k, lees  # noqa: E402,F401

U520 = os.path.join(TD, "Uitslag_GR2026_Juinen.eml.xml")


def test_520_volgorde_is_geen_kandidaatnummer():
    u = eml.lees_520(open(U520, "rb").read())
    assert not u.oud_formaat and u.zetels == {1: 9, 2: 6, 3: 4, 4: 2, 5: 2}
    l1 = u.per_lijst[1]
    assert [g.volgorde for g in l1] == list(range(1, 10))
    # lijst 1: nr 9 is met voorkeurstemmen gekozen en staat dus niet op plaats 9 in de 520
    assert any(g.voorkeur for g in l1) and any(not g.voorkeur for g in l1)


def test_koppelen_bij_inlezen(con):  # noqa: F811
    pid, m = importeer(con)
    gekozen = {(r["nr"], r["positie"]) for r in con.execute(
        "SELECT l.nr, k.positie FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE k.periode_id=? AND k.gekozen=1", (pid,))}
    assert len(gekozen) == 23 and (1, 9) in gekozen
    assert not [x for x in m if "wijken af" in x[1]]
    # de rangschikking begint met de gekozenen in volgorde van verkiezing
    eerste = con.execute("SELECT k.positie FROM kandidaat k JOIN lijst l ON l.id=k.lijst_id WHERE l.nr=1 AND k.rang=1").fetchone()[0]
    u = eml.lees_520(open(U520, "rb").read())
    naam1 = u.per_lijst[1][0]
    assert register._naam(k(con, 1, eerste)) == naam1.naam


def test_onbekende_gekozene_geeft_fout(con, tmp_path):  # noqa: F811
    data = open(U520, encoding="utf-8").read().replace("<xnl:LastName>Teeuwsen</xnl:LastName>",
                                                       "<xnl:LastName>Bestaatniet</xnl:LastName>")
    bestanden = lees(*BESTANDEN[:-1]) + [("Uitslag.eml.xml", data.encode())]
    inv, _, gelezen = register.lees_bestanden(bestanden)
    with pytest.raises(register.RegisterFout, match="Bestaatniet"):
        register.importeer(con, 1, inv, gelezen, 1)


def test_oud_testformaat_wordt_nog_gelezen():
    oud = ('<EML xmlns="urn:oasis:names:tc:evs:schema:eml" xmlns:kr="http://www.kiesraad.nl/extensions" Id="520"><Result><Election>'
           '<ElectionIdentifier Id="X"><ElectionCategory>GR</ElectionCategory></ElectionIdentifier><Contest>'
           '<Selection><AffiliationIdentifier Id="1"/><Elected>yes</Elected></Selection>'
           '<Selection><Candidate><CandidateIdentifier Id="3"/></Candidate><Ranking>1</Ranking><Elected>yes</Elected></Selection>'
           '<Selection><Candidate><CandidateIdentifier Id="1"/></Candidate><Ranking>2</Ranking><Elected>no</Elected></Selection>'
           '</Contest></Election></Result></EML>').encode()
    u = eml.lees_520(oud)
    assert u.oud_formaat and u.gekozen == [(1, 3)] and u.rangschikking == {(1, 3): 1, (1, 1): 2}


def test_drempel_strikt_groter():
    from fractions import Fraction
    from app.rangschikking import rangschik
    volgorde, _ = rangschik([1, 2, 3], {1: 5, 2: 10, 3: 11}, Fraction(10))
    assert volgorde == [3, 1, 2]  # 10 stemmen is niet groter dan de drempel van 10


def test_waarschuwing_bij_verkeerd_ingelezen_periode(con):  # noqa: F811
    pid, _ = importeer(con)
    assert register.controleer_opgeslagen_520(con, pid) == []
    # zoals de oude app: kandidaat 10 ten onrechte als gekozen gemarkeerd
    con.execute("UPDATE kandidaat SET gekozen=1 WHERE lijst_id=(SELECT id FROM lijst WHERE nr=1 AND periode_id=?) AND positie=10", (pid,))
    m = register.controleer_opgeslagen_520(con, pid)
    assert m and "lijst 1 nr 10" in m[0]
