"""The gated write at its edges: fresh all-null columns, exact integers, uint64 and wide text.

Fixtures hold a synthetic marker where a masked source value would sit, so a leak through a
category, a dictionary or a refusal message fails the test.
"""

from __future__ import annotations

import ast
import inspect
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import _arrow_types
from decoy_engine.execution import _gated_string_guard
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._fk_keys import lossless_int_columns, lossless_int_columns_from_config
from decoy_engine.execution._gated_string_guard import gated_column
from decoy_engine.execution.pipeline._source_types import table_from_pandas_keeping_source_types
from decoy_engine.execution.work_order.commits import stitch_rows
from decoy_engine.execution.work_order.exact_outputs import ExactColumn
from tests.unit.execution import _c8_iii_c_support as sup
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution.test_gated_secondary_output_exact_int import _joint
from tests.unit.execution.test_gated_string_on_numeric import _formula_col, _run_two

_MARKER = "private-marker"
_BIG = 2**53 + 1
_PASS = {"name": "g", "strategy": "passthrough"}


def _write(current: pd.Series, produced: list[Any], positions: list[int], n: int) -> Any:
    return gated_column(
        current,
        pd.Series(produced),
        np.array(positions, dtype=np.int64),
        n,
        table="t",
        column="c",
        strategy="formula",
    )


def _run_col(tmp_path: Path, values: pa.Array, col: dict[str, Any]) -> pa.ChunkedArray:
    table = pa.table({"c": values, "g": list(range(1, len(values) + 1))})
    return _run_two(tmp_path, table, [col, _PASS]).column("c")


def _dictionaries(column: pa.ChunkedArray) -> list[list[Any]]:
    return [c.dictionary.to_pylist() for c in column.chunks if pa.types.is_dictionary(c.type)]


class TestAllNullWriteIsFresh:
    def test_categorical_categories_do_not_survive_in_the_guard(self) -> None:
        current = pd.Series(pd.Categorical([_MARKER, None]))
        out = pd.Series(_write(current, [None], [0], 2))
        assert out.isna().all()
        assert _MARKER not in out.astype(object).tolist()
        assert not isinstance(out.dtype, pd.CategoricalDtype) or len(out.cat.categories) == 0

    def test_dictionary_source_leaves_no_marker_in_the_output_dictionary(
        self, tmp_path: Path
    ) -> None:
        col = {
            "name": "c",
            "strategy": "redact",
            "when": "g == 1",
            "provider_config": {"redact_with": None},
        }
        out = _run_col(tmp_path, pa.array([_MARKER, None]).dictionary_encode(), col)
        assert out.to_pylist() == [None, None]
        assert all(_MARKER not in d for d in _dictionaries(out))


def _dictionary_series(values: list[Any], dictionary: list[str]) -> pd.Series:
    """An Arrow dictionary column. `values` index into `dictionary`; None is a null row."""
    codes = pa.array([None if v is None else dictionary.index(v) for v in values], pa.int32())
    array = pa.DictionaryArray.from_arrays(codes, pa.array(dictionary))
    return pd.Series(pd.arrays.ArrowExtensionArray(pa.chunked_array([array])))


def _current(kind: str) -> pd.Series:
    values = [_MARKER, "keep", None]
    if kind == "categorical":
        return pd.Series(pd.Categorical(values))
    return _dictionary_series(values, [_MARKER, "keep"])


def _produced(kind: str, count: int) -> pd.Series:
    if kind == "null":
        return pd.Series([None] * count, dtype=object)
    if kind == "value":
        return pd.Series(["new"] * count, dtype=object)
    # A produced dictionary whose dictionary holds an entry no row uses.
    return _dictionary_series(["new"] * count, ["new", _MARKER])


def _arrow_of(out: Any) -> pa.ChunkedArray:
    array = pa.Array.from_pandas(pd.Series(out))
    return array if isinstance(array, pa.ChunkedArray) else pa.chunked_array([array])


class TestDictionaryNeverReachesTheOutput:
    @pytest.mark.parametrize("current_kind", ["categorical", "arrow_dictionary"])
    @pytest.mark.parametrize("produced_kind", ["null", "value", "marker_dictionary"])
    @pytest.mark.parametrize("positions", [[0], [0, 1, 2]], ids=["partial", "all_rows"])
    def test_marker_matrix(
        self, current_kind: str, produced_kind: str, positions: list[int]
    ) -> None:
        out = gated_column(
            _current(current_kind),
            _produced(produced_kind, len(positions)),
            np.array(positions, dtype=np.int64),
            3,
            table="t",
            column="c",
            strategy="redact",
        )
        column = _arrow_of(out)
        assert not any(pa.types.is_dictionary(c.type) for c in column.chunks)
        assert _MARKER not in column.to_pylist()
        head = None if produced_kind == "null" else "new"
        kept = [_MARKER, "keep", None]
        expected = [head if row in positions else kept[row] for row in range(3)]
        assert column.to_pylist() == expected

    def test_a_nested_dictionary_is_refused_value_free(self) -> None:
        values = pa.DictionaryArray.from_arrays(
            pa.array([0, 1], pa.int32()), pa.array([_MARKER, "keep"])
        )
        nested = pa.ListArray.from_arrays(pa.array([0, 1, 2], pa.int32()), values)
        current = pd.Series(pd.arrays.ArrowExtensionArray(pa.chunked_array([nested])))
        with pytest.raises(ExecutionError) as exc:
            _write(current, [None], [0], 2)
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"
        assert _MARKER not in str(exc.value)
        assert exc.value.__cause__ is None and exc.value.__context__ is None

    def test_mixed_kinds_in_the_selected_rows_are_refused_value_free(self) -> None:
        current = pd.Series([_MARKER, 5, None], dtype=object)
        with pytest.raises(ExecutionError) as exc:
            _write(current, [None, None], [0, 1], 3)
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"
        assert _MARKER not in str(exc.value)
        assert exc.value.__cause__ is None and exc.value.__context__ is None


class TestNullableIntegerTarget:
    def test_retained_value_beyond_2_53_survives_a_gated_write(self, tmp_path: Path) -> None:
        out = _run_col(tmp_path, pa.array([5, _BIG, None], pa.int64()), _formula_col("1", "g == 1"))
        assert out.type == pa.int64()
        assert out.to_pylist() == [1, _BIG, None]

    def test_the_target_and_its_secondary_outputs_ingest_exactly(self, tmp_path: Path) -> None:
        source = pa.table(
            {
                "id": ["a", "b"],
                "city": ["x", "y"],
                "population": pa.array([_BIG, None], pa.int64()),
            }
        )
        cols = [{"name": "id", "strategy": "passthrough"}, _joint("id == 'a'")]
        cols.append({"name": "population", "strategy": "passthrough"})
        cfg, _sources = mt.build_job(tmp_path, {"t": (cols, source)})
        plan, graph, _ns, registry = sup.compile_job(cfg)
        assert "population" in lossless_int_columns(plan, registry, graph).for_table("t", source)

    def test_unified_admission_set_names_the_gated_target(self) -> None:
        source = pa.table({"c": pa.array([1, None], pa.int64()), "g": [1, 2]})
        config = {"tables": [{"name": "t", "columns": [{"name": "c", "when": "g == 1"}]}]}
        assert "c" in lossless_int_columns_from_config(config, "t", source)


class TestUint64:
    def test_a_narrower_retained_integer_is_widened_exactly(self) -> None:
        out = _write(pd.Series(np.array([1, 2], dtype="int8")), [1000], [0], 2)
        assert [int(v) for v in out] == [1000, 2]
        assert pa.array(out).type == pa.int16() or pa.array(out).type == pa.int64()

    def test_signed_produced_keeps_the_unsigned_column(self) -> None:
        out = _write(pd.Series(np.array([3, 9], dtype="uint64")), [1], [0], 2)
        assert [int(v) for v in out] == [1, 9]
        assert pa.array(out).type == pa.uint64()

    def test_values_no_integer_type_holds_are_refused(self) -> None:
        current = pd.Series(np.array([2**64 - 1, 9], dtype="uint64"))
        with pytest.raises(ExecutionError) as exc:
            _write(current, [-1], [1], 2)
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"


class TestWideText:
    def test_text_past_32_bit_offsets_is_written_not_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        limit = 64
        monkeypatch.setattr(_arrow_types, "_OFFSET_LIMIT", limit)
        real = pa.concat_arrays

        def strict(arrays: Any) -> Any:
            arrays = list(arrays)
            if arrays and pa.types.is_string(arrays[0].type):
                if sum(_arrow_types._span_bytes(a) for a in arrays) > limit:
                    raise pa.ArrowInvalid("offset overflow")
            return real(arrays)

        monkeypatch.setattr(pa, "concat_arrays", strict)
        current = pd.Series(["a" * 30, "b" * 30, "c" * 2], dtype=object)
        out = _write(current, ["z" * 50], [0], 3)
        assert [len(v) for v in pd.Series(out)] == [50, 30, 2]


class TestWideTextAcrossChunks:
    """A resident Arrow column that is already several chunks keeps them: nothing combines it."""

    @staticmethod
    def _strict(monkeypatch: pytest.MonkeyPatch, limit: int) -> None:
        monkeypatch.setattr(_arrow_types, "_OFFSET_LIMIT", limit)
        real = pa.concat_arrays

        def strict(arrays: Any) -> Any:
            arrays = list(arrays)
            first = arrays[0].type if arrays else None
            if first is not None and (pa.types.is_string(first) or pa.types.is_binary(first)):
                if sum(_arrow_types._span_bytes(a) for a in arrays) > limit:
                    raise pa.ArrowInvalid("offset overflow")
            return real(arrays)

        monkeypatch.setattr(pa, "concat_arrays", strict)

    @staticmethod
    def _column(arrow_type: pa.DataType, make: Any) -> pd.Series:
        chunks = [
            pa.array([make("a", 30), make("b", 30)], arrow_type),
            pa.array([make("c", 30), None], arrow_type),
        ]
        return pd.Series(pd.arrays.ArrowExtensionArray(pa.chunked_array(chunks)))

    @staticmethod
    def _check(out: Any, expected: list[Any], limit: int) -> None:
        column = _arrow_of(out)
        assert column.to_pylist() == expected
        assert all(_arrow_types._span_bytes(c) <= limit for c in column.chunks)

    @pytest.mark.parametrize("arrow_type", [pa.string(), pa.binary()], ids=["text", "binary"])
    def test_partial_write(self, monkeypatch: pytest.MonkeyPatch, arrow_type: pa.DataType) -> None:
        make = (
            (lambda ch, n: ch * n)
            if arrow_type == pa.string()
            else (lambda ch, n: (ch * n).encode())
        )
        self._strict(monkeypatch, 64)
        out = _write(self._column(arrow_type, make), [make("z", 5)], [1], 4)
        self._check(out, [make("a", 30), make("z", 5), make("c", 30), None], 64)

    def test_all_null_write(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._strict(monkeypatch, 64)
        out = _write(self._column(pa.string(), lambda ch, n: ch * n), [None] * 4, [0, 1, 2, 3], 4)
        self._check(out, [None] * 4, 64)

    def test_all_rows_write(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self._strict(monkeypatch, 64)
        out = _write(
            self._column(pa.string(), lambda ch, n: ch * n), ["z" * 20] * 4, [0, 1, 2, 3], 4
        )
        self._check(out, ["z" * 20] * 4, 64)


def _calls(source: str) -> list[tuple[str, str, int]]:
    """Every call as (name called, enclosing function, line). Import aliases resolve to the name."""
    tree = ast.parse(source)
    alias = {
        a.asname: a.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom)
        for a in n.names
        if a.asname
    }
    found: list[tuple[str, str, int]] = []

    def visit(node: ast.AST, scope: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            scope = node.name
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            found.append((alias.get(name, name), scope, node.lineno))
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, "")
    return found


_BANNED = {"combine_chunks", "to_pandas", "to_pylist", "concat_tables"}


def _violations(source: str) -> list[str]:
    out = []
    for name, scope, _line in _calls(source):
        if name in _BANNED:
            out.append(name)
        if name == "from_pandas" and scope != "_plain":
            out.append(name)
        if name == "concat_arrays" and scope != "_scatter":
            out.append(name)
    return out


class TestGuardTouchesNoWholeColumn:
    @pytest.mark.parametrize(
        "source",
        [
            "def f(x):\n    return x.combine_chunks()",
            "def f(x):\n    return x.to_pandas()",
            "def f(x):\n    return x.to_pylist()",
            "def f(x):\n    return pa.concat_tables([x])",
            "from pyarrow import concat_tables as ct\ndef f(x):\n    return ct([x])",
            "def f(x):\n    return pa.Array.from_pandas(x)",
            "def f(x):\n    return pa.concat_arrays([x])",
            "def _plain(x):\n    return pa.concat_arrays([x])",
            "from pyarrow import concat_arrays as ca\ndef g(x):\n    return ca([x])",
        ],
    )
    def test_the_scan_catches_each_spelling(self, source: str) -> None:
        assert _violations(source)

    def test_the_scan_allows_the_two_owners(self) -> None:
        owners = (
            "def _plain(x):\n    return pa.Array.from_pandas(x)\n"
            "def _scatter(x):\n    return pa.concat_arrays([x])"
        )
        assert _violations(owners) == []

    def test_the_guard_module_has_none(self) -> None:
        assert _violations(inspect.getsource(_gated_string_guard)) == []


class TestSharedResourceRethrow:
    def test_both_conversion_directions_use_one_rethrow(self) -> None:
        from decoy_engine.execution.pipeline import _source_types
        from decoy_engine.internal import pandas_compat

        assert _source_types.raise_if_resource is pandas_compat.raise_if_resource

    def test_a_memory_failure_is_raised_value_free_and_unchained(self) -> None:
        from decoy_engine.execution.pipeline._source_types import _converted

        def convert() -> pa.Table:
            raise pa.ArrowMemoryError(_MARKER)

        with pytest.raises(pa.ArrowMemoryError) as exc:
            _converted(pd.DataFrame({"a": [1]}), convert)
        assert _MARKER not in str(exc.value)
        assert exc.value.__cause__ is None and exc.value.__context__ is None


class TestProofDecidesTheTarget:
    def test_integer_redact_with_a_selected_null_stays_integer(self, tmp_path: Path) -> None:
        col = {
            "name": "c",
            "strategy": "redact",
            "when": "g <= 2",
            "provider_config": {"redact_with": 7},
        }
        out = _run_col(tmp_path, pa.array([5, None, 9], pa.int64()), col)
        assert out.type == pa.int64()
        assert out.to_pylist() == [7, None, 9]

    def test_decimal256_passthrough_of_one_row_returns_the_column(self, tmp_path: Path) -> None:
        from decimal import Decimal

        wide = Decimal("9" * 40)
        values = pa.array([Decimal(1), wide], pa.decimal256(40, 0))
        col = {"name": "c", "strategy": "passthrough", "when": "g == 1"}
        out = _run_col(tmp_path, values, col)
        assert out.type == pa.decimal256(40, 0)
        assert out.to_pylist() == [Decimal(1), wide]

    def test_a_pair_no_rule_names_is_decided_by_the_proof(self) -> None:
        from decimal import Decimal

        current = pd.Series(pa.array([Decimal(1), Decimal(2)], pa.decimal128(10, 0)).to_pandas())
        produced = pd.Series([Decimal(5)], dtype=object)
        out = gated_column(
            current,
            produced,
            np.array([0], dtype=np.int64),
            2,
            table="t",
            column="c",
            strategy="formula",
        )
        assert [int(v) for v in out] == [5, 2]

    def test_a_fractional_float_beside_retained_integers_refuses_value_free(self) -> None:
        with pytest.raises(ExecutionError) as exc:
            _write(pd.Series(np.array([1, 2], dtype="int64")), [7.5], [0], 2)
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"
        assert "7.5" not in str(exc.value)

    def test_a_whole_float_literal_keeps_the_integer_column(self) -> None:
        out = _write(pd.Series(np.array([1, 2], dtype="int64")), [7.0], [0], 2)
        assert pa.array(out).type == pa.int64()
        assert pa.array(out).to_pylist() == [7, 2]

    def test_negative_zero_beside_retained_integers_refuses_value_free(self) -> None:
        with pytest.raises(ExecutionError) as exc:
            _write(pd.Series(np.array([1, 2], dtype="int64")), [-0.0], [0], 2)
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"
        assert "0.0" not in str(exc.value)

    def test_negative_zero_beside_retained_floats_keeps_its_sign(self) -> None:
        out = _write(pd.Series(np.array([1.0, 2.0])), [-0.0], [0], 2)
        got = pa.array(out)
        assert got.type == pa.float64()
        assert math.copysign(1, got.to_pylist()[0]) == -1

    def test_an_empty_child_beside_a_typed_list_keeps_its_refusal(self, tmp_path: Path) -> None:
        values = pa.array([[1], [2]], pa.list_(pa.int64()))
        for expr in ("[]", "[None]"):
            with pytest.raises(ExecutionError) as exc:
                _run_col(tmp_path, values, _formula_col(expr, "g == 1"))
            assert exc.value.code == "gated_string_output_on_numeric_unsupported"
            assert "None" not in str(exc.value)

    def test_whole_floats_beside_retained_integers_keep_the_integer_column(self) -> None:
        current = pd.Series(pd.array([3, None, 2**53 + 1, 5], dtype="Int64"))
        out = _write(current, [float("nan"), 128.0], [1, 3], 4)
        assert pa.array(out).type == pa.int64()
        assert pa.array(out).to_pylist() == [3, None, 2**53 + 1, 128]

    def test_a_produced_unsigned_type_is_offered_beside_retained_signed(self) -> None:
        current = pd.Series(np.array([1, 2], dtype="int64"))
        out = _write(current, [2**63 + 5], [0], 2)
        assert pa.array(out).type == pa.uint64()
        assert pa.array(out).to_pylist() == [2**63 + 5, 2]

    def test_an_out_of_range_value_refuses_value_free(self) -> None:
        big = 2**70
        with pytest.raises(ExecutionError) as exc:
            _write(pd.Series(np.array([1, 2], dtype="int64")), [big], [0], 2)
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"
        assert str(big) not in str(exc.value)

    def test_the_target_list_starts_with_the_retained_then_produced_type(self) -> None:
        got = _gated_string_guard._targets(pa.decimal256(40, 0), pa.decimal128(1, 0))
        assert got[:2] == (pa.decimal256(40, 0), pa.decimal128(1, 0))
        assert _gated_string_guard._targets(pa.int64(), pa.int64()) == (pa.int64(),)
        assert _gated_string_guard._targets(pa.float32(), pa.int64()) == (
            pa.float32(),
            pa.float64(),
        )
        assert _gated_string_guard._targets(pa.list_(pa.int64()), pa.list_(pa.string())) == ()

    def test_float32_takes_an_integer_only_float64_holds(self, tmp_path: Path) -> None:
        col = {
            "name": "c",
            "strategy": "redact",
            "when": "g <= 2",
            "provider_config": {"redact_with": 16777217},
        }
        out = _run_col(tmp_path, pa.array([0.5, None, 1.5], pa.float32()), col)
        assert out.type == pa.float64()
        assert out.to_pylist() == [16777217.0, None, 1.5]

    def test_float32_keeps_its_type_when_the_integer_fits(self, tmp_path: Path) -> None:
        col = {
            "name": "c",
            "strategy": "redact",
            "when": "g <= 2",
            "provider_config": {"redact_with": 7},
        }
        out = _run_col(tmp_path, pa.array([0.5, None, 1.5], pa.float32()), col)
        assert out.type == pa.float32()

    def test_a_decimal_fraction_beside_a_40_digit_decimal_widens(self, tmp_path: Path) -> None:
        from decimal import Decimal

        wide = Decimal("9" * 40)
        values = pa.array([Decimal(1), wide], pa.decimal256(40, 0))
        out = _run_col(tmp_path, values, _formula_col("value / 2", "g == 1"))
        assert out.type == pa.decimal256(41, 1)
        assert out.to_pylist() == [Decimal("0.5"), wide]

    def test_a_list_never_changes_its_inner_kind(self, tmp_path: Path) -> None:
        values = pa.array([[1], [2]], pa.list_(pa.int64()))
        with pytest.raises(ExecutionError) as exc:
            _run_col(tmp_path, values, _formula_col("['7']", "g == 1"))
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"
        assert "7" not in str(exc.value)
        assert exc.value.__cause__ is None
        assert exc.value.__context__ is None

    def test_a_list_of_a_narrower_integer_is_kept(self) -> None:
        current = pd.Series(
            pd.arrays.ArrowExtensionArray(pa.array([[1], [2]], pa.list_(pa.int32())))
        )
        produced = pd.Series([[7]], dtype=object)
        out = gated_column(
            current,
            produced,
            np.array([0], dtype=np.int64),
            2,
            table="t",
            column="c",
            strategy="formula",
        )
        assert pa.array(out).type == pa.list_(pa.int32())
        assert pa.array(out).to_pylist() == [[7], [2]]

    def test_a_struct_never_renames_a_field(self) -> None:
        a = pa.struct([("a", pa.int64())])
        b = pa.struct([("b", pa.int64())])
        assert _gated_string_guard._targets(a, b) == ()


# A nested merge keeps the complete column it proved. Pandas converts every child of a list or a
# struct together, so a null child beside a large integer would round it, and a positional
# assignment of object cells would let inference pick another type. The frame keeps the cells.

_LIST = pa.list_(pa.int64())


def _gated(
    current: pd.Series, produced: list[Any], positions: list[int], n: int
) -> _gated_string_guard.GatedWrite:
    return _gated_string_guard.gated_write(
        current,
        pd.Series(produced),
        np.array(positions, dtype=np.int64),
        n,
        table="t",
        column="c",
        strategy="formula",
    )


class _Spy:
    """Counts the guard's conversions through `arrow_to_series`."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.calls: list[dict[str, Any]] = []

    def __call__(self, array: Any, **kw: Any) -> Any:
        self.calls.append(kw)
        return self.real(array, **kw)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> _Spy:
    found = _Spy(_gated_string_guard.arrow_to_series)
    monkeypatch.setattr(_gated_string_guard, "arrow_to_series", found)
    return found


class TestNestedColumnKeepsItsProof:
    def test_n1_a_null_child_beside_a_large_integer_publishes_exact_integers(
        self, tmp_path: Path
    ) -> None:
        out = _run_col(
            tmp_path, pa.array([[1], [_BIG]], _LIST), _formula_col("[1, None]", "g == 1")
        )
        assert (out.type, out.to_pylist()) == (_LIST, [[1, None], [_BIG]])

    def test_n2_the_selected_row_may_be_the_second(self, tmp_path: Path) -> None:
        out = _run_col(
            tmp_path, pa.array([[_BIG], [1]], _LIST), _formula_col("[None, 1]", "g == 2")
        )
        assert (out.type, out.to_pylist()) == (_LIST, [[_BIG], [None, 1]])

    def test_n3_small_integers_keep_the_integer_child_type(self, tmp_path: Path) -> None:
        out = _run_col(tmp_path, pa.array([[1], [2]], _LIST), _formula_col("[1, None]", "g == 1"))
        assert (out.type, out.to_pylist()) == (_LIST, [[1, None], [2]])

    def test_n4_a_large_list_source_publishes_the_type_base_publishes(self, tmp_path: Path) -> None:
        # Measured on base f18b46d23: the outer type leaves as `list`, as the intake reads it.
        values = pa.array([[1], [_BIG]], pa.large_list(pa.int64()))
        out = _run_col(tmp_path, values, _formula_col("[1, None]", "g == 1"))
        assert out.type == pa.list_(pa.int64())
        assert out.to_pylist() == [[1, None], [_BIG]]

    def test_n5_object_structs_keep_the_integer_field(self) -> None:
        current = pd.Series([{"a": _BIG}, {"a": 7}, {"a": 8}], dtype=object)
        out = _gated(current, [{"a": 1}, {"a": None}], [1, 2], 3)
        want = [{"a": _BIG}, {"a": 1}, {"a": None}]
        assert out.proof is not None
        assert out.proof.type == pa.struct([("a", pa.int64())])
        assert out.proof.to_pylist() == want
        assert list(out.frame) == want

    def test_n6_the_frame_holds_the_cells_it_was_given(self) -> None:
        retained = np.array([1, 2], dtype="int64")
        cell = [9]
        current = pd.Series([retained, np.array([3], dtype="int64")], dtype=object)
        frame = pd.DataFrame({"c": current})
        proof = stitch_rows(
            frame, "c", pd.Series([cell]), np.array([1], dtype=np.int64), table="t", strategy="f"
        )
        assert proof is not None and proof.to_pylist() == [[1, 2], [9]]
        assert frame["c"].iloc[0] is retained
        assert frame["c"].iloc[1] is cell

    @pytest.mark.parametrize(
        ("rows", "new", "want"),
        [
            ([[1], [2]], [[3, None]], [[3, None], [2]]),
            ([{"a": 1}, {"a": 2}], [{"a": 3}], [{"a": 3}, {"a": 2}]),
            ([[[1]], [[2]]], [[[3]]], [[[3]], [[2]]]),
            ([[{"a": 1}], [{"a": 2}]], [[{"a": 3}]], [[{"a": 3}], [{"a": 2}]]),
        ],
        ids=["list", "struct", "list_of_list", "list_of_struct"],
    )
    def test_n7_an_unclaimed_object_column_is_never_converted(
        self, spy: _Spy, rows: list[Any], new: list[Any], want: list[Any]
    ) -> None:
        out = _gated(pd.Series(rows, dtype=object), new, [0], 2)
        assert spy.calls == []
        assert out.proof is not None and out.proof.to_pylist() == want

    def test_n7_an_extension_array_over_a_list_is_never_converted(self, spy: _Spy) -> None:
        merged = pa.chunked_array(
            [pa.ExtensionArray.from_storage(_ListExt(), pa.array([[1], [2]], _LIST))]
        )
        out = self._install(merged)
        assert spy.calls == []
        assert out.proof is not None and out.proof.type == _ListExt()

    def test_n7_a_run_end_encoded_array_with_list_values_is_never_converted(
        self, spy: _Spy
    ) -> None:
        ree = pa.RunEndEncodedArray.from_arrays(
            pa.array([1, 2], pa.int32()), pa.array([[1], [2]], _LIST)
        )
        out = self._install(pa.chunked_array([ree]))
        assert spy.calls == []
        assert out.proof is not None and out.proof.type == ree.type

    @staticmethod
    def _install(merged: pa.ChunkedArray) -> _gated_string_guard.GatedWrite:
        side = _gated_string_guard._Side(np.dtype(object), _LIST, True)
        return _gated_string_guard._installed(
            merged, [side, side], lambda: np.array([[1], [2]], dtype=object)
        )

    def test_n7_a_live_matching_arrow_dtype_takes_the_mapped_conversion_once(
        self, spy: _Spy
    ) -> None:
        narrow = pa.list_(pa.int32())
        current = pd.Series(pd.arrays.ArrowExtensionArray(pa.array([[1], [2]], narrow)))
        out = _gated(current, [[7]], [0], 2)
        assert len(spy.calls) == 1
        assert spy.calls[0]["types_mapper"](narrow) == pd.ArrowDtype(narrow)
        assert out.frame.dtype == pd.ArrowDtype(narrow)
        assert out.proof is not None and out.proof.to_pylist() == [[7], [2]]

    def test_n8_an_unsigned_child_survives_beside_a_produced_python_list(
        self, tmp_path: Path
    ) -> None:
        top = 2**64 - 1
        values = pa.array([[top], [5]], pa.list_(pa.uint64()))
        out = _run_col(tmp_path, values, _formula_col("[1]", "g == 2"))
        assert (out.type, out.to_pylist()) == (pa.list_(pa.uint64()), [[top], [1]])

    def test_n8_a_later_reader_that_matches_no_row_refuses_without_the_retained_maximum(
        self, tmp_path: Path
    ) -> None:
        # Measured on 55406f282: the write alone publishes the exact type; the named read drops
        # the proof, and assembly refuses with a typed error. Main fails earlier with an
        # OverflowError. Rebuilding the cells at the proven type is EXACT-PRODUCED-INTS: when it
        # lands this assertion becomes a success pin, updated on purpose.
        top = 2**64 - 1
        source = pa.table(
            {"c": pa.array([[top], [5]], pa.list_(pa.uint64())), "g": [1, 2], "d": [0, 0]}
        )
        rules = [
            _formula_col("[1]", "g == 2"),
            _PASS,
            {
                "name": "d",
                "strategy": "derived",
                "when": "g < 0",
                "provider_config": {"expression": 'concat(c, "!")'},
            },
        ]
        with pytest.raises(ExecutionError) as exc:
            _run_two(tmp_path, source, rules)
        assert exc.value.code == "masked_output_not_convertible"
        assert str(top) not in str(exc.value)

    def test_n9_a_widened_arrow_backed_list_is_kept_and_assembled(self) -> None:
        narrow = pa.list_(pa.int32())
        current = pd.Series(pd.arrays.ArrowExtensionArray(pa.array([[1], [2]], narrow)))
        out = _gated(current, [[2**40]], [0], 2)
        assert out.frame.dtype == pd.ArrowDtype(_LIST)
        assert out.proof is not None
        source = pa.table({"c": pa.array([[1], [2]], narrow)})
        exact = ExactColumn(pa.field("c", out.proof.type), out.proof)
        table = table_from_pandas_keeping_source_types(
            pd.DataFrame({"c": out.frame}), source, set(), arrow_columns={"c": exact}
        )
        assert table.schema.field("c").type == _LIST
        assert table.column("c").to_pylist() == [[2**40], [2]]


class TestZeroFieldStruct:
    def test_n10_an_all_null_zero_field_struct_keeps_its_type_without_conversion(
        self, spy: _Spy
    ) -> None:
        empty = pa.struct([])
        source = pa.table({"c": pa.array([{}, None], type=empty)})
        frame = pd.DataFrame({"c": pd.Series([{}, None], dtype=object)})
        proof = stitch_rows(
            frame, "c", pd.Series([None], dtype=object), np.array([0], dtype=np.int64),
            table="t", strategy="f",
        )  # fmt: skip
        assert spy.calls == []
        assert frame["c"].isna().tolist() == [True, True]
        assert proof is not None
        exact = ExactColumn(pa.field("c", proof.type), proof)
        table = table_from_pandas_keeping_source_types(
            frame, source, set(), arrow_columns={"c": exact}
        )
        assert table.schema.field("c").type == empty
        assert table.column("c").to_pylist() == [None, None]


class _ListExt(pa.ExtensionType):
    def __init__(self) -> None:
        super().__init__(_LIST, "decoy.test.list_ext")

    def __arrow_ext_serialize__(self) -> bytes:
        return b""

    @classmethod
    def __arrow_ext_deserialize__(cls, storage_type: pa.DataType, serialized: bytes) -> Any:
        return cls()


class TestProvedColumnAtTheAssembler:
    SOURCE = pa.table({"a": [1, 2], "b": [3, 4]})

    @staticmethod
    def _proof() -> ExactColumn:
        array = pa.chunked_array([pa.array([[1, None], [2]], _LIST)])
        return ExactColumn(pa.field("z", array.type), array)

    def test_a_created_target_stays_where_the_frame_holds_it(self) -> None:
        frame = pd.DataFrame({"a": [1, 2], "z": [None, None], "b": [3, 4]})
        out = table_from_pandas_keeping_source_types(
            frame, self.SOURCE, {"a", "b"}, arrow_columns={"z": self._proof()}
        )
        assert out.column_names == ["a", "z", "b"]
        assert out.schema.field("z").type == _LIST
        assert out.column("z").to_pylist() == [[1, None], [2]]

    def test_a_proof_for_a_column_the_frame_lost_is_dropped(self) -> None:
        frame = pd.DataFrame({"a": [1, 2], "b": [3, 4]})
        out = table_from_pandas_keeping_source_types(
            frame, self.SOURCE, {"a", "b"}, arrow_columns={"z": self._proof()}
        )
        assert out.column_names == ["a", "b"]
