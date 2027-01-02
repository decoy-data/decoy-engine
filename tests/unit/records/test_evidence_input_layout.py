"""An input of a run can say its format and fixed-width layout, as an output does."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from decoy_engine import records
from decoy_engine.records import RecordError, canonical_bytes
from tests.unit.records._helpers import PRODUCER, T0, evidence_corpus, make, raw_of, seal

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
    raw = raw_of(env)
    lines = list(records.export_lines([raw], producer=PRODUCER, exported_at=T0))
    header, *items = records.read_export(lines)
    assert items == [] and header.record_count == 0
    assert header.withheld_records == (raw["id"],)
    assert "CANARY-7f3a" not in b"".join(lines).decode("utf-8")


def test_a_default_export_carries_a_structural_layout() -> None:
    env = make("evidence", _manifest(format="fixed_width", layout=LAYOUT), labels={})
    lines = records.export_lines([raw_of(env)], producer=PRODUCER, exported_at=T0)
    header, item = records.read_export(lines)
    assert header.record_count == 1 and header.withheld_records == ()
    layout = item.record.raw["payload"]["input_fingerprints"]["claims"]["layout"]
    (column,) = layout["columns"]
    assert (column["name"], column["start"], column["width"]) == ("id", 0, 8)
    assert layout["exact_record_width"] is True


def _with_keys_of_a_later_writer() -> dict[str, Any]:
    """A stored record whose input entry holds a key this reader does not declare, which is what
    `format` and `layout` are to a reader from before them."""
    env = raw_of(make("evidence", _manifest(), labels={}))
    env["payload"] = deepcopy(env["payload"])
    env["payload"]["input_fingerprints"]["claims"]["later_key"] = "csv"
    return seal(env)


def test_a_reader_accepts_a_key_it_does_not_declare_and_keeps_it_raw() -> None:
    decoded = records.decode(canonical_bytes(_with_keys_of_a_later_writer()))
    assert isinstance(decoded, records.DecodedRecord)
    assert decoded.raw["payload"]["input_fingerprints"]["claims"]["later_key"] == "csv"
    assert not hasattr(decoded.view.input_fingerprints["claims"], "later_key")


def test_a_default_export_withholds_a_record_with_a_key_it_does_not_declare() -> None:
    raw = _with_keys_of_a_later_writer()
    lines = records.export_lines([raw], producer=PRODUCER, exported_at=T0)
    header, *items = records.read_export(lines)
    assert items == [] and header.withheld_records == (raw["id"],)


def test_a_writer_refuses_a_key_it_does_not_declare() -> None:
    with pytest.raises(RecordError):
        make("evidence", _manifest(later_key="csv"), labels={})


@pytest.mark.parametrize("setting", ["unset", True, False])
def test_a_default_export_keeps_the_exact_width_setting_as_written(setting: object) -> None:
    layout: dict[str, Any] = {"columns": [{"name": "id", "start": 0, "width": 8}]}
    if setting != "unset":
        layout["exact_record_width"] = setting
    env = make("evidence", _manifest(format="fixed_width", layout=layout), labels={})
    lines = records.export_lines([raw_of(env)], producer=PRODUCER, exported_at=T0)
    _header, item = records.read_export(lines)
    shown = item.record.raw["payload"]["input_fingerprints"]["claims"]["layout"]
    if setting == "unset":
        assert "exact_record_width" not in shown
    else:
        assert shown["exact_record_width"] is setting


@pytest.mark.parametrize("setting", ["unset", True, False])
def test_a_default_export_of_an_output_layout_states_the_width_setting(setting: object) -> None:
    """An output layout describes a file that was written: it always says true or false."""
    layout: dict[str, Any] = {"columns": [{"name": "id", "start": 0, "width": 8}]}
    if setting != "unset":
        layout["exact_record_width"] = setting
    manifest = _manifest()
    manifest["output_fingerprints"]["ledger"].update(format="fixed_width", layout=layout)
    env = make("evidence", manifest, labels={})
    lines = records.export_lines([raw_of(env)], producer=PRODUCER, exported_at=T0)
    _header, item = records.read_export(lines)
    shown = item.record.raw["payload"]["output_fingerprints"]["ledger"]["layout"]
    assert shown["exact_record_width"] is (False if setting == "unset" else setting)
