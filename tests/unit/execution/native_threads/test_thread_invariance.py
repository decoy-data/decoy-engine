"""NTD-S1b A1: masked bytes do not depend on the thread count.

Plan: docs/plans/2026-11-22-native-threads-default.md, section 5 (S1b). The knee is gone and a
batch splits into one range per 16,384 non-null rows at most, so the row counts straddle that floor
(16,383 is one range, 16,385 is two) and the kernel is compared at counts that are below, on and
above the usable cores. The 26-thread case needs a host with that many cores (the Dell).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import run_pipeline
from tests.unit.execution import _auto_chunk_support as support

pytestmark = [
    pytest.mark.serial,
    pytest.mark.skipif(
        importlib.util.find_spec("decoy_engine_native") is None,
        reason="the native companion is not installed; the companion node covers this",
    ),
]

_KEY = bytes(range(32))
# Explicit counts, so the multi-range path runs whatever the host's core count is; a count above
# the cores is cut to the cores by the resolver and must give the same bytes.
_COUNTS = (1, 2, 4, 8, 13, 26, None)
_ROWS = (1, 16_383, 16_385)  # non-null values
_BIG_ROWS = 3_000_001
_BIG_COUNTS = (1, 8, None)


def _strings(non_null: int) -> pa.Array:
    """`non_null` strings with a null after every tenth value. The range split counts non-null
    rows, so the sizes below straddle the 16,384 floor on that count, not on the row count. The
    type is explicit: an all-null or one-null list would otherwise be typed `null`."""
    values: list[str | None] = []
    for i in range(non_null):
        values.append(f"user-{i % 9973}@x.example")
        if i % 10 == 9:
            values.append(None)
    return pa.array(values, type=pa.string())


def _ipc(table: pa.Table) -> bytes:
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table.combine_chunks())
    return sink.getvalue().to_pybytes()


@pytest.mark.parametrize("rows", [*_ROWS, _BIG_ROWS])
def test_kernels_are_byte_identical_at_every_count(rows: int) -> None:
    import decoy_engine_native._kernel as kernel

    array = _strings(rows)
    counts = _BIG_COUNTS if rows == _BIG_ROWS else _COUNTS
    hashed = []
    indexed = []
    for threads in counts:
        hashed.append(
            kernel.derive_batch(
                array, mask_key=_KEY, namespace="h", truncate=None, native_threads=threads
            )
        )
        indexed.append(
            kernel.derive_index_batch(
                array, mask_key=_KEY, namespace="i", pool_size=100003, native_threads=threads
            )
        )
    for out in hashed[1:]:
        assert out.equals(hashed[0])
    for out in indexed[1:]:
        assert out.equals(indexed[0])


def _cfg(tmp_path: Path, rows: int) -> tuple[dict[str, Any], pa.Table]:
    base = _strings(rows)
    rows = len(base)
    table = pa.table(
        {
            "a": base,
            "b": base,
            "f": pa.array([f"first{i % 31}" for i in range(rows)]),
            "c": pa.array([("x", "y", "z")[i % 3] for i in range(rows)]),
            "p": pa.array(range(rows), pa.int64()),
            "n": pa.array([f"{i % 100000:05d}" for i in range(rows)]),
        }
    )
    path = tmp_path / f"src{rows}.parquet"
    pq.write_table(table, path)
    columns = [
        support.hash_col("a"),
        support.hash_col("b", "other"),
        support.faker_col("f"),
        {
            "name": "c",
            "strategy": "categorical",
            "namespace": "ns_c",
            "deterministic": True,
            "provider_config": {"categories": ["a", "b", "c"]},
        },
        support.pass_col("p"),
        support.pass_col("n"),
    ]
    return support.make_cfg(columns, path=str(path)), table


@pytest.mark.parametrize("rows", [*_ROWS, _BIG_ROWS])
def test_run_pipeline_mask_is_byte_identical_at_every_count(tmp_path: Path, rows: int) -> None:
    cfg, table = _cfg(tmp_path, rows)
    counts = _BIG_COUNTS if rows == _BIG_ROWS else _COUNTS
    outputs = []
    for threads in counts:
        result = run_pipeline(
            cfg,
            sources={support.TABLE: table},
            engine_version="ntd-s1b",
            auto_chunk=False,
            native_threads=threads,
            key_provider=_provider(),
        )
        outputs.append(_ipc(result.outputs[support.TABLE]))
    assert all(out == outputs[0] for out in outputs[1:])


def _provider() -> Any:
    from decoy_engine.keyprovider import SecretKeyProvider

    return SecretKeyProvider(secret=_KEY, key_version="v1")
