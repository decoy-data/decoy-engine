"""An input of a run can say its format and fixed-width layout, as an output does."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from decoy_engine import records
from decoy_engine.records import RecordError, canonical_bytes
from tests.unit.records._helpers import PRODUCER, T0, evidence_corpus, make, raw_of

LAYOUT = {"columns": [{"name": "id", "start": 0, "width": 8}], "exact_record_width": True}


def _manifest(**claims: Any) -> dict[str, Any]:
    manifest = deepcopy(evidence_corpus("evidence-cli-local-1.json"))
    manifest["input_fingerprints"]["claims"].update(claims)
    return manifest


def test_an_input_keeps_its_format_and_layout() -> None:
    manifest = _manifest(format="fixed_width", layout=LAYOUT)
    env = make("evidence", manifest, labels={})
    assert env.payload["input_fingerprints"]["claims"]["format"] == "fixed_width"
    assert env.payload["input_fingerprints"]["claims"]["layout"] == LAYOUT
    assert canonical_bytes(env.payload) == canonical_bytes(manifest)
    decoded = records.decode(records.encode(env))
    assert isinstance(decoded, records.DecodedRecord)


def test_an_input_without_them_stores_neither() -> None:
    manifest = _manifest()
    env = make("evidence", manifest, labels={})
    stored = env.payload["input_fingerprints"]["claims"]
    assert "format" not in stored and "layout" not in stored
    assert canonical_bytes(env.payload) == canonical_bytes(manifest)


def test_an_input_format_is_a_closed_word() -> None:
    with pytest.raises(RecordError):
        make("evidence", _manifest(format="CANARY-7f3a"), labels={})


def test_the_scan_baseline_takes_no_format() -> None:
    manifest = _manifest()
    manifest["scan_baseline"] = {**manifest["input_fingerprints"]["claims"], "format": "csv"}
    with pytest.raises(RecordError):
        make("evidence", manifest, labels={})


def test_a_default_export_keeps_back_a_record_with_a_layout_that_is_not_structural() -> None:
    bad = {"columns": [{"name": "id", "start": 0, "width": 8, "note": "CANARY-7f3a"}]}
    env = make("evidence", _manifest(format="fixed_width", layout=bad), labels={})
    lines = records.export_lines([raw_of(env)], producer=PRODUCER, exported_at=T0)
    assert "CANARY-7f3a" not in b"".join(lines).decode("utf-8")
