"""The key check reads a file in parts: its Arrow memory does not follow the file's rows.

PyArrow 25 turned pre-buffering on by default, which reads the asked columns of every row group
before the first batch, so these tests force that default on whatever PyArrow is installed. All
values are made up.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.profile import LazySource
from decoy_engine.profiling import key_facts
from decoy_engine.verification.postmask._stream_input import from_lazy, from_staged, key_batches

pytestmark = pytest.mark.serial  # measures the process's Arrow memory

GROUP = 50_000
SMALL, LARGE = 200_000, 1_600_000  # about 13 MB and 100 MB of keys
SLACK = 15_000_000


@pytest.fixture(autouse=True)
def _prebuffering_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    real = pq.ParquetFile.__init__

    def init(self: pq.ParquetFile, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("pre_buffer", True)
        real(self, *args, **kwargs)

    monkeypatch.setattr(pq.ParquetFile, "__init__", init)


def _keys(folder: Path, rows: int) -> Path:
    path = folder / f"keys{rows}.parquet"
    schema = pa.schema([("k", pa.string())])
    with pq.ParquetWriter(path, schema) as writer:
        for start in range(0, rows, GROUP):
            values = [hashlib.sha256(b"%d" % i).hexdigest() for i in range(start, start + GROUP)]
            writer.write_batch(pa.record_batch([pa.array(values)], schema=schema))
    return path


VIEWS = {
    "lazy": lambda path: from_lazy("t", LazySource(path)),
    "staged": lambda path: from_staged("t", lambda: os.open(path, os.O_RDONLY)),
}


def _watched(keys: Any, peaks: list[int]) -> Any:
    base, inner = pa.total_allocated_bytes(), keys.batches

    def batches() -> Any:
        for batch in inner():
            peaks.append(pa.total_allocated_bytes() - base)
            yield batch

    return type(keys)(keys.schema, batches, keys.bounded)


@pytest.mark.parametrize("view", list(VIEWS))
def test_the_key_check_does_not_hold_a_key_column_whole(view: str, tmp_path: Path) -> None:
    peak = {}
    for rows in (SMALL, LARGE):
        path = _keys(tmp_path, rows)
        peaks: list[int] = []
        parent, child = (_watched(key_batches(VIEWS[view](path), ["k"]), peaks) for _ in range(2))

        facts = key_facts(parent, [child], scratch=tmp_path, memory_limit="256MB")

        assert (facts.status, facts.parent_rows, facts.parent_duplicate_excess) == (
            "checked",
            rows,
            0,
        )
        assert facts.children[0].orphan_rows == 0
        peak[rows] = max(peaks)
    assert peak[LARGE] < peak[SMALL] + SLACK


def test_a_lazy_source_reads_one_part_at_a_time(tmp_path: Path) -> None:
    path = _keys(tmp_path, LARGE)
    base = pa.total_allocated_bytes()

    peak = max(pa.total_allocated_bytes() - base for _ in LazySource(path).iter_batches(GROUP))

    assert peak < SLACK
