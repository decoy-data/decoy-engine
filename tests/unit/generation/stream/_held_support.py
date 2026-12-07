"""Shared helpers for the GEN-PER-COLUMN S2a tests (test-side only)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _streamed
from decoy_engine.generation._streamed import GenerationResult, run_generation
from decoy_engine.generation.synthesize import _generate_tables_from_config
from tests.unit.generation.test_declared_types_routes import parts

SEQ = {"name": "id", "type": "sequence", "start": 1}
GROUP = {"name": "g", "type": "categorical", "categories": ["x", "y"]}
CONSTANT = {"name": "k", "type": "constant", "value": 7}
POOLED = {"name": "who", "type": "faker", "faker_type": "first_name"}
FORMULA = {"name": "h", "type": "formula", "formula": "1"}
DERIVED = {"name": "d", "type": "derived", "expression": "id * 2"}


@contextmanager
def legacy_calls(mp: pytest.MonkeyPatch) -> Iterator[list[int]]:
    """Count the runs that fall back to the whole-table route."""
    calls: list[int] = []
    real = _streamed._run_legacy

    def spy(*args: Any, **kwargs: Any) -> GenerationResult:
        calls.append(1)
        return real(*args, **kwargs)

    mp.setattr(_streamed, "_run_legacy", spy)
    yield calls


def run(
    config: dict[str, Any],
    *,
    sink_dir: Path | None = None,
    batch_rows: int = 7,
    **kwargs: Any,
) -> tuple[GenerationResult, dict[str, pa.Table]]:
    """One run, and its tables: from the result, or read back from the sink when it streamed."""
    prepared, legacy = parts(config)
    sink = ParquetTransactionalSink(sink_dir) if sink_dir is not None else None
    result = run_generation(
        prepared, batch_rows=batch_rows, legacy_kwargs=legacy, sink=sink, **kwargs
    )
    if result.tables is not None:
        return result, result.tables
    assert sink_dir is not None
    return result, {n: pq.read_table(sink_dir / f"{n}.parquet") for n in result.row_counts}


def oracle(config: dict[str, Any]) -> dict[str, pa.Table]:
    """The whole-table route on the same head: the diagnostic oracle."""
    prepared, legacy = parts(config)
    return _generate_tables_from_config(prepared, **legacy)


def cells(table: pa.Table) -> dict[str, list[Any]]:
    return {n: table.column(n).to_pylist() for n in table.column_names}


def shape(table: pa.Table) -> list[tuple[str, pa.DataType]]:
    return [(f.name, f.type) for f in table.schema]
