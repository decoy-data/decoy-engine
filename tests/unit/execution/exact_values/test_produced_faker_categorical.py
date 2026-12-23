"""Produced values keep their exact integers: faker pool writes and categorical labels.

EXACT-PRODUCED-INTS E5. A faker pool that holds integers wrote them through a Python list beside
the source's missing cells, so pandas read `int + None` as `float64` and rounded anything past
2**53. Values are synthetic.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._strategies._categorical import (
    CategoricalStrategyHandler,
    labels_column,
)
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.generation.pool import PoolBuilder, PoolCache, ValuePool
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests.unit.execution import _c8_iii_c_support as sup
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution.test_gated_pool_cells import _rebound

BIG = 2**53 + 1
U_BIG = 2**63 + 5
_REG = get_default_registry()
_SEED = (0x0123456789).to_bytes(8, "big")
_TABLE = "t"


def _pool(values: list[Any]) -> ValuePool:
    arr = np.empty(len(values), dtype=object)
    arr[:] = values
    arr.setflags(write=False)
    return ValuePool(
        values=arr,
        provider="person_first_name",
        locale="en_US",
        config_hash="synthetic",
        seed=_SEED,
        size=len(values),
        build_time_ms=0.0,
        backend_type="faker",
        backend_version="v",
        distinct_count=len(set(values)),
    )


def _ctx(**extra: Any) -> StrategyContext:
    return StrategyContext(
        registry=_REG,
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        job_seed=_SEED,
        mask_key=_SEED,
        **extra,
    )


def _plan(*, deterministic: bool, mode: str = "reuse", provider: str = "person_first_name") -> Any:
    return ColumnSeed(
        namespace="ns",
        strategy="faker",
        provider=provider,
        backend_type="faker",
        backend_version="v",
        cardinality_mode=mode,
        deterministic=deterministic,
        provider_config=(("pool_size", 3),),
        coherent_with=(),
    )


def _faker(
    monkeypatch: pytest.MonkeyPatch,
    pool_values: list[Any],
    source: pd.Series,
    *,
    deterministic: bool,
    mode: str = "reuse",
    ctx: StrategyContext | None = None,
) -> pd.Series:
    monkeypatch.setattr(PoolBuilder, "build", lambda self, **kw: _pool(pool_values))
    df = pd.DataFrame({"c": source})
    out, _ = FakerStrategyHandler().run(
        df, "c", _plan(deterministic=deterministic, mode=mode), ctx or _ctx()
    )
    return out["c"]


def _cells(series: pd.Series) -> list[Any]:
    return [None if pd.isna(v) else int(v) for v in series]


_SIGNED = [BIG, BIG + 2, BIG + 4, BIG + 6, BIG + 8]
# Past 2**63 a float64 step is 2048, and the own-value key reads a number as a float, so these
# stay 4096 apart to remain five distinct values rather than one.
_UNSIGNED = [U_BIG + 4096 * i for i in range(5)]
_WITH_NULL = pd.Series(pd.array([1, None, 3, None, 5], dtype="Int64"))
_NO_NULL = pd.Series(pd.array([1, 2, 3, 4, 5], dtype="Int64"))

# (label, deterministic, cardinality mode): every sampling route of the Python pool write.
_ROUTES = [
    ("keyed", True, "reuse"),
    ("positional", False, "reuse"),
    ("unique", False, "unique"),
]


@pytest.mark.parametrize(("label", "deterministic", "mode"), _ROUTES)
@pytest.mark.parametrize(
    ("pool", "dtype"), [(_SIGNED, "Int64"), (_UNSIGNED, "UInt64")], ids=["signed", "unsigned"]
)
def test_a_numeric_pool_beside_a_source_null_keeps_exact_integers(
    monkeypatch: pytest.MonkeyPatch,
    label: str,
    deterministic: bool,
    mode: str,
    pool: list[int],
    dtype: str,
) -> None:
    got = _faker(monkeypatch, pool, _WITH_NULL, deterministic=deterministic, mode=mode)
    assert str(got.dtype) == dtype
    cells = _cells(got)
    assert [c is None for c in cells] == [False, True, False, True, False]
    assert all(c in pool for c in cells if c is not None)


@pytest.mark.parametrize(("label", "deterministic", "mode"), _ROUTES)
@pytest.mark.parametrize(
    ("pool", "dtype"), [(_SIGNED, "int64"), (_UNSIGNED, "uint64")], ids=["signed", "unsigned"]
)
def test_a_null_free_numeric_pool_keeps_its_numpy_dtype(
    monkeypatch: pytest.MonkeyPatch,
    label: str,
    deterministic: bool,
    mode: str,
    pool: list[int],
    dtype: str,
) -> None:
    got = _faker(monkeypatch, pool, _NO_NULL, deterministic=deterministic, mode=mode)
    assert str(got.dtype) == dtype
    assert all(c in pool for c in _cells(got))


def _big_source(n: int) -> pd.Series:
    return pd.Series(pd.array([None if i % 4 == 0 else i for i in range(n)], dtype="Int64"))


# A pool null beside a source null: the keyed and positional pools are mostly null so a pick of
# the pool null is certain; the unique route needs distinct values for every non-null row.
_NULL_POOLS = {
    "signed": ([BIG, None, None, None, BIG + 2], "Int64"),
    "unsigned": ([U_BIG, None, None, None, U_BIG + 2], "UInt64"),
}
_UNIQUE_POOLS = {
    "signed": ([BIG + 2 * i for i in range(7)] + [None], "Int64"),
    "unsigned": ([U_BIG + 2 * i for i in range(7)] + [None], "UInt64"),
}


@pytest.mark.parametrize("kind", ["signed", "unsigned"])
@pytest.mark.parametrize(("label", "deterministic"), [("keyed", True), ("positional", False)])
def test_a_pool_null_and_a_source_null_are_both_kept_with_every_pick_exact(
    monkeypatch: pytest.MonkeyPatch, kind: str, label: str, deterministic: bool
) -> None:
    pool, dtype = _NULL_POOLS[kind]
    source = _big_source(24)
    got = _faker(monkeypatch, pool, source, deterministic=deterministic)
    assert str(got.dtype) == dtype
    cells = _cells(got)
    assert all(c is None for c, s in zip(cells, source, strict=True) if pd.isna(s))
    assert all(c in pool for c in cells if c is not None)
    # The pool null reaches rows whose source is present, so it is not the source mask alone.
    assert any(c is None for c, s in zip(cells, source, strict=True) if not pd.isna(s))
    assert any(c is not None for c in cells)


@pytest.mark.parametrize("kind", ["signed", "unsigned"])
def test_a_pool_null_over_a_source_without_nulls_is_exact_on_the_keyed_route(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    # No source null: the sampler's own list of picks holds an integer beside None, which pandas
    # reads as float64 and rounds.
    pool, dtype = _NULL_POOLS[kind]
    source = pd.Series(pd.array(list(range(1, 25)), dtype="Int64"))
    got = _faker(monkeypatch, pool, source, deterministic=True)
    assert str(got.dtype) == dtype
    cells = _cells(got)
    assert all(c in pool for c in cells if c is not None)
    assert any(c is None for c in cells) and any(c is not None for c in cells)


@pytest.mark.parametrize("kind", ["signed", "unsigned"])
def test_a_pool_null_beside_a_source_null_is_exact_on_the_unique_route(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    pool, dtype = _UNIQUE_POOLS[kind]
    source = pd.Series(pd.array([1, None, 3, 4, 5, 6], dtype="Int64"))
    got = _faker(monkeypatch, pool, source, deterministic=False, mode="unique")
    assert str(got.dtype) == dtype
    cells = _cells(got)
    assert cells[1] is None
    assert all(c in pool for c in cells if c is not None)


@pytest.mark.parametrize("deterministic", [True, False])
def test_every_chunk_of_a_mixed_sign_pool_has_the_dtype_of_the_whole_pool(
    monkeypatch: pytest.MonkeyPatch, deterministic: bool
) -> None:
    pool = [7, U_BIG]
    # The source avoids 7: a two-value pool over a source holding one of them is a forced swap.
    source = pd.Series(pd.array(list(range(8, 48)), dtype="Int64"))
    whole = _faker(monkeypatch, pool, source, deterministic=deterministic)
    assert str(whole.dtype) == "uint64"
    small = [i for i, v in enumerate(_cells(whole)) if v == 7]
    large = [i for i, v in enumerate(_cells(whole)) if v == U_BIG]
    assert small and large
    for rows in (small, large):
        chunk = _faker(
            monkeypatch, pool, source.iloc[rows].reset_index(drop=True), deterministic=deterministic
        )
        # A positional chunk draws from its own row numbers, so only the dtype is compared there.
        assert str(chunk.dtype) == "uint64"
        if deterministic:
            assert _cells(chunk) == [_cells(whole)[i] for i in rows]


def test_a_subset_frame_with_a_gate_keeps_its_positions_and_exact_integers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A gated run hands the handler the selected rows only, under their own labels.
    source = pd.Series(pd.array([1, None, 3], dtype="Int64"), index=[10, 20, 30])
    ctx = _ctx(gate_positions=np.array([4, 7, 9]))
    monkeypatch.setattr(PoolBuilder, "build", lambda self, **kw: _pool(_UNSIGNED))
    df = pd.DataFrame({"c": source})
    out, _ = FakerStrategyHandler().run(df, "c", _plan(deterministic=False), ctx)
    assert list(out.index) == [10, 20, 30]
    assert str(out["c"].dtype) == "UInt64"
    cells = _cells(out["c"])
    assert cells[1] is None
    assert cells[0] in _UNSIGNED and cells[2] in _UNSIGNED


def test_a_string_pool_stays_object_text_with_the_source_nulls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    got = _faker(monkeypatch, ["a", "b", "c"], _WITH_NULL, deterministic=True)
    assert got.dtype == object
    assert [v is None for v in got] == [False, True, False, True, False]


def test_a_float_pool_stays_float64_with_nan_for_a_null(monkeypatch: pytest.MonkeyPatch) -> None:
    got = _faker(monkeypatch, [0.5, 1.5, 2.5], _WITH_NULL, deterministic=True)
    assert got.dtype == np.float64
    assert [bool(v) for v in got.isna()] == [False, True, False, True, False]


# ---- public execution: the whole column and a gated column --------------------------------

# Two exact entries per pool: a keyed masking pool of one value is refused as having no
# alternative. Neither entry survives a float64 round trip, so a pick that went through float
# cannot land back in the pair.
_SIGNED_PAIR = (BIG, BIG + 2)
_UNSIGNED_PAIR = (U_BIG, U_BIG + 4096)


def _run(
    tmp_path: Path, entries: tuple[Any, Any], source: list[Any], typ: Any, when: str | None
) -> pa.Table:
    table = pa.table(
        {"c": pa.array(source, typ), "g": pa.array(list(range(1, len(source) + 1)), pa.int64())}
    )
    col: dict[str, Any] = {
        "name": "c",
        "strategy": "faker",
        "provider": "uuid",
        "deterministic": True,
        "namespace": "ns",
        "pool_size": 2,
    }
    if when is not None:
        col["when"] = when
    cfg, sources = mt.build_job(
        tmp_path, {_TABLE: ([col, {"name": "g", "strategy": "passthrough"}], table)}
    )
    plan, graph, _ns, _default = sup.compile_job(cfg)
    out = PandasExecutionAdapter().run(
        plan,
        sources,
        registry=_rebound("uuid", *entries),
        relationship_graph=graph,
        namespace_registry=NamespaceRegistry(bindings=()),
    )
    return out.outputs[_TABLE]


def test_a_signed_pool_over_a_nullable_source_column_is_exact_in_the_output(
    tmp_path: Path,
) -> None:
    out = _run(tmp_path, _SIGNED_PAIR, [3, None, 9], pa.int64(), None)
    assert out.schema.field("c").type == pa.int64()
    first, null, last = out.column("c").to_pylist()
    assert first in _SIGNED_PAIR and null is None and last in _SIGNED_PAIR


def test_an_unsigned_pool_over_a_nullable_source_column_is_exact_in_the_output(
    tmp_path: Path,
) -> None:
    out = _run(tmp_path, _UNSIGNED_PAIR, [3, None, 9], pa.uint64(), None)
    assert out.schema.field("c").type == pa.uint64()
    first, null, last = out.column("c").to_pylist()
    assert first in _UNSIGNED_PAIR and null is None and last in _UNSIGNED_PAIR


def test_a_gated_signed_pool_keeps_the_retained_row_and_the_null(tmp_path: Path) -> None:
    out = _run(tmp_path, _SIGNED_PAIR, [3, None, 9], pa.int64(), "g != 3")
    assert out.schema.field("c").type == pa.int64()
    first, null, kept = out.column("c").to_pylist()
    assert first in _SIGNED_PAIR and null is None and kept == 9


def test_a_gated_unsigned_pool_keeps_the_retained_row_and_the_null(tmp_path: Path) -> None:
    out = _run(tmp_path, _UNSIGNED_PAIR, [3, None, 9], pa.uint64(), "g != 3")
    assert out.schema.field("c").type == pa.uint64()
    first, null, kept = out.column("c").to_pylist()
    assert first in _UNSIGNED_PAIR and null is None and kept == 9


# ---- categorical labels --------------------------------------------------------------------


def test_integer_labels_beside_a_null_are_a_nullable_int64() -> None:
    got = labels_column([BIG, None, 7], [BIG, 7])
    assert str(got.dtype) == "Int64"
    assert got.tolist() == [BIG, pd.NA, 7]


def test_float_labels_are_typed_as_double_for_ordinary_empty_and_all_null_writes() -> None:
    cats = [0.5, 1.5]
    ordinary = pd.Series(labels_column([0.5, None, 1.5], cats))
    assert ordinary.dtype == np.float64
    assert ordinary.isna().tolist() == [False, True, False]
    empty = pd.Series(labels_column([], cats))
    assert empty.dtype == pd.ArrowDtype(pa.float64()) and len(empty) == 0
    all_null = pd.Series(labels_column([None, None], cats))
    assert all_null.dtype == pd.ArrowDtype(pa.float64())


def _categorical(df: pd.DataFrame, categories: list[Any], *, deterministic: bool) -> pd.Series:
    plan = ColumnSeed(
        namespace="ns",
        strategy="categorical",
        provider=None,
        backend_type="decoy_native",
        backend_version="1",
        cardinality_mode="reuse",
        deterministic=deterministic,
        provider_config=(("categories", tuple(categories)),),
    )
    ctx = SimpleNamespace(
        mask_key=_SEED, job_seed=_SEED, row_offset=0, seq_native=None, current_table=_TABLE
    )
    out, _ = CategoricalStrategyHandler().run(df.copy(), "c", plan, ctx)  # type: ignore[arg-type]
    return out["c"]


@pytest.mark.parametrize("deterministic", [True, False])
def test_integer_categories_past_2_53_beside_a_null_stay_exact(deterministic: bool) -> None:
    df = pd.DataFrame({"c": pd.array([1, None, 3, 4], dtype="Int64")})
    got = _categorical(df, [BIG, BIG + 2], deterministic=deterministic)
    assert str(got.dtype) == "Int64"
    assert got.isna().tolist() == [False, True, False, False]
    assert all(int(v) in (BIG, BIG + 2) for v in got.dropna())


def test_a_gated_all_null_float_categorical_finalizes_as_double() -> None:
    df = pd.DataFrame({"c": pd.Series([None, None], dtype=object)})
    plan = ColumnSeed(
        namespace="ns",
        strategy="categorical",
        provider=None,
        backend_type="decoy_native",
        backend_version="1",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=(("categories", (0.5, 1.5)),),
    )
    out = CategoricalStrategyHandler().finalize_gated(df, "c", plan)
    assert out["c"].dtype == pd.ArrowDtype(pa.float64())
