"""The compiled index wrapper hashes each distinct value once and gives the same indices."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native._index_ext import (
    _CompiledIndexKernel,
    reference_index_derivation,
)

KEY = bytes(range(32))


def _wrapper(calls: list[int]) -> _CompiledIndexKernel:
    reference = reference_index_derivation()

    def derive(values: pa.Array, **kwargs: Any) -> pa.Array:
        calls.append(len(values))
        kwargs.pop("native_threads", None)
        return reference.derive_index_batch(values, **kwargs)

    return _CompiledIndexKernel(derive, lambda *a, **k: pa.array([], pa.uint64()))


def _run(array: pa.Array | pa.ChunkedArray) -> tuple[pa.Array, list[int]]:
    calls: list[int] = []
    got = _wrapper(calls).derive_index_batch(array, mask_key=KEY, namespace="ns", pool_size=500)
    return got, calls


@pytest.mark.parametrize(
    "array",
    [
        pa.array([f"v{i % 7}" for i in range(3000)]),
        pa.array([f"v{i % 7}" for i in range(3000)], pa.large_string()),
        pa.array([i % 11 for i in range(3000)], pa.int64()),
        pa.chunked_array([pa.array([f"v{i % 5}" for i in range(2000)])] * 2),
    ],
    ids=["string", "large_string", "int64", "chunked"],
)
def test_repeats_are_hashed_once_and_match_the_plain_call(array: pa.Array) -> None:
    got, calls = _run(array)
    plain = reference_index_derivation().derive_index_batch(
        array.combine_chunks() if isinstance(array, pa.ChunkedArray) else array,
        mask_key=KEY,
        namespace="ns",
        pool_size=500,
    )
    assert got.equals(plain)
    assert calls and calls[0] < 20


@pytest.mark.parametrize(
    "array",
    [
        pa.array([f"v{i}" for i in range(3000)]),
        pa.array([f"v{i % 7}" for i in range(100)]),
    ],
    ids=["all-distinct", "short"],
)
def test_other_columns_take_the_plain_call(array: pa.Array) -> None:
    calls: list[int] = []
    wrapper = _wrapper(calls)
    wrapper.derive_index_batch(array, mask_key=KEY, namespace="ns", pool_size=500)
    assert calls == [len(array)]
