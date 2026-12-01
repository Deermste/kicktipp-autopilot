"""Die Kicktipp-Anmeldung aus Brave übernehmen (`--brave-session`).

Seit Ende November 2026 steht im Kicktipp-Login eine Cloudflare-Turnstile-
Prüfung, die automatisierte Anmeldungen abweist — auch einen per Chromedriver
gesteuerten Browser, selbst wenn ein Mensch klickt. Deshalb meldest du dich
ganz normal in Brave an, und der Autopilot übernimmt diese Sitzung.

Kicktipp setzt beim Anmelden ein dauerhaftes `login`-Cookie (rund sechs
Monate gültig); solange es lebt, reicht dieses eine Anmelden in Brave.

Gelesen werden ausschließlich Cookies von kicktipp.de. Brave speichert sie
verschlüsselt (Chromium „os_crypt“ unter Linux):

    v11: AES-128-CBC, Schlüssel = PBKDF2-SHA1(Passwort aus dem Schlüsselbund,
         Salz "saltysalt", 1 Runde, 16 Byte), IV = 16 Leerzeichen
    v10: dasselbe mit dem festen Passwort "peanuts"
    ab DB-Version 24 steht vor dem Wert SHA-256(host_key) (32 Byte)

Das Schlüsselbund-Passwort wird nur im Speicher verwendet, nie gespeichert.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .errors import SubmissionError

BRAVE_ROOT = Path.home() / ".config" / "BraveSoftware"
# Reihenfolge = Vorrang, falls mehrere Installationen eine Anmeldung haben.
BRAVE_VARIANTS = ("Brave-Origin", "Brave-Browser", "Brave-Browser-Beta", "Brave-Browser-Nightly")
KEYRING_APPLICATIONS = ("brave-origin", "brave_origin", "brave")

_SALT = b"saltysalt"
_IV = b" " * 16


@dataclass(frozen=True)
class SessionCookie:
    domain: str
    name: str
    value: str
    path: str


def kicktipp_cookies() -> list[SessionCookie]:
    """Die Kicktipp-Cookies des Brave-Profils, in dem du angemeldet bist."""
    database = _find_profile()
    rows, db_version = _read_rows(database)

    passwords = _keyring_passwords()
    for password in passwords + [b"peanuts"]:
        cookies = _decrypt_all(rows, password, db_version)
        if cookies is not None:
            return cookies

    if not passwords:
        raise SubmissionError(
            "Den Brave-Schlüssel im Schlüsselbund nicht gefunden — ist der "
            "Schlüsselbund entsperrt?"
        )
    raise SubmissionError("Die Kicktipp-Cookies aus Brave ließen sich nicht entschlüsseln.")


# ── Profil finden ───────────────────────────────────────────────────────


def _find_profile() -> Path:
    """Die Cookie-Datenbank mit Kicktipp-`login`-Cookie, die zuletzt geändert wurde."""
    candidates: list[Path] = []
    for variant in BRAVE_VARIANTS:
        base = BRAVE_ROOT / variant
        if not base.is_dir():
            continue
        for profile in sorted(base.iterdir()):
            database = profile / "Cookies"
            if database.is_file() and _has_login_cookie(database):
                candidates.append(database)

    if not candidates:
        raise SubmissionError(
            "Keine Kicktipp-Anmeldung in Brave gefunden — bitte in Brave auf "
            "kicktipp.de anmelden und danach erneut starten."
        )
    return max(candidates, key=lambda path: path.stat().st_mtime)


def _has_login_cookie(database: Path) -> bool:
    try:
        rows, _ = _read_rows(database)
    except sqlite3.Error:
        return False
    return any(name == "login" for _, name, _, _ in rows)


def _read_rows(database: Path) -> tuple[list[tuple[str, str, str, bytes]], int]:
    """Kicktipp-Zeilen aus einer Kopie lesen — Brave hält das Original offen."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "Cookies"
        shutil.copy2(database, copy)
        for suffix in ("-wal", "-journal"):
            side = database.with_name(database.name + suffix)
            if side.exists():
                shutil.copy2(side, copy.with_name(copy.name + suffix))

        connection = sqlite3.connect(f"file:{copy}?mode=ro", uri=True)
        try:
            version = int(
                connection.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()[0]
            )
            rows = connection.execute(
                "SELECT host_key, name, path, encrypted_value FROM cookies "
                "WHERE host_key = 'kicktipp.de' OR host_key LIKE '%.kicktipp.de'"
            ).fetchall()
        finally:
            connection.close()
    return rows, version


# ── Entschlüsseln ───────────────────────────────────────────────────────


def _keyring_passwords() -> list[bytes]:
    """Kandidaten für das „Brave Safe Storage“-Passwort aus dem Schlüsselbund."""
    import secretstorage

    found: list[bytes] = []
    try:
        bus = secretstorage.dbus_init()
        collection = secretstorage.get_default_collection(bus)
        if collection.is_locked():
            collection.unlock()
        for application in KEYRING_APPLICATIONS:
            for item in collection.search_items({"application": application}):
                secret = item.get_secret()
                if secret not in found:
                    found.append(secret)
    except secretstorage.exceptions.SecretStorageException as exc:
        raise SubmissionError(f"Schlüsselbund nicht erreichbar: {exc}") from exc
    return found


def _decrypt_all(
    rows: list[tuple[str, str, str, bytes]], password: bytes, db_version: int
) -> list[SessionCookie] | None:
    """Alle Zeilen mit einem Passwort entschlüsseln; None, wenn es nicht passt."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    key = hashlib.pbkdf2_hmac("sha1", password, _SALT, 1, dklen=16)
    cookies: list[SessionCookie] = []
    for host, name, path, blob in rows:
        if blob[:3] not in (b"v10", b"v11"):
            return None
        decryptor = Cipher(algorithms.AES(key), modes.CBC(_IV)).decryptor()
        plain = decryptor.update(blob[3:]) + decryptor.finalize()

        padding = plain[-1] if plain else 0
        if not 1 <= padding <= 16 or plain[-padding:] != bytes([padding]) * padding:
            return None
        plain = plain[:-padding]

        if db_version >= 24:
            if plain[:32] != hashlib.sha256(host.encode()).digest():
                return None
            plain = plain[32:]
        try:
            value = plain.decode()
        except UnicodeDecodeError:
            return None
        cookies.append(SessionCookie(domain=host, name=name, value=value, path=path))
    return cookies
