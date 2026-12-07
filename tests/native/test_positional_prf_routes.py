"""A9 for codes 1 and 3 (NATIVE-THREADS-DEFAULT S2d): positional faker draws use the PRF.

Every route of the two moved sites (the oracle twin, the native sampler on the reference and on
the compiled kernel) must give the indices of the positional PRF at the row's full-table number.
The expected values come from `determinism.derive_positional_indices` (the S2a reference, pinned
by its known-answer file), never from the code under test, so these fail before the switch.
"""

from __future__ import annotations

import inspect
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine._opaque import OpaqueBox
from decoy_engine.determinism import derive_positional_indices
from decoy_engine.execution._strategies._faker_positional import (
    computed_mask_draw,
    positional_pool_indices,
)
from decoy_engine.execution.native._index_ext import reference_index_derivation
from decoy_engine.execution.native._operator_step import sample_faker_array_positional
from decoy_engine.execution.native.draw._computed_batch import computed_draw_array
from decoy_engine.generation.pool import ValuePool, computed_selection_namespace
from decoy_engine.generation.pool._computed_draw import parse_computed_draw
from decoy_engine.generation.pool._sampler import compiled_index_kernel

JOB = bytes.fromhex("0123456789abcdef")
MASK = bytes(range(32))
NS = "faker-nd/1:t/1:f"
FAKER = "mask.faker_nondeterministic"
COMPUTED = "mask.faker_computed_position"
TOTAL = 10_000
CHUNK = (4096, 6000)
ELEMENTS = [f"e{i}" for i in range(7)]


def _pool(n: int = 1000) -> ValuePool:
    return ValuePool(
        values=np.array([f"v{i}" for i in range(n)], dtype=object),
        provider="person_first_name",
        locale="default",
        config_hash="h",
        seed=b"s",
        size=n,
        build_time_ms=0.0,
        backend_type="faker",
        backend_version="0",
        distinct_count=n,
    )


def _prf(
    site: str, positions: np.ndarray[Any, Any], *, ns: str, size: int, root: bytes = JOB
) -> Any:
    return derive_positional_indices(
        root, ns, site=site, positions=positions.astype(np.uint64), pool_size=size
    )


def _kernels() -> list[Any]:
    found: list[Any] = [reference_index_derivation()]
    compiled = compiled_index_kernel()
    if compiled is not None:
        found.append(compiled)
    return found


# None is the dense chunk; the array is a `when:` subset, local to the chunk.
_GATES = [None, np.arange(0, CHUNK[1] - CHUNK[0], 3, dtype=np.uint64)]


def _positions(gate: Any) -> np.ndarray[Any, Any]:
    local = np.arange(CHUNK[1] - CHUNK[0], dtype=np.uint64) if gate is None else gate
    return np.uint64(CHUNK[0]) + local


@pytest.mark.parametrize("gate", _GATES, ids=["dense", "gated"])
@pytest.mark.parametrize("threads", [1, 2, 4, None])
def test_faker_routes_equal_the_prf_at_the_full_table_positions(
    gate: Any, threads: int | None
) -> None:
    pool, pos = _pool(), _positions(gate)
    want = pool.values[_prf(FAKER, pos, ns=NS, size=pool.size)].tolist()
    oracle = positional_pool_indices(
        len(pos),
        row_offset=CHUNK[0],
        job_seed=JOB,
        namespace=NS,
        pool_size=pool.size,
        gate_positions=gate,
        site=FAKER,
    )
    assert pool.values[oracle].tolist() == want
    for kernel in _kernels():
        got = sample_faker_array_positional(
            pa.array(["x"] * len(pos), pa.string()),
            pool=pool,
            row_offset=CHUNK[0],
            job_seed=JOB,
            namespace=NS,
            index_kernel=kernel,
            native_threads=threads,
            gate_positions=gate,
            site=FAKER,
        )
        assert got.to_pylist() == want


@pytest.mark.parametrize("gate", _GATES, ids=["dense", "gated"])
@pytest.mark.parametrize("threads", [1, 2, 4, None])
def test_computed_routes_equal_the_prf_at_the_full_table_positions(
    gate: Any, threads: int | None
) -> None:
    spec = parse_computed_draw("mask", "random_choice", {"elements": ELEMENTS})
    keyed = computed_selection_namespace(NS, spec.provider)
    pos = _positions(gate)
    want = [ELEMENTS[i] for i in _prf(COMPUTED, pos, ns=keyed, size=len(ELEMENTS))]
    oracle = computed_mask_draw(
        pd.Series(["x"] * len(pos), dtype=object),
        spec=spec,
        mode="positional",
        seed=JOB,
        namespace=NS,
        row_offset=CHUNK[0],
        gate_positions=gate,
    )
    assert oracle.to_pylist() == want
    for kernel in _kernels():
        got = computed_draw_array(
            pa.array(["x"] * len(pos), pa.string()),
            spec,
            deterministic=False,
            column_namespace=NS,
            selection_namespace=keyed,
            keys=OpaqueBox(MASK, JOB),
            row_offset=CHUNK[0],
            gate_positions=gate,
            index_kernel=kernel,
            hash_kernel=None,
            native_threads=threads,
        )
        assert got.to_pylist() == want


def test_a_chunk_reproduces_the_whole_table_draw() -> None:
    whole = _prf(FAKER, np.arange(TOTAL), ns=NS, size=1000)
    part = positional_pool_indices(
        CHUNK[1] - CHUNK[0],
        row_offset=CHUNK[0],
        job_seed=JOB,
        namespace=NS,
        pool_size=1000,
        site=FAKER,
    )
    assert part.tolist() == whole[CHUNK[0] : CHUNK[1]].tolist()


def test_the_site_root_and_namespace_each_change_nearly_every_index() -> None:
    pos = np.arange(5000)
    base = _prf(FAKER, pos, ns=NS, size=2**40)
    for other in (
        _prf(COMPUTED, pos, ns=NS, size=2**40),
        _prf(FAKER, pos, ns=NS, size=2**40, root=bytes(8)),
        _prf(FAKER, pos, ns=NS + "x", size=2**40),
    ):
        assert (base != other).mean() >= 0.99


def test_the_site_is_a_required_keyword_of_both_shared_draws() -> None:
    for fn in (positional_pool_indices, sample_faker_array_positional):
        param = inspect.signature(fn).parameters["site"]
        assert param.kind is inspect.Parameter.KEYWORD_ONLY
        assert param.default is inspect.Parameter.empty


def test_the_oracle_indices_are_uniform() -> None:
    # 10^6 draws into 100 buckets; the 0.001 critical value of chi-square(99) is 148.23.
    idx = positional_pool_indices(
        10**6, row_offset=0, job_seed=JOB, namespace=NS, pool_size=100, site=FAKER
    )
    counts = np.bincount(idx.astype(np.int64), minlength=100)
    chi2 = float(((counts - 10**4) ** 2 / 10**4).sum())
    assert chi2 < 148.23
