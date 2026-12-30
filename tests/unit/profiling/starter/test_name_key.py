"""A column named like a key, with no detector match, is hashed so its join holds.

All values are made up.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import write_fixed_width
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.detection.types import DetectorMatch, ModelRef
from decoy_engine.execution import run_pipeline
from decoy_engine.profiling import DECIDED_BY, scan_sources, starter_config
from decoy_engine.profiling._model_pass import ModelHit
from decoy_engine.profiling._starter_config import StarterConfig, _decide_alone
from decoy_engine.profiling._starter_inference import infer_starter_strategy
from decoy_engine.profiling.starter import NOTE_LEGEND, NoteKind

SHORT = "key by its name, hash keeps equal values equal"
CUSTOMERS = 500
ORDERS = 5000


def _stats(name: str, shape: ColumnShape = ColumnShape.TEXT, **over: Any) -> SimpleNamespace:
    stats = {
        "name": name,
        "inferred_type": "string",
        "is_likely_unique": False,
        "detector_matches": [],
        "shape": shape,
    }
    return SimpleNamespace(**{**stats, **over})


def _match(detector_id: str, rate: float = 1.0) -> list[DetectorMatch]:
    return [DetectorMatch(detector_id=detector_id, match_rate=rate)]


_HASHED_SHAPES = (
    ColumnShape.TEXT,
    ColumnShape.INTEGER,
    ColumnShape.DECIMAL,
    ColumnShape.DECIMAL_WIDE,
)


@pytest.mark.parametrize("shape", _HASHED_SHAPES)
@pytest.mark.parametrize(
    "name", ["order_id", "OrderID", "api_key", "session_uuid", "row_guid", "id", "key"]
)
@pytest.mark.parametrize("unique", [False, True])
def test_a_key_name_is_hashed(name: str, shape: ColumnShape, unique: bool) -> None:
    got = infer_starter_strategy(_stats(name, shape, is_likely_unique=unique))
    assert (got.strategy, got.name_key) == ("hash", True)


@pytest.mark.parametrize("name", ["visits", "paid", "id_count", "order.id", "a/key", "monkey"])
def test_another_name_stays_redact(name: str) -> None:
    got = infer_starter_strategy(_stats(name))
    assert (got.strategy, got.name_key) == ("redact", False)


@pytest.mark.parametrize(
    "shape",
    [s for s in ColumnShape if s not in _HASHED_SHAPES],
)
def test_a_key_stored_as_another_type_stays_redact(shape: ColumnShape) -> None:
    assert infer_starter_strategy(_stats("order_id", shape)).strategy == "redact"


def test_unique_whole_numbers_keep_their_own_note() -> None:
    got = infer_starter_strategy(
        _stats("order_id", ColumnShape.TEXT, inferred_type="integer", is_likely_unique=True)
    )
    assert (got.strategy, got.name_key) == ("hash", False)


@pytest.mark.parametrize(
    ("name", "detector_id", "strategy"),
    [
        ("email_id", "email", "faker"),
        ("cvv_id", "cvv", "redact"),
        ("device_id", "device_id", "redact"),
    ],
)
def test_a_detected_kind_keeps_its_rule(name: str, detector_id: str, strategy: str) -> None:
    got = infer_starter_strategy(_stats(name, detector_matches=_match(detector_id)))
    assert (got.strategy, got.name_key) == (strategy, False)


def test_a_security_code_at_a_low_rate_stays_removed() -> None:
    got = infer_starter_strategy(_stats("cvv_id", detector_matches=_match("cvv", 0.1)))
    assert got.strategy == "redact"


def _hit(detector_id: str, band: str = "high") -> ModelHit:
    return ModelHit("classifier", detector_id, ModelRef("m", "1"), band, None)


def test_a_model_kind_with_no_starter_stays_redact() -> None:
    stats = _stats("member_id")
    decided = _decide_alone(
        "t", stats, infer_starter_strategy(stats), None, [_hit("health_plan_id")]
    )
    assert decided.suggestion.strategy == "redact"
    assert decided.suggestion.decided_by == "fallback"


def _scan(root: Path, tables: dict[str, dict[str, list[Any]]]) -> Any:
    root.mkdir(parents=True, exist_ok=True)
    sources = {}
    for name, columns in tables.items():
        path = root / f"{name}.csv"
        pd.DataFrame(columns).to_csv(path, index=False)
        sources[name] = {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    return scan_sources(sources)


def _build(root: Path, table: str, columns: dict[str, list[Any]]) -> StarterConfig:
    return starter_config(_scan(root, {table: columns}))


def test_the_note_names_the_rule(tmp_path: Path) -> None:
    refs = [f"A-{i % 40:05d}-x" for i in range(200)]
    result = _build(tmp_path, "t", {"order_id": refs})
    slot = ("t", "order_id")
    (suggestion,) = result.suggestions
    assert suggestion.decided_by == "name_key"
    assert "name_key" in DECIDED_BY
    assert dict(suggestion.entry) == {
        "name": "order_id",
        "strategy": "hash",
        "namespace": "order_id",
    }
    note = result.reasons[slot]
    assert note.kinds == (NoteKind.NAME_KEY, NoteKind.SCHEMA_FIT)
    assert note.short == f"{SHORT}; 64 characters"
    assert "The name of this column says it is a key" in result.notes[slot]
    assert NOTE_LEGEND[NoteKind.NAME_KEY] == (
        "key by its name: hash keeps equal values equal; a join needs the same namespace and type."
    )


def _masked(result: StarterConfig, table: str, frame: pd.DataFrame) -> pd.DataFrame:
    """Run one file's starter config on the file's own rows, read as text like a CSV."""
    config = PipelineConfig.model_validate(result.config).model_dump()
    source = pa.Table.from_pandas(frame.astype("string"), preserve_index=False)
    out = run_pipeline(config, sources={table: source}, engine_version="test").outputs[table]
    return out.to_pandas()


@pytest.mark.parametrize("form", ["{:06d}", "A-{:05d}-x"], ids=["digits", "text"])
@pytest.mark.parametrize("blank_every", [0, 10], ids=["all-ids", "one-in-ten-blank"])
def test_two_separate_inits_still_join(tmp_path: Path, form: str, blank_every: int) -> None:
    ids = [form.format(100000 + i) for i in range(CUSTOMERS)]
    refs = [ids[i % CUSTOMERS] for i in range(ORDERS)]
    if blank_every:
        refs = [None if i % blank_every == 3 else r for i, r in enumerate(refs)]
    customers = pd.DataFrame({"order_id": ids, "tier": ["a", "b"] * (CUSTOMERS // 2)})
    orders = pd.DataFrame({"order_id": refs, "visits": [1, 2] * (ORDERS // 2)})
    first = _build(tmp_path / "c", "customers", customers.to_dict("list"))
    second = _build(tmp_path / "o", "orders", orders.to_dict("list"))

    masked_ids = _masked(first, "customers", customers)["order_id"].tolist()
    masked_refs = _masked(second, "orders", orders)["order_id"]

    assert len(set(masked_ids)) == CUSTOMERS
    assert not set(masked_ids) & set(ids)
    assert masked_refs.isna().tolist() == [r is None for r in refs]
    by_id = dict(zip(ids, masked_ids, strict=True))
    found = [m for m, r in zip(masked_refs, refs, strict=True) if r is not None]
    assert found == [by_id[r] for r in refs if r is not None]
    assert len(found) == sum(r is not None for r in refs)
    assert set(_masked(second, "orders", orders)["visits"]) == {"REDACTED"}


@pytest.mark.parametrize("kind", ["float", "int", "str"])
def test_a_fixed_width_file_is_left_out(tmp_path: Path, kind: str) -> None:
    """The scan reads every fixed width column as text, so it does not know the stored type, and
    `hash` stops a run on a declared float."""
    values = {"float": [i + 0.5 for i in range(30)], "int": list(range(30))}.get(
        kind, [f"C{i:03d}" for i in range(30)]
    )
    layout = {"columns": [{"name": "order_id", "start": 0, "width": 8, "type": kind}]}
    path = tmp_path / "t.fwf"
    write_fixed_width(pd.DataFrame({"order_id": values}), layout, path)
    source = {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout}
    (suggestion,) = starter_config(scan_sources({"t": source})).suggestions
    assert suggestion.decided_by != "name_key"


@pytest.mark.parametrize("rate", [0.05, 0.45])
def test_any_detector_match_blocks_the_name_rule(rate: float) -> None:
    match = [DetectorMatch(detector_id="device_id", match_rate=rate, confidence="high")]
    got = infer_starter_strategy(_stats("device_id", detector_matches=match))
    assert (got.strategy, got.name_key) == ("redact", False)
    assert "too few values" in got.review
    assert "No PII detector fired" not in got.review


def test_a_weak_match_column_is_marked_for_review(tmp_path: Path) -> None:
    values = [f"ref {i % 7} x" for i in range(40)]
    scan = _scan(tmp_path, {"t": {"order_id": values}})
    (table,) = scan.tables
    fields = [
        dataclasses.replace(f, detector_matches=_match("email", 0.3)) for f in table.profile.fields
    ]
    patched = dataclasses.replace(table, profile=dataclasses.replace(table.profile, fields=fields))
    result = starter_config(dataclasses.replace(scan, tables=(patched,)))
    assert result.reasons[("t", "order_id")].short == ("redact for review; every value is REDACTED")


@pytest.mark.parametrize("band", ["high", "review"])
def test_a_model_kind_with_no_starter_keeps_redact_in_every_band(band: str) -> None:
    stats = _stats("member_id")
    decided = _decide_alone(
        "t", stats, infer_starter_strategy(stats), None, [_hit("health_plan_id", band)]
    )
    assert decided.suggestion.strategy == "redact"
    assert "A model suggested health_plan_id, a kind that has no starter" in decided.lead
    assert "did not flag" not in decided.lead


def test_a_review_band_kind_with_a_starter_does_not_block_the_name_rule() -> None:
    stats = _stats("member_id")
    decided = _decide_alone(
        "t", stats, infer_starter_strategy(stats), None, [_hit("ssn", "review")]
    )
    assert decided.suggestion.strategy == "hash"


@pytest.mark.parametrize(
    "target",
    [
        {
            "type": "file",
            "format": "fixed_width",
            "layout": {"columns": [{"name": "order_id", "start": 0, "width": 12, "type": "str"}]},
        }
    ],
    ids=["fixed-width"],
)
def test_a_target_that_cannot_hold_a_token_keeps_redact(
    tmp_path: Path, target: dict[str, Any]
) -> None:
    scan = _scan(tmp_path, {"t": {"order_id": [f"ref {i % 9} x" for i in range(40)]}})
    full = {**target, "path": str(tmp_path / "out.fwf")}
    (suggestion,) = starter_config(scan, targets={"t": full}).suggestions
    assert (suggestion.strategy, suggestion.decided_by) == ("redact", "fallback")


@pytest.mark.parametrize("band", ["high", "review"])
def test_a_model_hit_for_a_kind_that_must_be_removed_keeps_redact(band: str) -> None:
    stats = _stats("card_key")
    decided = _decide_alone("t", stats, infer_starter_strategy(stats), None, [_hit("cvv", band)])
    assert decided.suggestion.strategy == "redact"
    assert "No PII detector fired" not in decided.lead


def test_a_weak_hint_of_an_address_does_not_break_a_join() -> None:
    stats = _stats("host_id")
    decided = _decide_alone(
        "t", stats, infer_starter_strategy(stats), None, [_hit("ipv4", "review")]
    )
    assert decided.suggestion.strategy == "hash"


def test_a_unique_number_column_a_model_calls_a_security_code_keeps_redact() -> None:
    stats = _stats("card_no", inferred_type="integer", is_likely_unique=True)
    decided = _decide_alone(
        "t", stats, infer_starter_strategy(stats), None, [_hit("cvv", "review")]
    )
    assert decided.suggestion.strategy == "redact"
    assert "may not be kept" in decided.lead
