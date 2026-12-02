"""Builders shared by the `statistical` stream tests (S3a-1 and S3a-2).

The oracle of every streamed case is the whole-table generator (`_generate_tables_from_config`).
A streamed case first asserts the core took the streamed route with no declines, then compares
the committed Parquet output with the oracle by schema and values.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _plan_entry
from decoy_engine.generation._streamed import GenerationResult, run_generation
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import plan_of
from tests.unit.generation.statistical._cf_support import fit

BATCHES = (1, 7, 500, 4096)


def write_fit(directory: Path, frame: pd.DataFrame, name: str = "snap.json", **kw: Any) -> str:
    """Fit `frame` (cell formats on) and write the snapshot; returns the path."""
    path = directory / name
    path.write_text(json.dumps(fit(frame, **kw)), encoding="utf-8")
    return str(path)


def stat(name: str, snap: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": "statistical",
        "snapshot_file": snap,
        "allow_real_categories": True,
        **extra,
    }


def parts(*tables: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    prepared = _plan_entry._prepare(plan_of(fx.config(list(tables))), "test")
    return prepared.config, prepared.run_kwargs()


def streamed(
    config: dict[str, Any], kwargs: dict[str, Any], out: Path, batch: int | None = None, **run: Any
) -> tuple[GenerationResult, dict[str, pa.Table]]:
    result = run_generation(
        config,
        batch_rows=batch,
        legacy_kwargs=kwargs,
        sink=ParquetTransactionalSink(out),
        **run,
    )
    assert result.mode == "streamed"
    assert result.reason == "eligible"
    assert result.declines == ()
    assert result.tables is None
    return result, {p.stem: pq.read_table(p) for p in sorted(out.glob("*.parquet"))}


def same(got: pa.Table, want: pa.Table) -> None:
    assert got.schema.names == want.schema.names
    assert [f.type for f in got.schema] == [f.type for f in want.schema]
    assert got.to_pylist() == want.to_pylist()
