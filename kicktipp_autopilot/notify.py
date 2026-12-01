"""Desktop-Benachrichtigung am Ende eines Laufs (`--notify`).

Gedacht für den Start über den Menü-Eintrag: Dort gibt es kein Terminal, in
dem man die Zusammenfassung lesen könnte. Fehlt `notify-send` (etwa auf dem
Raspberry Pi), passiert einfach nichts.
"""

from __future__ import annotations

import logging
import shutil
import subprocess

log = logging.getLogger(__name__)

APP_NAME = "Kicktipp tippen"
ICON = "kicktipp-tippen"


def send(title: str, body: str = "", *, error: bool = False) -> None:
    binary = shutil.which("notify-send")
    if binary is None:
        return
    command = [binary, "--app-name", APP_NAME, "--icon", ICON]
    if error:
        command += ["--urgency", "critical"]
    command += [title, body]
    try:
        subprocess.run(command, check=False, timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("Benachrichtigung nicht gesendet: %s", exc)
