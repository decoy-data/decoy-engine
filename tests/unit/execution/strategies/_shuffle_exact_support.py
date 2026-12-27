"""Builders for the TYPE-ROUNDTRIP S1 shuffle tests: a one-table shuffle job on each pandas route,
the column the S0 matrix types come in, and the row order the shuffle gives.

The expected order is built here from the determinism provider, never from the handler.
"""

from __future__ import annotations

import datetime as dt
import decimal
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine.determinism import derive, strategy_root
from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.execution.native._determinism_protocol import provider_for
from tests.native._chunked_entry_support import key_provider
from tests.parity import _d2b_shapes as s
from tests.parity._d1a_hash_data import column_seed

NS = "ns_sh"
_D = decimal.Decimal
NAN = float("nan")


def mask_key() -> bytes:
    """The key the shuffle handler is handed: the `shuffle` root of the job's mask key."""
    return strategy_root(key_provider().mask_key(), "shuffle")


def shuffle_seed(namespace: str = NS) -> Any:
    return column_seed("shuffle", namespace=namespace)


def job(
    tables: dict[str, pa.Table],
    shuffled: dict[str, tuple[str, ...]],
    graph: Any = None,
    extra: dict[str, dict[str, Any]] | None = None,
) -> s.Shape:
    """Every column passthrough except the `shuffled` ones; `extra` overrides a column's seed."""
    seeds = {}
    for name, table in tables.items():
        cols = {c: s.passthrough() for c in table.column_names}
        cols.update({c: shuffle_seed() for c in shuffled.get(name, ())})
        cols.update((extra or {}).get(name, {}))
        seeds[name] = s.table_seed(cols)
    return s.Shape(s.make_plan(seeds), graph or s.graph(), tables)


def run(shape: s.Shape, route: str, namespaces: Any = None) -> Any:
    adapter = PandasExecutionAdapter()
    namespaces = namespaces or s.NAMESPACES
    if route == "full":
        return adapter.run(
            shape.plan,
            shape.sources,
            registry=s.REGISTRY,
            relationship_graph=shape.graph,
            namespace_registry=namespaces,
            key_provider=key_provider(),
            unconfigured_column_policy=shape.unconfigured_column_policy,
        )
    srcs = shape.sources
    return adapter.run_sequential(
        shape.plan,
        lambda t: srcs[t],
        config={},
        registry=s.REGISTRY,
        relationship_graph=shape.graph,
        namespace_registry=namespaces,
        key_provider=key_provider(),
        unconfigured_column_policy=shape.unconfigured_column_policy,
    )


def run_one(table: pa.Table, route: str, shuffled: tuple[str, ...] = ("c",), **kw: Any) -> pa.Table:
    return run(job({"T": table}, {"T": shuffled}, **kw), route).outputs["T"]


def missing_positions(column: pa.ChunkedArray | pa.Array) -> np.ndarray[Any, Any]:
    """Rows the frame reads as missing: an Arrow null, or a float NaN."""
    missing = pc.is_null(column)
    if pa.types.is_floating(column.type):
        missing = pc.or_(missing, pc.fill_null(pc.is_nan(column), False))
    return np.array(missing.to_pylist(), dtype=bool)


def expected_indices(
    column: pa.ChunkedArray | pa.Array,
    name: str = "c",
    namespace: str = NS,
) -> np.ndarray[Any, Any]:
    """Output row i is source row `expected[i]`, built from the provider permutation."""
    n = len(column)
    pos = np.where(~missing_positions(column))[0]
    perm = provider_for("mask.shuffle").permutation(mask_key(), namespace, name, len(pos))
    out = np.arange(n, dtype=np.int64)
    out[pos] = pos[perm]
    return out


def inverse_indices(column: pa.ChunkedArray | pa.Array, name: str = "c") -> np.ndarray[Any, Any]:
    pos = np.where(~missing_positions(column))[0]
    perm = provider_for("mask.shuffle").permutation(mask_key(), NS, name, len(pos))
    out = np.arange(len(column), dtype=np.int64)
    out[pos[perm]] = pos
    return out


def second_draw_indices(
    column: pa.ChunkedArray | pa.Array, name: str = "c"
) -> np.ndarray[Any, Any]:
    """The order a handler gives if it draws a second permutation from the same generator."""
    pos = np.where(~missing_positions(column))[0]
    seed = int.from_bytes(derive(mask_key(), NS, name.encode())[:8], "big")
    rng = np.random.default_rng(seed)
    rng.permutation(len(pos))
    second = rng.permutation(len(pos))
    out = np.arange(len(column), dtype=np.int64)
    out[pos] = pos[second]
    return out


def reprs(column: pa.ChunkedArray | pa.Array) -> list[str]:
    """Cells by `repr`, so NaN, null and the exact decimal all show and compare."""
    return [repr(v) for v in column.to_pylist()]


def as_published(column: pa.ChunkedArray) -> pa.ChunkedArray:
    """The source column as every route writes it: text leaves as `string` (O3)."""
    if pa.types.is_large_string(column.type):
        return column.cast(pa.string())
    return column


def holds_dictionary(t: pa.DataType) -> bool:
    return pa.types.is_dictionary(t) or any(
        holds_dictionary(t.field(i).type) for i in range(t.num_fields)
    )


def metadata_anywhere(t: pa.DataType) -> list[Any]:
    """Every field metadata a type carries at any depth (a list's value field included)."""
    found: list[Any] = []
    for i in range(t.num_fields):
        f = t.field(i)
        if f.metadata:
            found.append(f.metadata)
        found += metadata_anywhere(f.type)
    return found


def distinct_cells(name: str, n: int = 12) -> list[Any]:
    """`n` distinct non-missing cells of a matrix source type (no permutation of 9+ is its own
    inverse by chance)."""
    i = range(n)
    t0 = dt.datetime(2021, 3, 6, 3, 4, 5, tzinfo=dt.timezone.utc)
    cells: dict[str, list[Any]] = {
        "c_dec12": [_D(f"{734900 + k}.25") for k in i],
        "c_dec256": [_D(f"{734900 + k}.5000") for k in i],
        "c_i8": [-117 + 7 * k for k in i],
        "c_i64_null": [2**53 + 1, *(734911 + k for k in range(n - 1))],
        "c_u64": [2**64 - 1, *(734913 + k for k in range(n - 1))],
        "c_f32": [734915.5 + k for k in i],
        "c_f64": [734918.5 + k for k in i],
        "c_date32": [dt.date(2021, 3, 4) + dt.timedelta(days=k) for k in i],
        "c_date64": [dt.date(2021, 3, 5) + dt.timedelta(days=k) for k in i],
        "c_ts_ms_utc": [t0 + dt.timedelta(hours=k) for k in i],
        "c_ts_ns": [
            pd.Timestamp("2021-03-07 03:04:05.123456789") + pd.Timedelta(k, "h") for k in i
        ],
        "c_large_string": [f"zq-large-{k}-xx" for k in i],
        "c_binary": [f"zq-binary-{k}-xx".encode() for k in i],
        "c_list": [[734921 + k, 734922 + k] for k in i],
        "c_struct": [{"a": 31573 + k} for k in i],
        "c_i32": [734926 + k for k in i],
        "c_u64_big": [2**63 + 5, 2**64 - 1, *(734915 + k for k in range(n - 2))],
        "c_dict": [f"zq-dict-{k}-xx" for k in i],
        "c_list_null": [[2**53 + 1, None], *([734929 + k] for k in range(n - 1))],
        "c_bool": [bool(k % 2) for k in i],
        "c_str": [f"zq-str-{k}-xx" for k in i],
    }
    return cells[name]


SOURCE_TYPES: dict[str, pa.DataType] = {
    "c_dec12": pa.decimal128(12, 2),
    "c_dec256": pa.decimal256(40, 4),
    "c_i8": pa.int8(),
    "c_i64_null": pa.int64(),
    "c_u64": pa.uint64(),
    "c_f32": pa.float32(),
    "c_f64": pa.float64(),
    "c_date32": pa.date32(),
    "c_date64": pa.date64(),
    "c_ts_ms_utc": pa.timestamp("ms", tz="UTC"),
    "c_ts_ns": pa.timestamp("ns"),
    "c_large_string": pa.large_string(),
    "c_binary": pa.binary(),
    "c_list": pa.list_(pa.int32()),
    "c_struct": pa.struct([("a", pa.int16())]),
    "c_i32": pa.int32(),
    "c_u64_big": pa.uint64(),
    "c_dict": pa.string(),
    "c_list_null": pa.list_(pa.int64()),
    "c_bool": pa.bool_(),
    "c_str": pa.string(),
}


def typed_column(name: str, with_null: bool) -> pa.Array:
    """12 distinct cells of the type, a NaN for the floats, a null when asked."""
    cells: list[Any] = list(distinct_cells(name))
    if name in ("c_f32", "c_f64"):
        cells[7] = NAN
    if with_null:
        cells.insert(4, None)
    arr = pa.array(cells, SOURCE_TYPES[name])
    return arr.dictionary_encode() if name == "c_dict" else arr


def table_of(column: pa.Array, **others: pa.Array) -> pa.Table:
    return pa.table({"c": column, **others})


# Scenario builders shared by the tests and the base-measurement script.


def gated_job() -> s.Shape:
    """`shuffle` with a `when:` that selects every row, over an int64 column with a null."""
    import dataclasses

    c = pa.array([2**53 + 1, 5, None, 7, 11, 13, 17, 19], pa.int64())
    flag = pa.array([1] * 8, pa.int64())
    gated = dataclasses.replace(shuffle_seed(), when="flag == 1")
    return job({"T": pa.table({"c": c, "flag": flag})}, {}, extra={"T": {"c": gated}})


def derived_job(c: pa.Array, expression: str, when: str | None = None) -> s.Shape:
    """`c` shuffled, `flag` all 1, and a derived `d` that reads `c`."""
    from tests.unit.execution.when import _write_support as ws

    table = pa.table({"c": c, "flag": pa.array([1] * len(c), pa.int64())})
    return job({"T": table}, {"T": ("c",)}, extra={"T": {"d": ws.derived(expression, when=when)}})


REMAP_PARENT = ["s1", "s2", "s3", "s4", "s5"]


def remap_job(child_keys: list[str]) -> s.Shape:
    """Parent `customers.customer_id` shuffled; child `orders.customer_id` REMAPs its orphans."""
    from decoy_engine.relationships._graph import OrphanPolicy

    tables = {
        "customers": pa.table({"customer_id": pa.array(REMAP_PARENT, pa.string())}),
        "orders": pa.table({"customer_id": pa.array(child_keys, pa.string())}),
    }
    graph = s.graph(
        s.edge("customers", "customer_id", "orders", "customer_id", NS, OrphanPolicy.REMAP)
    )
    return job(tables, {"customers": ("customer_id",)}, graph=graph)


FK_PARENT = [2**53 + 1, 11, 12, 13, 14, 15, 16, 17, 18]


def fk_job() -> tuple[s.Shape, list[int]]:
    """Parent `customers.id` (9 distinct int64 values and a null) shuffled; the child has one
    row per parent row, in reverse order. Returns the shape and, per child row, its parent row."""
    from decoy_engine.relationships._graph import OrphanPolicy

    parent = pa.array([*FK_PARENT[:4], None, *FK_PARENT[4:]], pa.int64())
    rows = [i for i in range(len(parent)) if parent[i].is_valid][::-1]
    child = pa.array([parent[i].as_py() for i in rows], pa.int64())
    tables = {"customers": pa.table({"id": parent}), "orders": pa.table({"customer_id": child})}
    graph = s.graph(s.edge("customers", "id", "orders", "customer_id", NS, OrphanPolicy.PRESERVE))
    return job(tables, {"customers": ("id",)}, graph=graph), rows
