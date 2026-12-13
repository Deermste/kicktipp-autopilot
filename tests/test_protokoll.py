"""Tests für das Tipp-Protokoll.

Es soll festhalten, was zum Zeitpunkt der Abgabe feststand — Quoten,
Punkteregel, predicd-Vorhersage und eingetragener Tipp. Nach einer Vorschau
oder einer gescheiterten Abgabe darf nichts darin stehen.
"""

import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from kicktipp_autopilot import protokoll
from kicktipp_autopilot.config import Credentials, GroupConfig, resolve_league_ref
from kicktipp_autopilot.models import dedupe_predictions
from kicktipp_autopilot.runner import run_groups
from kicktipp_autopilot.sources.predicd import parse_slides
from kicktipp_autopilot.strategy import FAUSTREGEL, FAVORIT
from kicktipp_autopilot.targets.kicktipp_parse import parse_page

FIXTURES = Path(__file__).parent / "fixtures"
BL = resolve_league_ref("bundesliga")
ZUGANG = Credentials("a@b.de", "geheim", "")
BEIDE = (FAVORIT, FAUSTREGEL)


@pytest.fixture(scope="module")
def bl_seite():
    return parse_page((FIXTURES / "kicktipp_tippabgabe.html").read_text(encoding="utf-8"))


class _Quelle:
    def __init__(self) -> None:
        slides, _ = parse_slides((FIXTURES / "predicd_4331.html").read_text(encoding="utf-8"))
        self.fenster = dedupe_predictions(
            [replace(p, league="bundesliga") for s in slides for p in s]
        )

    def get_window(self, league):
        return self.fenster


class _FakeKicktipp:
    name = "fake"

    def __init__(self, page, verfaelschen: bool = False) -> None:
        self.page = page
        self.verfaelschen = verfaelschen
        self.gesendet: dict[str, tuple[int, int]] = {}

    def login(self) -> None:
        pass

    def load_page(self, group, matchday=None, require_fixtures=True):
        return self.page

    def submit(self, page, changes):
        self.gesendet.update(changes)
        gespeichert = {
            tip_id: ("0", "0") if self.verfaelschen else (str(h), str(g))
            for tip_id, (h, g) in changes.items()
        }
        return replace(page, existing_tips=gespeichert)


def _lauf(page, runs, submit=True, verfaelschen=False, ziel=None):
    return run_groups(
        credentials=ZUGANG, runs=runs, submit=submit,
        target=ziel or _FakeKicktipp(page, verfaelschen), source=_Quelle(),
    )


def _zeilen() -> list[dict]:
    pfad = protokoll.default_path()
    if not pfad.exists():
        return []
    return [json.loads(z) for z in pfad.read_text(encoding="utf-8").splitlines()]


class TestPunkteregel:
    def test_aus_der_tippabgabe(self, bl_seite) -> None:
        assert bl_seite.fixtures[0].points_rule == (3, 9, 9)
        assert all(f.points_rule for f in bl_seite.fixtures)

    def test_fehlt_bei_fester_wertung(self) -> None:
        page = parse_page(
            (FIXTURES / "kicktipp_cl_tippabgabe.html").read_text(encoding="utf-8")
        )
        assert all(f.points_rule is None for f in page.fixtures)


class TestAbgabe:
    def test_je_spiel_eine_zeile_mit_allem_was_feststand(self, bl_seite) -> None:
        _lauf(bl_seite, [GroupConfig("gruppe", [BL], strategies=BEIDE, overwrite=True)])
        zeilen = _zeilen()
        assert len(zeilen) == len(bl_seite.fixtures)

        erste = next(z for z in zeilen if z["spiel_id"] == bl_seite.fixtures[0].tip_id)
        assert erste["gruppe"] == "gruppe"
        assert erste["spieltag"] == "1. Spieltag"
        assert erste["spieltag_index"] == "1"
        assert erste["liga"] == "bundesliga"
        assert erste["quoten"] == [1.32, 6.5, 7.25]
        assert erste["quoten_fremd"] is False
        assert erste["punkteregel"] == [3, 9, 9]
        assert erste["strategie"] == ["favorit", "faustregel"]

    def test_tipp_ist_der_abgesendete_predicd_der_urspruengliche(self, bl_seite) -> None:
        ziel = _FakeKicktipp(bl_seite)
        _lauf(bl_seite, [GroupConfig("gruppe", [BL], strategies=BEIDE, overwrite=True)], ziel=ziel)
        zeilen = _zeilen()
        assert {z["spiel_id"]: tuple(z["tipp"]) for z in zeilen} == ziel.gesendet

        # Wo die Strategie eingegriffen hat, bleibt predicds Tipp daneben stehen.
        geaendert = [z for z in zeilen if z["grund"]]
        assert geaendert, "Die Testseite sollte mindestens eine Anpassung auslösen."
        assert all(z["predicd"] != z["tipp"] for z in geaendert)
        unveraendert = [z for z in zeilen if not z["grund"]]
        assert all(z["predicd"] == z["tipp"] for z in unveraendert)

    def test_mehrere_laeufe_haengen_an(self, bl_seite) -> None:
        run = [GroupConfig("gruppe", [BL], overwrite=True)]
        _lauf(bl_seite, run)
        _lauf(bl_seite, run)
        assert len(_zeilen()) == 2 * len(bl_seite.fixtures)

    def test_vorschau_protokolliert_nichts(self, bl_seite) -> None:
        _lauf(bl_seite, [GroupConfig("gruppe", [BL], overwrite=True)], submit=False)
        assert _zeilen() == []

    def test_gescheiterte_abgabe_protokolliert_nichts(self, bl_seite, monkeypatch) -> None:
        monkeypatch.setattr("kicktipp_autopilot.runner.time.sleep", lambda _: None)
        assert _lauf(bl_seite, [GroupConfig("gruppe", [BL], overwrite=True)], verfaelschen=True) == 1
        assert _zeilen() == []


class TestSchreiben:
    def test_schreibfehler_kostet_den_lauf_nicht(self, bl_seite, tmp_path, monkeypatch) -> None:
        # Ein Verzeichnis an der Stelle der Datei: Öffnen schlägt fehl.
        (tmp_path / "blockiert").mkdir()
        monkeypatch.setenv("KICKTIPP_PROTOKOLL", str(tmp_path / "blockiert"))
        assert _lauf(bl_seite, [GroupConfig("gruppe", [BL], overwrite=True)]) == 0

    def test_standardpfad_folgt_xdg(self, tmp_path, monkeypatch) -> None:
        monkeypatch.delenv("KICKTIPP_PROTOKOLL")
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
        assert protokoll.default_path() == tmp_path / "kicktipp-autopilot" / "tipps.jsonl"

    def test_ohne_xdg_unter_local_share(self, monkeypatch) -> None:
        monkeypatch.delenv("KICKTIPP_PROTOKOLL")
        monkeypatch.delenv("XDG_DATA_HOME", raising=False)
        assert protokoll.default_path() == (
            Path(os.path.expanduser("~")) / ".local/share/kicktipp-autopilot/tipps.jsonl"
        )
