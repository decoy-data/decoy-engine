"""A strategy entry of an evidence record may say whether its rule has a condition."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

import pytest

from decoy_engine import records
from decoy_engine.records import RecordError, canonical_bytes
from tests.unit.records._helpers import PRODUCER, evidence_corpus, make, raw_of, seal

OLD = "evidence-cli-local-1.json"
NOW = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)


def _manifest(**entry: object) -> dict[str, Any]:
    manifest = deepcopy(evidence_corpus(OLD))
    manifest["strategies"] = [{"table": "claims", "column": "ssn", "strategy": "redact", **entry}]
    return manifest


def _exported(raw: dict[str, Any]) -> dict[str, Any]:
    lines = b"".join(records.export_lines([raw], producer=PRODUCER, exported_at=NOW))
    items = list(records.read_export(lines.splitlines(keepends=True)))
    payload: dict[str, Any] = items[1].record.raw["payload"]
    return payload


@pytest.mark.parametrize("entry", [{"conditional": True}, {"conditional": False}, {}])
def test_the_entry_survives_build_encode_decode_and_export(entry: dict[str, bool]) -> None:
    manifest = _manifest(**entry)
    env = make("evidence", manifest, labels={})
    assert canonical_bytes(env.payload) == canonical_bytes(manifest)
    decoded = records.decode(records.encode(env))
    assert isinstance(decoded, records.DecodedRecord)
    assert decoded.raw["payload"]["strategies"] == manifest["strategies"]
    assert _exported(raw_of(env))["strategies"] == manifest["strategies"]


@pytest.mark.parametrize("bad", [None, "true", 1, 0])
def test_anything_but_a_bool_is_refused_on_write_and_on_read(bad: object) -> None:
    with pytest.raises(RecordError):
        make("evidence", _manifest(conditional=bad), labels={})
    raw = raw_of(make("evidence", _manifest(), labels={}))
    raw["payload"]["strategies"][0]["conditional"] = bad
    with pytest.raises(RecordError):
        records.decode(canonical_bytes(seal(raw)))


def test_a_record_without_the_key_keeps_its_bytes() -> None:
    manifest = evidence_corpus(OLD)
    assert all("conditional" not in s for s in manifest["strategies"])
    env = make("evidence", manifest, labels={})
    assert canonical_bytes(env.payload) == canonical_bytes(manifest)
    assert all("conditional" not in s for s in raw_of(env)["payload"]["strategies"])
    assert all("conditional" not in s for s in _exported(raw_of(env))["strategies"])
