"""GEN-PER-COLUMN S2a (V-speed): a held column no longer pulls the pooled Faker columns off their stream.

Run explicitly (`pytest -m benchmark tests/perf/test_gpc_held_speed.py -s`), on the Mac node for the
record. It prints the seconds of the core run and of the whole-table route on the same plan, and
checks only that both write the same rows. No threshold blocks the slice.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from unittest import mock

import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _streamed
from tests.unit.generation.stream.test_route_digests import _one
from tests.unit.generation.test_declared_types_routes import parts

ROWS = int(os.environ.get("GPC_SPEED_ROWS", "10000000"))
FAKERS = ("first_name", "last_name", "city", "state", "country")
COLUMNS = [
    {"name": "id", "type": "sequence", "start": 1},
    *({"name": f"f{i}", "type": "faker", "faker_type": t} for i, t in enumerate(FAKERS)),
    {"name": "d", "type": "derived", "expression": "id * 2"},
]


def _timed(tmp: Path, *, force_legacy: bool) -> tuple[float, int]:
    prepared, kwargs = parts(_one(COLUMNS, ROWS))
    out = tmp / ("legacy" if force_legacy else "core")
    start = time.perf_counter()
    with mock.patch.object(_streamed, "plan_needs_legacy", return_value=force_legacy):
        result = _streamed.run_generation(
            prepared, legacy_kwargs=kwargs, sink=ParquetTransactionalSink(out)
        )
    seconds = time.perf_counter() - start
    if result.tables is not None:
        return seconds, result.tables["t"].num_rows
    return seconds, pq.read_metadata(out / "t.parquet").num_rows


@pytest.mark.benchmark
def test_held_column_speed_record(tmp_path: Path) -> None:
    core, core_rows = _timed(tmp_path, force_legacy=False)
    legacy, legacy_rows = _timed(tmp_path, force_legacy=True)
    print(f"gpc-s2a {ROWS} rows: core {core:.1f}s, whole-table {legacy:.1f}s")
    assert core_rows == legacy_rows == ROWS
