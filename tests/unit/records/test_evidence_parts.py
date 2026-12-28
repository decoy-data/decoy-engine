"""An input of a run can be a folder of parts: the list and its one fingerprint."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from decoy_engine import records
from decoy_engine.records import RecordError, payload_digest
from tests.unit.records._helpers import PRODUCER, T0, corpus, make, raw_of

_PARTS = "evidence-cli-evidence-v1-parts.json"


def _manifest() -> dict[str, Any]:
    return corpus(_PARTS)


def _entry(manifest: dict[str, Any]) -> dict[str, Any]:
    return manifest["input_fingerprints"]["claims"]


def _exported(manifest: dict[str, Any]) -> dict[str, Any]:
    raw = raw_of(make("evidence", manifest))
    lines = list(records.export_lines([raw], producer=PRODUCER, exported_at=T0))
    header, item = records.read_export(lines)
    assert header.withheld_records == ()  # type: ignore[union-attr]
    return _entry(item.record.raw["payload"])  # type: ignore[union-attr]


def test_the_sample_stores_and_reads_as_it_is_written() -> None:
    manifest = _manifest()
    env = make("evidence", manifest)
    assert env.payload == manifest
    got = records.decode(records.encode(env))
    assert isinstance(got, records.DecodedRecord)
    entry = got.view.input_fingerprints["claims"]  # type: ignore[attr-defined]
    assert entry.fingerprint_method == "parts" and entry.parts_pattern == "*.parquet"
    assert [p.name for p in entry.parts] == ["part-0.parquet", "part-1.parquet"]


def test_the_fingerprint_of_the_sample_covers_its_parts() -> None:
    entry = _entry(_manifest())
    assert entry["fingerprint"] == payload_digest(entry["parts"])
    assert entry["size_bytes"] == sum(p["size_bytes"] for p in entry["parts"])


def test_an_input_of_one_file_keeps_neither_key() -> None:
    manifest = corpus("evidence-cli-evidence-v1.json")
    stored = make("evidence", manifest).payload
    assert stored == manifest
    assert all(
        {"parts", "parts_pattern"}.isdisjoint(e) for e in stored["input_fingerprints"].values()
    )


def test_a_default_export_keeps_no_folder_of_a_part() -> None:
    manifest = _manifest()
    entry = _entry(manifest)
    entry["path"] = "/srv/data/claims"
    entry["parts"][0]["name"] = "/srv/data/claims/part-0.parquet"
    entry["parts"][1]["name"] = "s3://bucket/token/part-1.parquet"
    entry["parts_pattern"] = "/srv/data/*.parquet"
    got = _exported(manifest)
    assert got["path"] == "claims" and got["parts_pattern"] not in (entry["parts_pattern"], None)
    assert got["parts"][0]["name"] == "part-0.parquet"
    assert "bucket" not in str(got) and "srv" not in str(got)
    assert [p["fingerprint"] for p in got["parts"]] == [p["fingerprint"] for p in entry["parts"]]


def test_a_default_export_keeps_the_pattern() -> None:
    assert _exported(_manifest())["parts_pattern"] == "*.parquet"


_BAD: dict[str, tuple[str, Any]] = {
    "no name": ("name", None),
    "empty name": ("name", ""),
    "no fingerprint": ("fingerprint", None),
    "a bare hex fingerprint": ("fingerprint", "a" * 64),
    "no size": ("size_bytes", None),
    "a negative size": ("size_bytes", -1),
    "a key of its own": ("rows", 3),
}


@pytest.mark.parametrize("case", sorted(_BAD))
def test_a_part_that_is_not_one_is_refused(case: str) -> None:
    key, value = _BAD[case]
    manifest = copy.deepcopy(_manifest())
    _entry(manifest)["parts"][0][key] = value
    with pytest.raises(RecordError):
        make("evidence", manifest)


@pytest.mark.parametrize(
    "change",
    [
        {"parts": None},
        {"parts": []},
        {"parts_pattern": None},
        {"fingerprint_method": "full"},
        {"fingerprint_method": None},
        {"parts": None, "parts_pattern": None},
        {"parts": None, "fingerprint_method": "full"},
    ],
)
def test_an_entry_that_is_half_a_folder_is_not_written(change: dict[str, Any]) -> None:
    manifest = _manifest()
    entry = _entry(manifest)
    for key, value in change.items():
        if value is None and key != "fingerprint_method":
            del entry[key]
        else:
            entry[key] = value
    with pytest.raises(RecordError):
        make("evidence", manifest)


@pytest.mark.parametrize("key", ["parts", "parts_pattern"])
def test_a_null_key_is_not_written(key: str) -> None:
    folder, single = _manifest(), corpus("evidence-cli-evidence-v1.json")
    _entry(folder)[key] = None
    next(iter(single["input_fingerprints"].values()))[key] = None
    for manifest in (folder, single):
        with pytest.raises(RecordError):
            make("evidence", manifest)
