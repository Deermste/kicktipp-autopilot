"""Entschlüsselung der Brave-Cookies — mit selbst verschlüsselten Testdaten."""

import hashlib

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from kicktipp_autopilot.brave_session import _decrypt_all


def _encrypt(value: str, host: str, password: bytes, db_version: int = 24) -> bytes:
    key = hashlib.pbkdf2_hmac("sha1", password, b"saltysalt", 1, dklen=16)
    plain = value.encode()
    if db_version >= 24:
        plain = hashlib.sha256(host.encode()).digest() + plain
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plain) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).encryptor()
    return b"v11" + encryptor.update(padded) + encryptor.finalize()


def test_richtiges_passwort_liefert_klartext():
    rows = [
        (".kicktipp.de", "login", "/", _encrypt("abc123", ".kicktipp.de", b"geheim")),
        ("www.kicktipp.de", "SESSION", "/", _encrypt("xyz", "www.kicktipp.de", b"geheim")),
    ]
    cookies = _decrypt_all(rows, b"geheim", 24)
    assert [(c.name, c.value, c.domain) for c in cookies] == [
        ("login", "abc123", ".kicktipp.de"),
        ("SESSION", "xyz", "www.kicktipp.de"),
    ]


def test_falsches_passwort_wird_erkannt():
    rows = [(".kicktipp.de", "login", "/", _encrypt("abc123", ".kicktipp.de", b"geheim"))]
    assert _decrypt_all(rows, b"peanuts", 24) is None


def test_alte_datenbank_ohne_hostpraefix():
    rows = [(".kicktipp.de", "login", "/", _encrypt("abc", ".kicktipp.de", b"peanuts", 23))]
    assert _decrypt_all(rows, b"peanuts", 23)[0].value == "abc"
