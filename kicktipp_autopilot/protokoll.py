"""Tipp-Protokoll — was zum Zeitpunkt der Abgabe feststand.

Wozu: Ob eine Strategie etwas taugt, lässt sich im Nachhinein nicht sauber
nachrechnen. Kicktipp zeigt bei gespielten Partien Quoten aus dem laufenden
Spiel (Dortmund 1,01 gegen Paderborn), und predicd korrigiert seine
Vorhersagen bis kurz vor Anpfiff. Beides verfälscht jeden Rückblick. Deshalb
wird bei jeder Abgabe festgehalten, was der Bot gesehen und eingetragen hat.

Eine Zeile JSON je Spiel und Abgabe, angehängt an
``$XDG_DATA_HOME/kicktipp-autopilot/tipps.jsonl`` (Standard
``~/.local/share/…``); ``KICKTIPP_PROTOKOLL`` setzt einen anderen Pfad.
Protokolliert wird nur, was abgesendet *und* gegengelesen ist — keine
Vorschau. Weil jeder Lauf überschreiben kann, zählt je Spiel die letzte
Zeile vor dem Anpfiff.

Ein Schreibfehler hier kostet nie den Tipp: Er wird gemeldet, mehr nicht.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

from .models import Fixture, Prediction
from .strategy import Tip

log = logging.getLogger(__name__)

#  Erhöhen, sobald sich die Bedeutung eines Feldes ändert.
FORMAT_VERSION = 1


def default_path() -> Path:
    override = os.environ.get("KICKTIPP_PROTOKOLL")
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "kicktipp-autopilot" / "tipps.jsonl"


def record(
    *,
    group: str,
    matchday_title: str,
    matchday_index: str | None,
    fixture: Fixture,
    prediction: Prediction,
    tip: Tip,
    odds: tuple[float, float, float] | None,
    strategies: tuple[str, ...],
    when: datetime | None = None,
) -> dict:
    """Eine Protokollzeile für ein abgegebenes Spiel."""
    return {
        "version": FORMAT_VERSION,
        "zeit": (when or datetime.now().astimezone()).isoformat(timespec="seconds"),
        "gruppe": group,
        "spieltag": matchday_title,
        "spieltag_index": matchday_index,
        "liga": prediction.league,
        "spiel_id": fixture.tip_id,
        "heim": fixture.home_team,
        "gast": fixture.away_team,
        "anstoss": fixture.kickoff,
        "quoten": list(odds) if odds else None,
        #  True, wenn die Quoten nicht auf dieser Seite standen, sondern aus
        #  einer anderen Gruppe desselben Laufs übernommen wurden
        "quoten_fremd": odds is not None and fixture.odds is None,
        "punkteregel": list(fixture.points_rule) if fixture.points_rule else None,
        "predicd": [prediction.home_score, prediction.away_score],
        "tipp": [tip.home_score, tip.away_score],
        "grund": tip.reason,
        "strategie": list(strategies),
    }


def append(records: list[dict], path: Path | None = None) -> Path | None:
    """Hängt die Zeilen an das Protokoll an. Gibt den Pfad zurück, bei
    einem Fehler None (der Lauf geht trotzdem weiter)."""
    if not records:
        return None
    path = path or default_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            for entry in records:
                handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as error:
        log.warning("Tipp-Protokoll %s nicht geschrieben: %s", path, error)
        return None
    return path
