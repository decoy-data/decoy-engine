"""Every starter a detector rule writes on a column of decimals compiles and runs."""

from __future__ import annotations

import dataclasses
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.detection.types import DetectorMatch, ModelRef
from decoy_engine.execution import run_pipeline
from decoy_engine.plan import compile_plan
from decoy_engine.profile import build_lazy_source, profile_source
from decoy_engine.profiling import scan_sources, starter_config
from decoy_engine.profiling._model_pass import ModelHit
from decoy_engine.profiling.recommendations import DETECTOR_DESCRIPTORS

ROWS = 60


def _luhn(body: str) -> int:
    total = 0
    for position, digit in enumerate(reversed([int(c) for c in body])):
        value = digit * 2 if position % 2 == 0 else digit
        total += value - 9 if value > 9 else value
    return int(body + str((10 - total % 10) % 10))


# Sixteen digits that pass the Luhn check, so the card detector finds them.
_VALUES = [_luhn(str(411111111000000 + 11 * i)) for i in range(ROWS)]
TYPES = [(22, 2), (38, 10)]


def _scan(tmp_path: Path, column: str, precision: int, scale: int) -> Any:
    array = pa.array([Decimal(v) for v in _VALUES], pa.decimal128(precision, scale))
    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({column: array}), path)
    return scan_sources({"t": {"type": "file", "format": "parquet", "path": str(path)}})


def _compile_and_run(config: dict[str, Any]) -> None:
    dumped = PipelineConfig.model_validate(config).model_dump()
    profile = profile_source(dumped, seed=1)
    compile_plan(dumped, profile, decoy_engine_version="test", sources=NO_SOURCES)
    sources = {n: build_lazy_source(n, spec) for n, spec in dumped["sources"].items()}
    out = run_pipeline(dumped, sources=sources, engine_version="test").outputs["t"]
    assert out.num_rows == ROWS


def _found(scan: Any, matches: list[DetectorMatch], hits: tuple[ModelHit, ...]) -> Any:
    table = scan.tables[0]
    fields = [dataclasses.replace(f, detector_matches=matches) for f in table.profile.fields]
    patched = dataclasses.replace(
        table,
        profile=dataclasses.replace(table.profile, fields=fields),
        model_hits={fields[0].name: hits} if hits else {},
    )
    return dataclasses.replace(scan, tables=(patched,))


@pytest.mark.parametrize("by", ["regex", "classifier"])
@pytest.mark.parametrize("hinted", [True, False], ids=["name_hint", "values_only"])
@pytest.mark.parametrize("precision, scale", TYPES)
@pytest.mark.parametrize("detector_id", sorted(DETECTOR_DESCRIPTORS))
def test_the_starter_of_each_detector_rule_compiles_and_runs(
    tmp_path: Path, detector_id: str, precision: int, scale: int, hinted: bool, by: str
) -> None:
    column = detector_id if hinted else "col"
    scan = _scan(tmp_path, column, precision, scale)
    matches = [DetectorMatch(detector_id=detector_id, match_rate=0.95)] if by == "regex" else []
    model = ModelRef("lgbm-v1", "0.1.0")
    hits = () if by == "regex" else (ModelHit("classifier", detector_id, model, "high", None),)
    started = starter_config(_found(scan, matches, hits))
    _compile_and_run(started.config)


@pytest.mark.parametrize("precision, scale", TYPES)
@pytest.mark.parametrize("by", ["regex", "classifier"])
def test_a_card_number_keeps_redact_and_says_which_rule_cannot_read_it(
    tmp_path: Path, by: str, precision: int, scale: int
) -> None:
    scan = _scan(tmp_path, "card_number", precision, scale)
    model = ModelRef("lgbm-v1", "0.1.0")
    if by == "classifier":
        scan = _found(scan, [], (ModelHit("classifier", "pan", model, "high", None),))
    started = starter_config(scan)
    assert started.config["tables"][0]["columns"][0] == {
        "name": "card_number",
        "strategy": "redact",
    }
    assert "fpe cannot read" in started.notes[("t", "card_number")]
    assert "stored as decimal numbers" in started.reasons[("t", "card_number")].short
