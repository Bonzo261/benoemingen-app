"""Tweestapsverificatie: TOTP volgens RFC 6238 en herstelcodes."""
import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import auth  # noqa: E402

RFC = base64.b32encode(b"12345678901234567890").decode()  # testsleutel uit RFC 6238 (SHA-1)


def test_rfc6238_testwaarden():
    # RFC 6238 bijlage B, laatste zes cijfers van de acht
    for t, code in ((59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")):
        assert auth.totp(RFC, t // 30) == code


def test_speling_en_geen_hergebruik():
    nu = 1234567890
    assert auth.controleer_totp(RFC, "005924", 0, nu) == nu // 30
    assert auth.controleer_totp(RFC, auth.totp(RFC, nu // 30 - 1), 0, nu) == nu // 30 - 1   # vorige code
    assert auth.controleer_totp(RFC, auth.totp(RFC, nu // 30 - 2), 0, nu) is None           # te oud
    assert auth.controleer_totp(RFC, "005924", nu // 30, nu) is None                        # al gebruikt
    assert auth.controleer_totp(RFC, "005 924", 0, nu) == nu // 30                          # spaties mogen
    assert auth.controleer_totp("", "005924", 0, nu) is None


def test_herstelcodes_eenmalig():
    codes, opgeslagen = auth.nieuwe_herstelcodes()
    assert len(codes) == 10 and len(set(codes)) == 10 and codes[0] not in opgeslagen
    rest = auth.gebruik_herstelcode(opgeslagen, codes[3].upper().replace("-", " "))
    assert rest is not None and auth.aantal_herstelcodes(rest) == 9
    assert auth.gebruik_herstelcode(rest, codes[3]) is None


def test_qr_en_uri():
    uri = auth.totp_uri(RFC, "griffie")
    assert uri.startswith("otpauth://totp/Zetelwacht:griffie?secret=") and "issuer=Zetelwacht" in uri
    assert auth.qr_data_uri(uri).startswith("data:image/svg+xml")
