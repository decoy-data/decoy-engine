"""A9 for codes 1, 2 and 3 (NATIVE-THREADS-DEFAULT S2d, S2e): positional draws use the PRF.

Every route of the two moved sites (the oracle twin, the native sampler on the reference and on
the compiled kernel) must give the indices of the positional PRF at the row's full-table number.
The expected values come from `determinism.derive_positional_indices` (the S2a reference, pinned
by its known-answer file), never from the code under test, so these fail before the switch.
"""

from __future__ import annotations

import bisect
import inspect
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pytest

from decoy_engine._opaque import OpaqueBox
from decoy_engine.determinism import derive_positional_indices
from decoy_engine.execution._strategies._categorical import (
    _WEIGHTED_CDF_RES,
    CategoricalStrategyHandler,
    _build_cdf,
)
from decoy_engine.execution._strategies._faker_positional import (
    computed_mask_draw,
    positional_pool_indices,
)
from decoy_engine.execution.native._categorical_ext import native_categorical_positional
from decoy_engine.execution.native._index_ext import reference_index_derivation
from decoy_engine.execution.native.draw._computed_batch import computed_draw_array
from decoy_engine.execution.native.draw._faker_array import sample_faker_array_positional
from decoy_engine.generation.pool import ValuePool, computed_selection_namespace
from decoy_engine.generation.pool._computed_draw import parse_computed_draw
from decoy_engine.generation.pool._sampler import compiled_index_kernel
from decoy_engine.plan._types import ColumnSeed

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


# --------------------------------------------------------------------------
# A9 for code 2 (NATIVE-THREADS-DEFAULT S2e): positional categorical picks use the PRF.
# --------------------------------------------------------------------------
CATEGORICAL = "mask.categorical_nondeterministic"
CATS = [f"c{i}" for i in range(5)]
WEIGHTS = [0.4, 0.3, 0.15, 0.1, 0.05]
CAT_NAMESPACE = "cat_ns"


@dataclass(frozen=True)
class _CatCtx:
    mask_key: bytes = MASK
    row_offset: int = 0
    job_seed: bytes = JOB
    current_table: str = "t"
    gate_positions: Any = None
    source_snapshot_columns: Any = field(default_factory=dict)
    row_errors: list[Any] = field(default_factory=list)


def _cat_seed(weighted: bool, namespace: str = CAT_NAMESPACE) -> ColumnSeed:
    config: dict[str, Any] = {"categories": CATS}
    if weighted:
        config["weights"] = WEIGHTS
    return ColumnSeed(
        namespace=namespace,
        strategy="categorical",
        provider=None,
        backend_type="decoy_native",
        backend_version="1",
        cardinality_mode="bijective",
        deterministic=False,
        provider_config=tuple(sorted(config.items())),
    )


def _cat_pick(positions: np.ndarray[Any, Any], weighted: bool) -> list[str]:
    """What the PRF says: the expected categories, from the S2a reference and the shared CDF."""
    cdf = _build_cdf(WEIGHTS) if weighted else None
    size = len(CATS) if cdf is None else _WEIGHTED_CDF_RES
    idx = _prf(CATEGORICAL, positions, ns=CAT_NAMESPACE, size=size, root=MASK)
    if cdf is None:
        return [CATS[i] for i in idx]
    return [CATS[min(bisect.bisect_right(cdf, int(i)), len(CATS) - 1)] for i in idx]


def _cat_oracle(n: int, weighted: bool, *, offset: int, gate: Any) -> list[str]:
    ctx = _CatCtx(row_offset=offset, gate_positions=gate)
    out, _ = CategoricalStrategyHandler().run(
        pd.DataFrame({"c": ["x"] * n}), "c", _cat_seed(weighted), ctx
    )
    return out["c"].tolist()


@pytest.mark.parametrize("weighted", [False, True], ids=["uniform", "weighted"])
@pytest.mark.parametrize("gate", _GATES, ids=["dense", "gated"])
@pytest.mark.parametrize("threads", [1, 2, 4, None])
def test_categorical_routes_equal_the_prf_at_the_full_table_positions(
    weighted: bool, gate: Any, threads: int | None
) -> None:
    pos = _positions(gate)
    want = _cat_pick(pos, weighted)
    assert _cat_oracle(len(pos), weighted, offset=CHUNK[0], gate=gate) == want
    for kernel in _kernels():
        got = native_categorical_positional(
            pa.array(["x"] * len(pos), pa.string()),
            row_offset=CHUNK[0],
            categories=CATS,
            cdf=_build_cdf(WEIGHTS) if weighted else None,
            mask_key=MASK,
            namespace=CAT_NAMESPACE,
            index_kernel=kernel,
            native_threads=threads,
            gate_positions=gate,
        )
        assert got.to_pylist() == want


@pytest.mark.parametrize("weighted", [False, True], ids=["uniform", "weighted"])
def test_a_categorical_chunk_reproduces_the_whole_frame_draw(weighted: bool) -> None:
    whole = _cat_oracle(TOTAL, weighted, offset=0, gate=None)
    assert whole == _cat_pick(np.arange(TOTAL), weighted)
    part = _cat_oracle(CHUNK[1] - CHUNK[0], weighted, offset=CHUNK[0], gate=None)
    assert part == whole[CHUNK[0] : CHUNK[1]]


@pytest.mark.parametrize("weighted", [False, True], ids=["uniform", "weighted"])
def test_a_categorical_null_keeps_its_row_number(weighted: bool) -> None:
    want = _cat_pick(np.arange(6), weighted)
    values = ["x", None, "x", "x", None, "x"]
    expected = [None if v is None else w for v, w in zip(values, want, strict=True)]
    out, _ = CategoricalStrategyHandler().run(
        pd.DataFrame({"c": values}), "c", _cat_seed(weighted), _CatCtx()
    )
    assert [None if pd.isna(v) else v for v in out["c"].tolist()] == expected


def test_the_categorical_root_and_namespace_each_change_nearly_every_index() -> None:
    pos = np.arange(5000)
    base = _prf(CATEGORICAL, pos, ns=CAT_NAMESPACE, size=2**40, root=MASK)
    for other in (
        _prf(FAKER, pos, ns=CAT_NAMESPACE, size=2**40, root=MASK),
        _prf(CATEGORICAL, pos, ns=CAT_NAMESPACE, size=2**40, root=bytes(8)),
        _prf(CATEGORICAL, pos, ns=CAT_NAMESPACE + "x", size=2**40, root=MASK),
    ):
        assert (base != other).mean() >= 0.99


def test_the_categorical_picks_are_uniform() -> None:
    # 10^6 draws into 100 buckets; the 0.001 critical value of chi-square(99) is 148.23.
    cats = [f"b{i}" for i in range(100)]
    out = native_categorical_positional(
        pa.array(["x"] * 10**6, pa.string()),
        row_offset=0,
        categories=cats,
        cdf=None,
        mask_key=MASK,
        namespace=CAT_NAMESPACE,
        index_kernel=reference_index_derivation(),
    )
    codes = pc.index_in(out, value_set=pa.array(cats)).to_numpy(zero_copy_only=False)
    counts = np.bincount(codes.astype(np.int64), minlength=100)
    assert float(((counts - 10**4) ** 2 / 10**4).sum()) < 148.23
