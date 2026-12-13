"""Gemeinsame Vorkehrungen für alle Tests."""

import pytest


@pytest.fixture(autouse=True)
def _protokoll_im_testordner(tmp_path, monkeypatch):
    """Kein Test darf ins echte Tipp-Protokoll unter ~/.local/share schreiben."""
    monkeypatch.setenv("KICKTIPP_PROTOKOLL", str(tmp_path / "tipps.jsonl"))
