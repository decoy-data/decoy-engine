"""The committed K2 corpus must equal a fresh run of its generator against the live oracle."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

_VECTORS = Path(__file__).resolve().parents[2] / "decoy-engine-native" / "vectors"


def _generator():
    spec = importlib.util.spec_from_file_location(
        "generate_fpe_checksum_kat", _VECTORS / "generate_fpe_checksum_kat.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _committed() -> dict:
    return json.loads((_VECTORS / "fpe_checksum_kat.json").read_text(encoding="utf-8"))


def test_committed_corpus_equals_a_fresh_regeneration() -> None:
    committed = _committed()
    assert _generator().build_corpus(committed["provenance"]["engine_commit"]) == committed


def test_corpus_is_versioned_and_covers_every_scheme() -> None:
    committed = _committed()
    assert committed["format_version"] == 1
    assert set(committed["provenance"]) == {"generator", "engine_commit", "seed"}
    assert {g["scheme"] for g in committed["groups"]} == {
        "luhn",
        "npi",
        "ean13",
        "gtin",
        "isbn13",
        "vin",
    }
    assert all(len(g["rows"]) >= 50 for g in committed["groups"][:-1])
