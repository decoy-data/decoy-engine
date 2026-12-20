"""TYPE-ROUNDTRIP S2: a non-string `redact` literal keeps its type on the pandas routes (AT-12,
AT-15, AT-17, AT-17b, AT-10r, AT-18r).

The frame column the handler writes is what every later reader and the assembler read, so these
tests check the published type, the exact values and the frame dtype together.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.execution._chunked_group_key import _static_group_by_source_type
from decoy_engine.execution._strategies import _redact
from decoy_engine.execution._strategies._redact import RedactHandler
from decoy_engine.execution.out_of_core._mask import masked_output_type
from decoy_engine.kernel import redact_array
from decoy_engine.plan._types import ColumnSeed
from tests.parity._d1a_hash_data import column_seed
from tests.unit.execution.strategies import _shuffle_exact_support as sup

ROUTES = ["full", "sequential"]
SOURCE = pa.array([1.5, None, 2.5, float("nan")], pa.float64())
KEPT: list[tuple[Any, pa.DataType]] = [
    (0, pa.int64()),
    (-7, pa.int64()),
    (2**53 + 1, pa.int64()),
    (2**63 - 1, pa.int64()),
    (-(2**63), pa.int64()),
    (1.5, pa.float64()),
    (0.0, pa.float64()),
    (True, pa.bool_()),
    (False, pa.bool_()),
]
NOT_KEPT = ["X", float("nan"), None, 2**63, 2**64, ["x"]]


def rseed(literal: Any, **kw: Any) -> ColumnSeed:
    seed = column_seed("redact", namespace=None, provider_config=(("redact_with", literal),))
    return dataclasses.replace(seed, **kw)


def run_redact(table: pa.Table, literal: Any, route: str = "full") -> pa.Table:
    shape = sup.job({"T": table}, {}, extra={"T": {"c": rseed(literal)}})
    return sup.run(shape, route).outputs["T"]


def reprs(column: Any) -> list[str]:
    return [repr(v) for v in column.to_pylist()]


# AT-12 literal types


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize(("literal", "want"), KEPT, ids=[repr(k[0]) for k in KEPT])
def test_at12_a_kept_literal_publishes_its_own_type_and_exact_value(
    literal: Any, want: pa.DataType, route: str
) -> None:
    got = run_redact(sup.table_of(SOURCE), literal, route).column("c")
    assert got.type == want
    assert reprs(got) == [repr(literal), "None", repr(literal), "None"]
    got.validate(full=True)


@pytest.mark.parametrize("literal", NOT_KEPT, ids=repr)
def test_at12_a_literal_outside_the_rule_keeps_the_list_write(literal: Any) -> None:
    table = sup.table_of(SOURCE)
    try:
        masked = redact_array(pa.array(SOURCE, from_pandas=True), redact_with=literal)
        want = pa.Table.from_pandas(
            pd.DataFrame({"c": masked.to_pylist()}), preserve_index=False
        ).column("c")
    except Exception as exc:  # the run must fail the same way
        with pytest.raises(type(exc)):
            run_redact(table, literal)
        return
    got = run_redact(table, literal).column("c")
    assert got.type == want.type
    assert reprs(got) == reprs(want)


@pytest.mark.parametrize("literal", [lit for lit, _ in KEPT] + NOT_KEPT, ids=repr)
def test_at12_the_type_rule_and_its_three_callers_agree(literal: Any) -> None:
    kept = [repr(lit) for lit, _ in KEPT]
    assert _redact.redact_keeps_type(literal) is (repr(literal) in kept)
    if not _redact.redact_keeps_type(literal):
        return
    inferred = _redact.redact_output_type(literal)
    seed = rseed(literal)
    assert masked_output_type(seed, pa.float64()) == inferred
    node = SimpleNamespace(strategy="redact", plan_slice=seed)
    assert _static_group_by_source_type(node, pa.float64()) == inferred  # type: ignore[arg-type]


def test_at12_the_type_rule_values() -> None:
    assert _redact.redact_output_type(0) == pa.int64()
    assert _redact.redact_output_type(1.5) == pa.float64()
    assert _redact.redact_output_type(True) == pa.bool_()
    assert _redact.redact_output_type("X") == pa.string()


# AT-15 full frame and sequential


@pytest.mark.parametrize("route", ROUTES)
def test_at15_an_int_column_with_a_null_keeps_int64(route: str) -> None:
    got = run_redact(sup.table_of(pa.array([5, None, 7], pa.int64())), 0, route).column("c")
    assert got.type == pa.int64()
    assert got.to_pylist() == [0, None, 0]


@pytest.mark.parametrize("route", ROUTES)
def test_at15_a_required_double_with_nan_publishes_a_nullable_field(route: str) -> None:
    schema = pa.schema([pa.field("c", pa.float64(), nullable=False)])
    table = pa.table({"c": pa.array([float("nan"), 1.5])}, schema=schema)
    out = run_redact(table, 0, route)
    assert out.column("c").to_pylist() == [None, 0]
    assert out.schema.field("c").nullable
    out.validate(full=True)


@pytest.mark.parametrize("route", ROUTES)
def test_at15_a_bool_literal_on_an_int_column_publishes_bool(route: str) -> None:
    got = run_redact(sup.table_of(pa.array([1, None], pa.int64())), True, route).column("c")
    assert got.type == pa.bool_()
    assert got.to_pylist() == [True, None]


def test_at15_the_write_is_by_position_not_by_index_label() -> None:
    df = pd.DataFrame({"c": [5.0, None, 7.0]}, index=[10, 11, 12])
    ctx = SimpleNamespace(gate_positions=None, nested_outer_column="")
    out, _ = RedactHandler().run(df, "c", rseed(0), ctx)  # type: ignore[arg-type]
    assert str(out["c"].dtype) == "Int64"
    assert list(out.index) == [10, 11, 12]
    assert [repr(v) for v in out["c"].tolist()] == ["0", "<NA>", "0"]


# AT-17 / AT-17b guards


@pytest.mark.parametrize("route", ROUTES)
def test_at17_string_redact_on_an_all_null_column_keeps_the_null_type(route: str) -> None:
    out = run_redact(sup.table_of(pa.array([None, None], pa.string())), "X", route)
    assert out.column("c").type == pa.null()


GATED_WRITES = ("int64", ["0", "0", "None", "0", "0", "0", "0", "0"])


@pytest.mark.parametrize("route", ROUTES)
def test_at17b_a_gated_redact_writes_the_literal_type(route: str) -> None:
    c = pa.array([2**53 + 1, 5, None, 7, 11, 13, 17, 19], pa.int64())
    table = pa.table({"c": c, "flag": pa.array([1] * 8, pa.int64())})
    shape = sup.job({"T": table}, {}, extra={"T": {"c": rseed(0, when="flag == 1")}})
    got = sup.run(shape, route).outputs["T"].column("c")
    assert (str(got.type), reprs(got)) == GATED_WRITES


def test_a_nested_redact_keeps_the_earlier_json(tmp_path: Path) -> None:
    from tests.unit.execution.test_gated_string_on_numeric import _run_two

    col = {
        "name": "c",
        "strategy": "nested",
        "provider_config": {
            "target": "$.x",
            "strategy": "redact",
            "strategy_config": {"redact_with": 7},
        },
    }
    out = _run_two(tmp_path, pa.table({"c": pa.array(['{"x":"s"}', '{"x":null}'])}), [col])
    rows = out.column("c").to_pylist()
    # An integer redact_with stays an integer in the nested JSON (EXACT-PRODUCED-INTS E4).
    assert rows[0] == '{"x": 7}'
    assert '"x": null' in rows[1]


# AT-10r read-back, AT-18r field metadata


@pytest.mark.parametrize(
    ("source", "literal", "dtype"),
    [
        (pa.array([5, None, 7], pa.int64()), 0, "Int64"),
        (pa.array([1, None], pa.int64()), True, "boolean"),
        (pa.array([1.5, None], pa.float64()), 2.5, "float64"),
    ],
)
def test_at10r_the_parquet_output_reads_back_with_the_literal_dtype(
    tmp_path: Path, source: pa.Array, literal: Any, dtype: str
) -> None:
    out = run_redact(sup.table_of(source), literal)
    path = tmp_path / "out.parquet"
    pq.write_table(out, path)
    back = pq.read_table(path)
    assert back.schema.field("c").type == out.schema.field("c").type
    assert str(back.to_pandas()["c"].dtype) == dtype


def test_at18r_source_field_metadata_does_not_reach_the_redacted_column() -> None:
    field = pa.field("c", pa.int64(), metadata={"canary": "zq-raw-sample-value"})
    table = pa.table({"c": pa.array([5, None], pa.int64())}, schema=pa.schema([field]))
    out = run_redact(table, 0)
    assert "zq-raw-sample-value" not in str(out.schema)
    assert not out.schema.field("c").metadata
