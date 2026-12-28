"""A column recognised only by its values never gets a strategy that cuts, merges or blanks it.

All values are made up.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.detection.types import DetectorMatch, ModelRef
from decoy_engine.execution import run_pipeline
from decoy_engine.profiling import scan_sources, starter_config
from decoy_engine.profiling._model_pass import ModelHit
from decoy_engine.profiling._starter_config import StarterConfig, _classifier_suggestion
from decoy_engine.profiling._starter_inference import infer_starter_strategy
from decoy_engine.profiling.starter import NOTE_LEGEND, NoteKind

WHY = "only by its values"
ROWS = 200


def _scan(root: Path, tables: dict[str, dict[str, list[str]]]) -> Any:
    sources = {}
    for name, columns in tables.items():
        path = root / f"{name}.csv"
        pd.DataFrame(columns).to_csv(path, index=False)
        sources[name] = {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    return scan_sources(sources)


def _build(root: Path, column: str, values: list[str]) -> StarterConfig:
    return starter_config(_scan(root, {"t": {column: values}}))


def _entry(result: StarterConfig, table: str, column: str) -> dict[str, Any]:
    entry = next(t for t in result.config["tables"] if t["name"] == table)
    return next(c for c in entry["columns"] if c["name"] == column)


ZIP_LIKE = [f"{10000 + i:05d}" for i in range(ROWS)]
FEW_ZIP_LIKE = [f"{10000 + i % 30:05d}" for i in range(ROWS)]
SALARY = [str(30000 + 351 * i) for i in range(ROWS)]
NATIONAL_IDS = [f"123-45-{1000 + i}" for i in range(ROWS)]
PATIENT_IDS = [f"P{i:06d}" for i in range(ROWS)]
BATCH_CODES = [f"B{1001 + i}" for i in range(ROWS)]
ADDRESSES = [f"10.0.{i // 250}.{i % 250 + 1}" for i in range(ROWS)]
LINKS = [f"https://example.com/item/{i}" for i in range(ROWS)]


@pytest.mark.parametrize(
    ("column", "values"),
    [
        ("order_id", ZIP_LIKE),
        ("geo5", FEW_ZIP_LIKE),
        ("salary", SALARY),
        ("patient_id", PATIENT_IDS),
        ("batch", BATCH_CODES),
        ("host", ADDRESSES),
        ("page", LINKS),
        # Already `hash` for this match: the note must still say it was judged by values.
        ("member_ref", NATIONAL_IDS),
    ],
)
def test_values_alone_give_hash(tmp_path: Path, column: str, values: list[str]) -> None:
    result = _build(tmp_path, column, values)
    assert _entry(result, "t", column) == {"name": column, "strategy": "hash", "namespace": column}
    note = result.notes[("t", column)]
    assert WHY in note
    assert "run decoy init again" in note
    short = result.reasons[("t", column)]
    assert NoteKind.VALUES_ONLY in short.kinds
    assert NoteKind.VALUES_ONLY in NOTE_LEGEND


@pytest.mark.parametrize(
    ("column", "values", "strategy"),
    [
        ("zip", ZIP_LIKE, "geo_generalize"),
        ("postal_code", FEW_ZIP_LIKE, "geo_generalize"),
        ("customer_zip", ZIP_LIKE, "geo_generalize"),
        ("ip_address", ADDRESSES, "redact"),
        ("url", LINKS, "redact"),
    ],
)
def test_a_name_hint_keeps_the_detector_choice(
    tmp_path: Path, column: str, values: list[str], strategy: str
) -> None:
    result = _build(tmp_path, column, values)
    assert _entry(result, "t", column)["strategy"] == strategy
    assert WHY not in result.notes[("t", column)]


def test_a_whole_number_date_that_date_shift_cannot_read_is_hashed(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    pd.DataFrame({"stamp": [20210101 + i % 28 for i in range(ROWS)]}).to_parquet(path)
    source = {"type": "file", "format": "parquet", "path": str(path)}
    result = starter_config(scan_sources({"t": source}))
    assert _entry(result, "t", "stamp")["strategy"] == "hash"


def test_both_sides_of_a_join_match_after_the_run(tmp_path: Path) -> None:
    ids = [f"{20000 + i:05d}" for i in range(50)]
    refs = [ids[i % 50] for i in range(ROWS)]
    scan = _scan(tmp_path, {"customers": {"cust": ids}, "orders": {"cust": refs}})
    result = starter_config(scan)
    config = PipelineConfig.model_validate(result.config).model_dump()
    sources = {
        "customers": pa.table({"cust": ids}),
        "orders": pa.table({"cust": refs}),
    }
    out = run_pipeline(config, sources=sources, engine_version="test").outputs
    masked_ids = out["customers"].column("cust").to_pylist()
    masked_refs = out["orders"].column("cust").to_pylist()
    assert len(set(masked_ids)) == 50
    assert not set(masked_ids) & set(ids)
    assert masked_refs == [masked_ids[i % 50] for i in range(ROWS)]


def _stats(shape: ColumnShape, detector_id: str = "us_zip", **over: Any) -> SimpleNamespace:
    match = DetectorMatch(detector_id=detector_id, match_rate=1.0)
    stats = {
        "name": "c",
        "inferred_type": "string",
        "is_likely_unique": False,
        "detector_matches": [match],
        "shape": shape,
    }
    return SimpleNamespace(**{**stats, **over})


@pytest.mark.parametrize("shape", [ColumnShape.TEXT, ColumnShape.INTEGER, ColumnShape.UNKNOWN])
def test_a_shape_hash_can_read_is_hashed(shape: ColumnShape) -> None:
    assert infer_starter_strategy(_stats(shape)).strategy == "hash"


def test_a_shape_hash_cannot_read_keeps_the_masking_choice() -> None:
    got = infer_starter_strategy(_stats(ColumnShape.TIMESTAMP_NAIVE))
    assert got.strategy == "geo_generalize"
    assert WHY not in got.review


def test_a_column_stored_as_decimals_is_redacted_with_its_own_note() -> None:
    got = infer_starter_strategy(_stats(ColumnShape.FLOAT))
    assert (got.strategy, got.stored_decimal, got.values_only) == ("redact", True, False)
    assert "stored as decimal numbers" in got.review
    assert WHY not in got.review


def test_no_detector_match_stays_on_the_fallback() -> None:
    stats = _stats(ColumnShape.TEXT, detector_matches=[])
    assert infer_starter_strategy(stats).strategy == "redact"


def _hit(detector_id: str) -> ModelHit:
    return ModelHit("classifier", detector_id, ModelRef("m", "1"), "high", None)


@pytest.mark.parametrize("detector_id", ["icd10", "iso_date"])
def test_a_model_suggestion_without_a_name_hint_is_hashed(detector_id: str) -> None:
    stats = _stats(ColumnShape.TEXT, detector_matches=[])
    decided = _classifier_suggestion("t", stats, _hit(detector_id))
    assert decided is not None
    assert dict(decided.suggestion.entry) == {"name": "c", "strategy": "hash", "namespace": "c"}
    assert WHY in decided.lead


@pytest.mark.parametrize("name", ["c", "cvv"])
def test_a_security_code_is_always_removed(name: str) -> None:
    """The code may not be kept in any form, so a keyed token is no replacement for `redact`."""
    stats = _stats(ColumnShape.TEXT, detector_matches=[], name=name)
    decided = _classifier_suggestion("t", stats, _hit("cvv"))
    assert decided is not None
    assert decided.suggestion.strategy == "redact"
    assert "PCI DSS" in decided.lead
    assert WHY not in decided.lead


@pytest.mark.parametrize(
    "values",
    [
        # Below half of the values: the name decides, and unique whole numbers are no key here.
        [str(100 + i) if i < 45 else str(i - 35) for i in range(100)],
        # Another kind matches as often: the security code still decides.
        [f"a{i}@example.com" if i % 2 else str(100 + i) for i in range(ROWS)],
    ],
    ids=["few-match", "tie"],
)
def test_a_security_code_decides_before_every_other_rule(tmp_path: Path, values: list[str]) -> None:
    result = _build(tmp_path, "cvv", values)
    assert _entry(result, "t", "cvv")["strategy"] == "redact"
    assert "PCI DSS" in result.notes[("t", "cvv")]


def test_a_model_suggestion_with_a_name_hint_keeps_its_choice() -> None:
    stats = _stats(ColumnShape.TEXT, detector_matches=[], name="cvv")
    decided = _classifier_suggestion("t", stats, _hit("cvv"))
    assert decided is not None
    assert decided.suggestion.strategy == "redact"


def test_a_model_date_without_a_format_keeps_redact_on_a_hinted_name() -> None:
    stats = _stats(ColumnShape.TEXT, detector_matches=[], name="dob")
    decided = _classifier_suggestion("t", stats, _hit("iso_date"))
    assert decided is not None
    assert decided.suggestion.strategy == "redact"
    assert "no single complete date format" in decided.lead
