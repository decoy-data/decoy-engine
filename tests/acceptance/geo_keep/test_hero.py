"""AT-K14: the proof manifest's hero keeps the state and replaces city and zip with Texas ones."""

from __future__ import annotations

import json
from pathlib import Path

from decoy_engine.generation.composite import load_locality_table

MANIFEST = Path(__file__).resolve().parents[3] / "docs" / "proof-manifest.json"


def _members() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    hero = json.loads(MANIFEST.read_text(encoding="utf-8"))["hero"]
    table = next(t for t in hero["tables"] if t["name"] == "members")
    return table["input"], table["output"]


def test_every_hero_member_keeps_texas_and_gets_a_texas_city_and_zip() -> None:
    source, output = _members()
    texas = {(c, z) for c, s, z in load_locality_table() if s == "TX"}
    assert len(output) == len(source) >= 3
    for before, after in zip(source, output, strict=True):
        assert after["state"] == before["state"] == "TX"
        assert (after["city"], after["zip"]) in texas
        assert after["city"] != "Austin"
        assert after["zip"] != before["zip"]


def test_the_hero_invariant_describes_the_kept_state() -> None:
    hero = json.loads(MANIFEST.read_text(encoding="utf-8"))["hero"]
    line = next(i for i in hero["invariants"] if "state" in i)
    assert "same state" in line
