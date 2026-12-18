"""A caller table that is a small slice of a large memory-mapped array, for the caller-bound tests."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa

BACKING_ROWS = 4_000_000  # 32 MiB of int64


def mapped_slice(tmp_path: Path, column: str, values: list[int]) -> pa.Table:
    """A table of `values` that is the head of a memory-mapped array `BACKING_ROWS` long."""
    path = tmp_path / f"{column}.arrow"
    backing = pa.array([*values, *([0] * (BACKING_ROWS - len(values)))], pa.int64())
    schema = pa.schema([(column, pa.int64())])
    with pa.OSFile(str(path), "wb") as sink, pa.ipc.new_file(sink, schema) as writer:
        writer.write_table(pa.table({column: backing}))
    mapped = pa.ipc.open_file(pa.memory_map(str(path))).read_all()
    return mapped.slice(0, len(values))


def backing_bytes(table: pa.Table) -> int:
    """The largest physical buffer under `table`: the size of the mapping it slices."""
    return max(b.size for c in table.columns for ch in c.chunks for b in ch.buffers() if b)
