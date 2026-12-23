"""A nullable scalar integer source column reaches masking exact (EXACT-PRODUCED-INTS E8).

`Table.to_pandas()` turns an integer column that holds a null into float64, which rounds above
2**53 before any expression runs. The masking ingress now re-reads every scalar integer field with
a null through the per-type nullable dtype, whether or not a relationship names it.

The public oracle is text: an expression that prints the integer's decimal spelling is red on a
rounded source (`9007199254740992`), so fixing only the output conversion cannot turn it green.
All values are synthetic.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._fk_keys import LosslessInts, to_pandas_fk_safe
from decoy_engine.execution.pipeline import _sequential_fit
from tests.unit.execution import _c5c_a_support as sup

BIG = 2**53 + 1
U64_MAX = 2**64 - 1


def _run(source: pa.Table, **by_column: tuple[str, dict[str, Any]]) -> pa.Table:
    """Run each named column's strategy over `source`; other columns pass through."""
    seeds = {
        name: sup.seed_of(*by_column[name][:1], **by_column[name][1])
        if name in by_column
        else sup.seed_of("passthrough")
        for name in source.column_names
    }
    return sup.run(sup.plan_of(seeds), source).outputs["t"]


def _table(values: Any, type_: pa.DataType | None = None) -> pa.Table:
    column = (
        values if isinstance(values, pa.ChunkedArray) else pa.array(values, type_ or pa.int64())
    )
    return pa.table({"c": column, "s": column})


class TestPublicDelivery:
    def test_an_ungated_formula_reads_the_exact_integer(self) -> None:
        out = _run(_table([BIG, None, 7]), c=("formula", {"formula": "str(value)", "column": "c"}))
        assert out.column("c").to_pylist() == [str(BIG), None, "7"]

    def test_a_derived_sibling_reads_the_exact_integer(self) -> None:
        out = _run(_table([BIG, None, 7]), c=("derived", {"expression": 'concat(s, "")'}))
        assert out.column("c").to_pylist() == [str(BIG), None, "7"]

    def test_a_derived_sibling_reads_uint64_max_beside_a_null(self) -> None:
        out = _run(
            _table([U64_MAX, None, 7], pa.uint64()),
            c=("derived", {"expression": 'concat(s, "")'}),
        )
        assert out.column("c").to_pylist() == [str(U64_MAX), None, "7"]

    def test_a_null_free_control_is_exact_without_the_reread(self) -> None:
        out = _run(_table([BIG, 2, 3]), c=("derived", {"expression": 'concat(s, "")'}))
        assert out.column("c").to_pylist() == [str(BIG), "2", "3"]

    def test_a_null_in_a_later_chunk_is_read_exact(self) -> None:
        chunks = pa.chunked_array(
            [pa.array([BIG, 3], pa.int64()), pa.array([None, BIG + 2], pa.int64())]
        )
        out = _run(_table(chunks), c=("derived", {"expression": 'concat(s, "")'}))
        assert out.column("c").to_pylist() == [str(BIG), "3", None, str(BIG + 2)]

    def test_a_passthrough_of_the_nullable_column_keeps_its_type_and_value(self) -> None:
        out = _run(_table([BIG, None, 7]))
        assert out.column("s").type == pa.int64()
        assert out.column("s").to_pylist() == [BIG, None, 7]


class TestIngress:
    def test_a_nullable_int64_field_no_relationship_names_is_read_exact(self) -> None:
        frame = to_pandas_fk_safe(pa.table({"c": pa.array([BIG, None, 7], pa.int64())}), set())
        assert str(frame["c"].dtype) == "Int64"
        assert [None if pd.isna(v) else int(v) for v in frame["c"]] == [BIG, None, 7]

    @pytest.mark.parametrize(
        ("arrow_type", "pandas_dtype", "value"),
        [
            (pa.uint64(), "UInt64", U64_MAX),
            (pa.uint8(), "UInt8", 255),
            (pa.int8(), "Int8", -128),
            (pa.int32(), "Int32", 2**31 - 1),
        ],
    )
    def test_each_width_and_signedness_keeps_its_own_dtype(
        self, arrow_type: pa.DataType, pandas_dtype: str, value: int
    ) -> None:
        frame = to_pandas_fk_safe(pa.table({"c": pa.array([value, None], arrow_type)}), set())
        assert str(frame["c"].dtype) == pandas_dtype
        assert int(frame["c"].iloc[0]) == value

    def test_a_null_only_column_is_a_nullable_integer(self) -> None:
        frame = to_pandas_fk_safe(pa.table({"c": pa.array([None, None], pa.int64())}), set())
        assert str(frame["c"].dtype) == "Int64"
        assert frame["c"].isna().all()

    def test_a_null_free_integer_column_is_not_reread(self) -> None:
        frame = to_pandas_fk_safe(pa.table({"c": pa.array([BIG, 2, 3], pa.int64())}), set())
        assert frame["c"].dtype == "int64"

    def test_a_genuine_float_source_stays_float(self) -> None:
        frame = to_pandas_fk_safe(pa.table({"c": pa.array([1.5, None], pa.float64())}), set())
        assert frame["c"].dtype == "float64"

    def test_a_named_null_free_key_still_reads_through_the_nullable_dtype(self) -> None:
        frame = to_pandas_fk_safe(pa.table({"c": pa.array([1, 2], pa.int64())}), {"c"})
        assert str(frame["c"].dtype) == "Int64"

    @pytest.mark.parametrize("projected_away_without_numpy_type", [False, True])
    def test_a_stored_index_field_does_not_come_back_as_a_column(
        self, projected_away_without_numpy_type: bool
    ) -> None:
        source = pd.DataFrame(
            {"c": pd.array([BIG, None], dtype="Int64"), "x": [1, 2]},
            index=pd.Index(pd.array([5, None], dtype="Int64"), name="k"),
        )
        table = pa.Table.from_pandas(source)
        if projected_away_without_numpy_type:
            # The footer keeps a descriptor for `x`, which the table no longer holds and which is
            # malformed. Conversion drops it first, so the footer stays usable and `k` stays the index.
            blob = json.loads(table.schema.metadata[b"pandas"])
            del next(e for e in blob["columns"] if e["field_name"] == "x")["numpy_type"]
            table = table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})
            table = table.drop_columns(["x"])
        else:
            table = table.drop_columns(["x"])
        frame = to_pandas_fk_safe(table, set())
        assert list(frame.columns) == ["c"]
        assert frame.index.name == "k"
        assert str(frame["c"].dtype) == "Int64"
        assert int(frame["c"].iloc[0]) == BIG
        out = _run(
            table.select(["c"]).replace_schema_metadata(table.schema.metadata),
            c=("passthrough", {}),
        )
        assert out.column("c").to_pylist() == [BIG, None]

    def test_the_union_is_computed_when_no_column_is_named(self) -> None:
        table = pa.table({"a": pa.array([1, None], pa.int64()), "b": pa.array([1, 2], pa.int64())})
        frame = to_pandas_fk_safe(table, [])
        assert (str(frame["a"].dtype), str(frame["b"].dtype)) == ("Int64", "int64")


def _with_footer(table: pa.Table, blob: dict[str, Any]) -> pa.Table:
    return table.replace_schema_metadata({b"pandas": json.dumps(blob).encode()})


class TestFooterAgreesWithConverter:
    """The selector reads the footer as the converter does: a footer it discards names no index."""

    def test_an_index_footer_without_columns_leaves_the_field_a_data_column(self) -> None:
        table = _with_footer(_table([BIG, None, 7]), {"index_columns": ["c"]})
        out = _run(table, c=("formula", {"formula": "str(value)", "column": "c"}))
        assert out.column("c").to_pylist() == [str(BIG), None, "7"]

    def test_a_null_index_columns_footer_does_not_raise(self) -> None:
        table = _with_footer(_table([BIG, None, 7]), {"columns": [], "index_columns": None})
        out = _run(table, c=("formula", {"formula": "str(value)", "column": "c"}))
        assert out.column("c").to_pylist() == [str(BIG), None, "7"]


class TestPricingIncludesTheReread:
    """The resident floor is pinned in test_full_frame_pricing_selector.py."""

    def test_the_sequential_floor_prices_every_null_bearing_integer(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        table = pa.table({"c": pa.array([BIG, None, 7], pa.int64()), "k": [1, 2, 3]})
        seen: list[Any] = []
        real = _sequential_fit.caller_table_spec

        def spy(t: pa.Table, **kw: Any) -> Any:
            seen.append(set(kw["exact_ints"]))
            return real(t, **kw)

        monkeypatch.setattr(_sequential_fit.rf, "kill_ceiling", lambda: 1 << 40)
        monkeypatch.setattr(_sequential_fit.rf, "ctx_lossless", lambda _c: LosslessInts({}, {}, {}))
        monkeypatch.setattr(_sequential_fit, "caller_table_spec", spy)
        monkeypatch.setattr(_sequential_fit, "_targets", lambda _c: ())
        ctx = SimpleNamespace(caller_sources={"t": table})
        _sequential_fit.gather_sequential_fit(ctx)  # type: ignore[arg-type]
        assert seen == [{"c"}]
