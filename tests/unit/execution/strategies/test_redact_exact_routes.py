"""TYPE-ROUNDTRIP S2: what a typed `redact` column does on the chunked route and beside the nodes
that read it (AT-13, AT-16, AT-21, AT-26, AT-27, AT-28, AT-29, AT-8r).

A chunked job whose chunks differ in nulls used to fail, and a later reader of the frame used to
see `0.0` where the output holds `0`.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution._strategies import _redact
from decoy_engine.execution.native._chunked_entry import run_mask_chunked
from decoy_engine.execution.native._dispatch import NativeRouteEvidence
from decoy_engine.relationships._graph import OrphanPolicy
from decoy_engine.relationships._namespace import NamespaceBinding, NamespaceRegistry
from tests._declared_schema import UNDECLARED_ON_PURPOSE
from tests.native._chunked_entry_support import key_provider
from tests.parity import _d2b_shapes as s
from tests.parity._d1a_hash_data import column_seed
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution.strategies import _shuffle_exact_support as sup
from tests.unit.execution.when import _write_support as ws

ROUTES = ["full", "sequential"]
TABLE = support.TABLE


def rseed(literal: Any, **kw: Any) -> Any:
    seed = column_seed("redact", namespace=None, provider_config=(("redact_with", literal),))
    return dataclasses.replace(seed, **kw)


def reprs(column: Any) -> list[str]:
    return [repr(v) for v in column.to_pylist()]


def redact_cfg(literal: Any, *extra: dict[str, Any], path: str = "/dev/null") -> dict[str, Any]:
    cols = [
        {"name": "c", "strategy": "redact", "provider_config": {"redact_with": literal}},
        *extra,
    ]
    return support.make_cfg(cols, path=path)


def chunked(
    cfg: dict[str, Any], chunks: list[pa.Table], evidence: list[NativeRouteEvidence] | None = None
) -> list[pa.Table]:
    return list(
        run_mask_chunked(
            cfg,
            chunks,
            table=TABLE,
            engine_version=support.ENGINE_VERSION,
            key_provider=key_provider(),
            route_evidence_sink=evidence,
        )
    )


def joined(chunks: list[pa.Table]) -> pa.Table:
    return pa.concat_tables(chunks)


# AT-13 a chunked job whose chunks differ in nulls no longer fails


@pytest.mark.parametrize("source_type", [pa.float64(), pa.string()], ids=str)
def test_at13_chunks_that_differ_in_nulls_all_publish_int64(source_type: pa.DataType) -> None:
    values = [1.5, 2.5, None, 3.5] if source_type == pa.float64() else ["a", "b", None, "c"]
    table = pa.table({"c": pa.array(values, source_type)})
    evidence: list[NativeRouteEvidence] = []
    out = chunked(redact_cfg(0), [table.slice(0, 2), table.slice(2, 2)], evidence)
    assert [c.schema.field("c").type for c in out] == [pa.int64(), pa.int64()]
    assert joined(out).column("c").to_pylist() == [0, 0, None, 0]
    assert evidence[0].native_admitted is False


def test_at13_the_auto_chunk_run_succeeds_with_a_null_only_in_the_second_chunk(
    tmp_path: Path,
) -> None:
    n = support.ROWS
    cells = [f"s{i}" if i != n - 3 else None for i in range(n)]
    table = pa.table({"c": pa.array(cells, pa.string())})
    path = support.write_source(table, tmp_path / "t.parquet")
    cfg = redact_cfg(0, path=path)
    auto = support.run_default(cfg, table, key_provider=key_provider())
    assert auto.quality_metrics["auto_chunk"]["mode"] == "chunked"
    got = auto.outputs[TABLE].column("c")
    assert got.type == pa.int64()
    assert got.to_pylist() == [0 if v is not None else None for v in cells]


# AT-16 all-null and zero-row chunks


@pytest.mark.parametrize(
    ("literal", "want"), [(0, pa.int64()), (1.5, pa.float64()), (True, pa.bool_())], ids=repr
)
def test_at16_an_all_null_chunk_has_the_literal_type(literal: Any, want: pa.DataType) -> None:
    full = pa.table({"c": pa.array(["a", "b", None, None], pa.string())})
    chunks = [full.slice(0, 2), full.slice(2, 2)]
    out = chunked(redact_cfg(literal), chunks)
    assert [c.schema.field("c").type for c in out] == [want, want]
    assert joined(out).column("c").to_pylist() == [literal, literal, None, None]


def test_at16_a_zero_row_table_has_the_literal_type() -> None:
    empty = pa.table({"c": pa.array([], pa.string())})
    out = chunked(redact_cfg(0), [empty])
    assert [c.schema.field("c").type for c in out] == [pa.int64()]


# AT-21 an FK parent redacted with an admitted literal


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("literal", [0, 2**53 + 1], ids=repr)
def test_at21_the_child_key_equals_the_published_parent_key(literal: int, route: str) -> None:
    parent = pa.array([5, 11, None, 13, 14], pa.int64())
    rows = [0, 1, 3, 4]
    child = pa.array([parent[i].as_py() for i in rows], pa.int64())
    tables = {"customers": pa.table({"id": parent}), "orders": pa.table({"customer_id": child})}
    graph = s.graph(
        s.edge("customers", "id", "orders", "customer_id", sup.NS, OrphanPolicy.PRESERVE)
    )
    shape = sup.job(tables, {}, graph=graph, extra={"customers": {"id": rseed(literal)}})
    out = sup.run(shape, route).outputs
    assert out["customers"].column("id").type == pa.int64()
    assert out["customers"].column("id").to_pylist() == [literal, literal, None, literal, literal]
    assert out["orders"].column("customer_id").to_pylist() == [literal] * 4
    assert out["orders"].column("customer_id").type == pa.int64()


# AT-8r REMAP side frame


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("name", ["some_orphans", "all_orphans"])
def test_at8r_remap_through_a_redacted_parent_keeps_todays_values(name: str, route: str) -> None:
    keys = {"some_orphans": ["s1", "zz1", "zz2", "s5"], "all_orphans": ["zz1", "zz2", "zz3"]}[name]
    tables = {
        "customers": pa.table({"customer_id": pa.array(sup.REMAP_PARENT, pa.string())}),
        "orders": pa.table({"customer_id": pa.array(keys, pa.string())}),
    }
    graph = s.graph(
        s.edge("customers", "customer_id", "orders", "customer_id", sup.NS, OrphanPolicy.REMAP)
    )
    shape = sup.job(tables, {}, graph=graph, extra={"customers": {"customer_id": rseed(0)}})
    out = sup.run(shape, route).outputs
    assert out["orders"].column("customer_id").to_pylist() == [0] * len(keys)
    assert out["orders"].column("customer_id").type == pa.int64()
    assert out["customers"].column("customer_id").type == pa.int64()


# AT-26 / AT-28 later readers of the frame


def derived_run(c: pa.Array, d: Any, route: str, extra: dict[str, Any] | None = None) -> pa.Table:
    table = pa.table({"c": c, "d": pa.array([9] * len(c), pa.int64())})
    cols = {"c": rseed(0), "d": d, **(extra or {})}
    return sup.run(sup.job({"T": table}, {}, extra={"T": cols}), route).outputs["T"]


@pytest.mark.parametrize("route", ROUTES)
def test_at26_the_predicate_reads_the_original_and_the_expression_the_redacted(route: str) -> None:
    c = pa.array([0, None, 7], pa.int64())
    out = derived_run(c, ws.derived("c + 1", when="c == 0"), route)
    assert out.column("c").type == pa.int64()
    assert out.column("c").to_pylist() == [0, None, 0]
    assert reprs(out.column("d")) == ["1", "9", "9"]


@pytest.mark.parametrize("route", ROUTES)
def test_at28_a_string_expression_reads_the_published_value(route: str) -> None:
    c = pa.array([5, None, 7], pa.int64())
    out = derived_run(c, ws.derived('concat(c, "!")'), route)
    assert out.column("d").to_pylist() == ["0!", None, "0!"]


# AT-27 one group_key per published group across chunks


def test_at27_a_chunked_group_key_gives_one_key_per_published_group(tmp_path: Path) -> None:
    group_key = {"name": "k", "strategy": "group_key", "provider_config": {"group_by": "c"}}
    table = pa.table({"c": pa.array(["a", "b", None, "c"], pa.string())})
    cfg = redact_cfg(0, group_key)
    got = joined(chunked(cfg, [table.slice(0, 2), table.slice(2, 2)]))
    assert got.column("c").to_pylist() == [0, 0, None, 0]

    # The key of "0": a passthrough column that already holds the published text.
    zeros = pa.table({"c": pa.array(["0"] * 4, pa.string())})
    path = support.write_source(zeros, tmp_path / "z.parquet")
    oracle_cfg = support.make_cfg([{"name": "c", "strategy": "passthrough"}, group_key], path=path)
    oracle = support.run_full_frame(oracle_cfg, zeros, key_provider=key_provider())
    zero_key = oracle.outputs[TABLE].column("k")[0].as_py()
    assert zero_key is not None
    assert got.column("k").to_pylist() == [zero_key, zero_key, None, zero_key]


# AT-29 a later node writes a column that has its own redact entry


@pytest.mark.parametrize("route", ROUTES)
def test_at29_a_bundle_writing_a_redacted_column_matches_the_list_write(
    route: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    n = 4
    table = pa.table(
        {
            "first_name": pa.array([f"src-first{i}" for i in range(n)]),
            "last_name": pa.array([f"src-last{i}" for i in range(n)]),
            "email": pa.array([f"src{i}@x.test" for i in range(n)]),
        }
    )
    plan = s.make_plan(
        {"t": s.table_seed({"email": rseed(0), "first_name": ws.bundle()})},
    )
    names = NamespaceRegistry(bindings=(NamespaceBinding("nm", (("t", ("first_name",)),)),))

    def run() -> pa.Table:
        return sup.run(
            s.Shape(plan, s.graph(), {"t": table}, UNDECLARED_ON_PURPOSE), route, names
        ).outputs["t"]

    typed = run()
    monkeypatch.setattr(_redact, "redact_keeps_type", lambda literal: False)
    listed = run()
    for name in ("first_name", "last_name", "email"):
        assert typed.column(name).to_pylist() == listed.column(name).to_pylist()
