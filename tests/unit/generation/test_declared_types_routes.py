"""GSA-TYPE-FIX: one Arrow type per admitted column on every generation route.

A column's type is fixed by the config, never by the drawn values. The routes are the streamed
output, `_generate_tables_from_config` (the oracle), a windowed read and a pinned run.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.generation import _plan_entry
from decoy_engine.generation._admission import ADMISSION_MATRIX, admitted_types, classify_plan
from decoy_engine.generation._streamed import run_generation
from decoy_engine.generation.pinned import PinnedModeError, compile_pinned_plan, execute_pinned
from decoy_engine.generation.synthesize import _generate_tables_from_config
from decoy_engine.generation.window import classify_window, generate_rows
from tests.unit.generation._cf_routes_support import fitted, stat
from tests.unit.generation.relational._support import REF, SEED, plan_of
from tests.unit.generation.unique._gu_e2_support import cfg, ref, table

WHOLE_ONLY = {"name": "twice", "type": "formula", "formula": "1"}
ID = {"name": "id", "type": "sequence", "start": 1}
DATES = {"name": "a", "type": "categorical", "categories": ["2020-01-01", "2021-06-30"]}
CELLS = {"zero_rows": (0, None), "all_null": (50, 1.0), "plain": (50, None)}


@dataclass(frozen=True)
class Fixture:
    column: dict[str, Any]
    literal: pa.DataType
    before: tuple[dict[str, Any], ...] = ()
    parent: bool = False
    pinned_refused: bool = False
    parent_columns: tuple[dict[str, Any], ...] = ()

    @property
    def name(self) -> str:
        return str(self.column.get("name", "x"))


# Cells where the column declines, so the plan runs whole and the oracle is the answer.
DECLINES = {
    ("lookup", "zero_rows"): "lookup_empty_table",
    ("lookup", "all_null"): "lookup_all_null_output",
}


def fixtures(tmp_path: Path) -> dict[str, Fixture]:
    csv = tmp_path / "list.csv"
    csv.write_bytes(b"v\nred\ngreen\nblue\n")
    return {
        "sequence": Fixture({"type": "sequence", "start": 1}, pa.int64()),
        "categorical": Fixture({"type": "categorical", "categories": ["a", "b"]}, pa.string()),
        "faker": Fixture({"type": "faker", "faker_type": "word"}, pa.string(), pinned_refused=True),
        "reference": Fixture(
            {"type": "reference", "reference_table": "p", "reference_column": "id"},
            pa.int64(),
            parent=True,
        ),
        "provider": Fixture(
            {"type": "provider", "provider": "person_first_name"}, pa.string(), pinned_refused=True
        ),
        "constant": Fixture({"type": "constant", "value": 7}, pa.int64()),
        "distribution": Fixture(
            {"type": "distribution", "family": "uniform", "low": 0, "high": 1}, pa.float64()
        ),
        "lookup": Fixture({"type": "lookup", "file": str(csv)}, pa.string(), pinned_refused=True),
        "statistical": Fixture(stat(fitted(tmp_path), "price"), pa.float64()),
        "inherit": Fixture(
            {"type": "inherit", "via": "fk", "column": "v"},
            pa.string(),
            before=(ref("fk", "p", "id"),),
            parent=True,
            pinned_refused=True,
            parent_columns=(DATES | {"name": "v"},),
        ),
        "windowed_date": Fixture(
            {"type": "windowed_date", "anchor": "a", "min_days": 1, "max_days": 30},
            pa.string(),
            before=(DATES,),
        ),
    }


def build(
    fx: Fixture, rows: int, null_p: float | None, parent_rows: int | None = None
) -> dict[str, Any]:
    col = {"name": fx.name, **fx.column}
    if null_p is not None:
        col["null_probability"] = null_p
    tables = [table("t", rows, [*fx.before, col])]
    if fx.parent:
        parent_cols = [ID, *fx.parent_columns]
        tables.insert(0, table("p", rows if parent_rows is None else parent_rows, parent_cols))
    return cfg(tables)


def parts(config: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    prepared = _plan_entry._prepare(plan_of(copy.deepcopy(config)), "test")
    return prepared.config, prepared.run_kwargs()


def shape(t: pa.Table) -> list[tuple[str, pa.DataType]]:
    return [(f.name, f.type) for f in t.schema]


def routes(
    config: dict[str, Any], tmp_path: Path, name: str = "t", *, pinned_refused: bool
) -> dict[str, pa.Table]:
    """Every route's table. The streamed route must have taken the stream."""
    prepared, kwargs = parts(config)
    out = {"oracle": _generate_tables_from_config(prepared, **kwargs)[name]}
    sink = ParquetTransactionalSink(tmp_path / "out")
    result = run_generation(prepared, batch_rows=7, legacy_kwargs=kwargs, sink=sink)
    assert (result.mode, result.reason, result.declines) == ("streamed", "eligible", ())
    out["streamed"] = pq.read_table(tmp_path / "out" / f"{name}.parquet")
    rows = next(int(t["row_count"]) for t in prepared["tables"] if t["name"] == name)
    plan = plan_of(copy.deepcopy(config))
    if rows and classify_window(plan, name).is_class_a:
        out["window"] = generate_rows(plan, table=name, offset=0, count=rows, seed=SEED).table
    if pinned_refused:
        with pytest.raises(PinnedModeError):
            compile_pinned_plan(copy.deepcopy(config), REF)
    else:
        out["pinned"] = execute_pinned(compile_pinned_plan(copy.deepcopy(config), REF), SEED)[name]
    return out


def assert_agree(
    out: dict[str, pa.Table], column: str, literal: pa.DataType, *, pinned_values: bool = True
) -> None:
    """Equal schema and values on every route. A pinned run seeds its null mask from the plan's
    own digests, so a partial mask nulls other rows there; `pinned_values=False` skips that
    comparison and keeps the type check."""
    base = out["oracle"]
    for route, got in out.items():
        assert shape(got) == shape(base), route
        if route != "pinned" or pinned_values:
            assert got.to_pylist() == base.to_pylist(), route
        assert got.schema.field(column).type == literal, route


def test_every_true_kind_has_a_fixture(tmp_path: Path) -> None:
    true_kinds = {k for k, (ok, _why) in ADMISSION_MATRIX.items() if ok}
    assert set(fixtures(tmp_path)) == true_kinds


@pytest.mark.parametrize("cell", sorted(CELLS))
@pytest.mark.parametrize("kind", sorted(k for k, (ok, _) in ADMISSION_MATRIX.items() if ok))
def test_t1_one_type_on_every_route(tmp_path: Path, kind: str, cell: str) -> None:
    fx = fixtures(tmp_path)[kind]
    rows, null_p = CELLS[cell]
    config = build(fx, rows, null_p)
    if (kind, cell) in DECLINES:
        prepared, kwargs = parts(config)
        admission = classify_plan(
            prepared,
            lookup_lists=kwargs.get("lookup_lists"),
            statistical_specs=kwargs.get("statistical_specs"),
        )
        assert [d.reason for d in admission.declines] == [DECLINES[kind, cell]]
        result = run_generation(prepared, batch_rows=7, legacy_kwargs=kwargs)
        assert result.mode != "streamed" and result.tables is not None
        oracle = _generate_tables_from_config(prepared, **kwargs)["t"]
        assert result.tables["t"].to_pylist() == oracle.to_pylist()
        return
    assert_agree(routes(config, tmp_path, pinned_refused=fx.pinned_refused), fx.name, fx.literal)


@pytest.mark.parametrize("cell", sorted(CELLS))
@pytest.mark.parametrize("name", ["tier", "note"])
def test_t1_a_text_statistical_column_is_a_string_on_every_route(
    tmp_path: Path, name: str, cell: str
) -> None:
    rows, null_p = CELLS[cell]
    fx = Fixture(stat(fitted(tmp_path), name), pa.string())
    config = build(fx, rows, null_p)
    assert_agree(routes(config, tmp_path, pinned_refused=False), name, pa.string())


def test_t1_windowed_date_with_an_anchor_masked_at_one(tmp_path: Path) -> None:
    config = build(fixtures(tmp_path)["windowed_date"], 50, None)
    config["tables"][0]["generate_columns"][0]["null_probability"] = 1.0
    assert_agree(routes(config, tmp_path, pinned_refused=False), "x", pa.string())


def test_t1_zero_row_child_of_a_zero_row_parent(tmp_path: Path) -> None:
    config = build(fixtures(tmp_path)["reference"], 0, None, parent_rows=0)
    assert_agree(routes(config, tmp_path, pinned_refused=False), "x", pa.int64())


def test_t1_reference_masked_at_one_to_a_populated_parent(tmp_path: Path) -> None:
    config = build(fixtures(tmp_path)["reference"], 50, 1.0, parent_rows=20)
    assert_agree(routes(config, tmp_path, pinned_refused=False), "x", pa.int64())


def one_row_lookup(tmp_path: Path, seed: int) -> dict[str, Any]:
    path = tmp_path / "ints.parquet"
    pq.write_table(pa.table({"v": [10, 20, 30]}), path)
    col = {"name": "x", "type": "lookup", "file": str(path), "null_probability": 0.5}
    return cfg([table("t", 1, [col])], seed=seed)


def test_t1_one_row_lookup_over_typed_ints_is_int64_whether_or_not_it_is_nulled(
    tmp_path: Path,
) -> None:
    nulled = set()
    for seed in range(1, 13):
        sub = tmp_path / str(seed)
        sub.mkdir()
        out = routes(one_row_lookup(sub, seed), sub, pinned_refused=True)
        assert_agree(out, "x", pa.int64())
        nulled.add(out["oracle"]["x"][0].as_py() is None)
    assert nulled == {True, False}


def test_t1_the_lookup_cell_needs_its_lookup_lists(tmp_path: Path) -> None:
    prepared, kwargs = parts(one_row_lookup(tmp_path, 1))
    lists = kwargs["lookup_lists"]
    assert admitted_types(prepared, lookup_lists=lists)["t"] == {"x": pa.int64()}
    assert admitted_types(prepared).get("t", {}) == {}


# T2: a reference copies the declared decimal of its parent


def test_t2_a_reference_to_a_decimal_has_the_parents_declared_type(tmp_path: Path) -> None:
    amount = {
        "name": "amount",
        "type": "categorical",
        "categories": [1.5],
        "output_type": "decimal(2)",
    }
    config = cfg([table("a", 4, [amount]), table("b", 6, [ref("amount", "a", "amount")])])
    want = pa.decimal128(38, 2)
    for name in ("a", "b"):
        sub = tmp_path / name
        sub.mkdir()
        out = routes(config, sub, name, pinned_refused=False)
        assert_agree(out, "amount", want)


# T3: a plan that stays on the whole-table route still types its admitted columns


@pytest.mark.parametrize("cell", ["zero_rows", "all_null"])
@pytest.mark.parametrize("kind", ["sequence", "categorical", "constant", "reference", "lookup"])
def test_t3_a_whole_table_plan_types_its_admitted_columns(
    tmp_path: Path, kind: str, cell: str
) -> None:
    fx = fixtures(tmp_path)[kind]
    rows, null_p = CELLS[cell]
    config = build(fx, rows, null_p)
    config["tables"][-1]["generate_columns"].append(dict(WHOLE_ONLY))
    prepared, kwargs = parts(config)
    lists = kwargs.get("lookup_lists")
    admission = classify_plan(prepared, lookup_lists=lists)
    assert admission.reason().endswith("family_declined:formula") or kind == "lookup"
    result = run_generation(prepared, batch_rows=7, legacy_kwargs=kwargs)
    assert result.mode != "streamed" and result.tables is not None
    got = result.tables["t"]
    types = admitted_types(prepared, lookup_lists=lists).get("t", {})
    assert "twice" not in types
    # A declined column has `arrow_type=None`, and `pa.array(values, type=None)` would infer.
    assert got.schema.field("twice").type == (pa.null() if rows == 0 else pa.int64())
    if kind == "lookup":
        own = next(c for c in admission.columns if c.column == "x")
        assert own.reason == ("lookup_empty_table" if rows == 0 else "lookup_all_null_output")
        assert "x" not in types
        return
    assert types["x"] == fx.literal
    assert got.schema.field("x").type == fx.literal


# T4: a chance-nulled column that happens to be all None keeps its type


def test_t4_a_one_row_categorical_is_text_whether_or_not_the_chance_nulls_it(
    tmp_path: Path,
) -> None:
    col = {"name": "x", "type": "categorical", "categories": ["a", "b"], "null_probability": 0.5}
    nulled = set()
    for seed in range(1, 13):
        sub = tmp_path / str(seed)
        sub.mkdir()
        out = routes(cfg([table("t", 1, [col])], seed=seed), sub, pinned_refused=False)
        assert_agree(out, "x", pa.string(), pinned_values=False)
        nulled.add(out["oracle"]["x"][0].as_py() is None)
    assert nulled == {True, False}
