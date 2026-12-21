"""Produced values keep their exact integers: the derived handler and the checked conversion.

The derived expression `<big> if g != 2 else None` gives the large constant on most rows and a
missing result on one, so the red does not depend on how a source column was read. Values are
synthetic.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.pipeline._source_types import (
    _converted,
    table_from_pandas_keeping_source_types,
)
from tests.unit.execution.test_gated_string_on_numeric import _run_two

BIG = 2**53 + 1
U64_BIG = 2**63 + 5
_PASS = {"name": "g", "strategy": "passthrough"}


def _derived(name: str, expression: str, when: str | None = None) -> dict[str, Any]:
    col: dict[str, Any] = {
        "name": name,
        "strategy": "derived",
        "provider_config": {"expression": expression},
    }
    if when is not None:
        col["when"] = when
    return col


def _table() -> pa.Table:
    return pa.table(
        {
            "c": pa.array([10, 20, 30], pa.int64()),
            "g": pa.array([1, 2, 3], pa.int64()),
            "d": pa.array([0, 0, 0], pa.int64()),
        }
    )


def _run(tmp_path: Path, cols: list[dict[str, Any]]) -> pa.Table:
    return _run_two(tmp_path, _table(), [*cols, _PASS])


def _big_or_missing(big: int) -> str:
    """The large constant on every row but the second, which is missing."""
    return f"{big} if g != 2 else None"


class TestDerivedKeepsExactIntegers:
    def test_whole_column_keeps_the_constant_and_the_null(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", _big_or_missing(BIG))])
        assert out.schema.field("c").type == pa.int64()
        assert out.column("c").to_pylist() == [BIG, None, BIG]

    def test_unsigned_constant_beside_a_null_stays_unsigned(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", _big_or_missing(U64_BIG))])
        assert out.schema.field("c").type == pa.uint64()
        assert out.column("c").to_pylist() == [U64_BIG, None, U64_BIG]

    def test_gated_write_keeps_retained_rows_and_the_exact_value(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", _big_or_missing(BIG), when="g != 1")])
        assert out.schema.field("c").type == pa.int64()
        assert out.column("c").to_pylist() == [10, None, BIG]

    def test_a_later_derived_reader_sees_the_exact_value(self, tmp_path: Path) -> None:
        cols = [_derived("c", _big_or_missing(BIG)), _derived("d", f"c - {BIG - 1}")]
        out = _run(tmp_path, cols)
        assert out.column("d").to_pylist() == [1, None, 1]

    def test_a_later_reader_of_an_unsigned_value_sees_it_exactly(self, tmp_path: Path) -> None:
        cols = [_derived("c", _big_or_missing(U64_BIG)), _derived("d", f"c - {2**63}")]
        out = _run(tmp_path, cols)
        assert out.column("d").to_pylist() == [5, None, 5]

    def test_a_downstream_bound_clips_an_unsigned_value(self, tmp_path: Path) -> None:
        d = _derived("d", "c")
        d["provider_config"]["bounds"] = {"max": 42}
        out = _run(tmp_path, [_derived("c", _big_or_missing(U64_BIG)), d])
        assert out.column("d").to_pylist() == [42, None, 42]

    def test_an_empty_table_keeps_the_double_column(self, tmp_path: Path) -> None:
        empty = pa.table(
            {
                "c": pa.array([], pa.int64()),
                "g": pa.array([], pa.int64()),
                "d": pa.array([], pa.int64()),
            }
        )
        out = _run_two(tmp_path, empty, [_derived("c", f"{BIG}"), _PASS])
        assert out.schema.field("c").type == pa.float64()
        assert out.num_rows == 0

    def test_float_results_keep_their_type(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", "g * 0.5")])
        assert out.column("c").to_pylist() == [0.5, 1.0, 1.5]
        assert out.schema.field("c").type == pa.float64()

    def test_null_free_integers_stay_int64(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", f"{BIG} + g")])
        assert out.schema.field("c").type == pa.int64()
        assert out.column("c").to_pylist() == [BIG + 1, BIG + 2, BIG + 3]


def test_handler_assigns_by_position_on_a_frame_with_duplicate_labels() -> None:
    from types import SimpleNamespace

    from decoy_engine.execution._strategies._derived import DerivedStrategyHandler
    from decoy_engine.plan._types import ColumnSeed

    seed = ColumnSeed(
        namespace=None,
        strategy="derived",
        provider="x_nobackend",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=(("expression", _big_or_missing(BIG)),),
        coherent_with=(),
    )
    df = pd.DataFrame({"g": [1, 2, 3], "c": [0, 0, 0]}, index=[7, 7, 3])
    out, _ = DerivedStrategyHandler().run(df, "c", seed, SimpleNamespace(current_table="t"))  # type: ignore[arg-type]
    assert out.index.tolist() == [7, 7, 3]
    assert [None if pd.isna(v) else int(v) for v in out["c"].astype(object)] == [BIG, None, BIG]


def _object_frame(cells: list[Any]) -> pd.DataFrame:
    return pd.DataFrame({"c": pd.Series(cells, dtype=object)})


class TestCheckedObjectConversion:
    @pytest.mark.parametrize(
        "cells",
        [[BIG, 3.5], [3.5, BIG], [-1, 2**63], [2**63, -1, None], [U64_BIG, 1.5]],
        ids=["int_then_float", "float_then_int", "neg_and_u64", "u64_neg_null", "u64_float"],
    )
    def test_inexact_object_column_is_refused_value_free(self, cells: list[Any]) -> None:
        with pytest.raises(ExecutionError) as exc:
            table_from_pandas_keeping_source_types(_object_frame(cells), None, ())
        assert exc.value.code == reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE
        assert exc.value.column == "c"
        text = str(exc.value)
        assert not any(str(v) in text for v in cells if isinstance(v, int) and abs(v) > 100)
        assert exc.value.__cause__ is None and exc.value.__context__ is None

    @pytest.mark.parametrize("cells", [[BIG, 3.5], [-1, 2**63]], ids=["int_float", "neg_u64"])
    def test_the_refusal_does_not_depend_on_arrow_rejecting_the_cells(
        self, cells: list[Any]
    ) -> None:
        # A release of Arrow that accepts the mixture must not turn the refusal into a lossy write.
        with pytest.raises(ExecutionError) as exc:
            _converted(_object_frame(cells), lambda: pa.table({"c": [0]}))
        assert exc.value.code == reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE
        assert exc.value.column == "c"

    def test_a_lossless_mixture_still_converts(self) -> None:
        out = table_from_pandas_keeping_source_types(_object_frame([3, 0.5, None]), None, ())
        assert out.column("c").to_pylist() == [3.0, 0.5, None]

    def test_exact_integer_object_cells_convert_exactly(self) -> None:
        out = table_from_pandas_keeping_source_types(_object_frame([BIG, None, 2]), None, ())
        assert out.schema.field("c").type == pa.int64()
        assert out.column("c").to_pylist() == [BIG, None, 2]

    def test_strings_are_untouched_by_the_check(self) -> None:
        out = table_from_pandas_keeping_source_types(_object_frame(["a", None]), None, ())
        assert out.column("c").to_pylist() == ["a", None]


class TestSetAsideCells:
    """E6b: the exact set-aside helper keeps a failed cell as a one-cell array and nulls its row."""

    def test_object_series_keeps_survivors_and_captures_exact_cell(self) -> None:
        from decoy_engine.internal.exact_values import set_aside_cells

        series = pd.Series(["102", BIG, None], dtype=object, index=[7, 8, 9], name="code")
        kept, cells = set_aside_cells(series, [1])
        assert kept.tolist() == ["102", None, None]
        assert list(kept.index) == [7, 8, 9] and kept.name == "code"
        assert set(cells) == {1}
        assert cells[1].type == pa.int64() and cells[1].to_pylist() == [BIG]

    def test_unsigned_and_signed_one_cell_arrays(self) -> None:
        from decoy_engine.internal.exact_values import set_aside_cells

        top = 2**64 - 1
        _, cells = set_aside_cells(pd.Series(["a", top, -5], dtype=object), [1, 2])
        assert cells[1].type == pa.uint64() and cells[1].to_pylist() == [top]
        assert cells[2].type == pa.int64() and cells[2].to_pylist() == [-5]

    def test_survivor_integers_are_rebuilt_exact(self) -> None:
        from decoy_engine.internal.exact_values import set_aside_cells

        series = pd.Series([BIG, 5, None], dtype=object)
        kept, cells = set_aside_cells(series, [1])
        assert str(kept.dtype) == "Int64"
        assert kept.tolist()[0] == BIG and cells[1].to_pylist() == [5]

    def test_typed_series_is_read_by_its_exact_scalars(self) -> None:
        from decoy_engine.internal.exact_values import set_aside_cells

        series = pd.Series(pd.array([BIG, 3, None], dtype="Int64"))
        kept, cells = set_aside_cells(series, [0])
        assert cells[0].to_pylist() == [BIG]
        assert kept.tolist()[1] == 3 and pd.isna(kept.tolist()[0])

    def test_all_survivors_missing_stays_an_all_null_object_column(self) -> None:
        from decoy_engine.internal.exact_values import set_aside_cells

        kept, _ = set_aside_cells(pd.Series([BIG, None], dtype=object), [0])
        assert kept.dtype == object and kept.isna().all()

    def test_a_value_beyond_uint64_is_refused_without_its_text(self) -> None:
        from decoy_engine.internal.exact_values import NotRepresentableError, set_aside_cells

        bad = 2**64 + 12345
        with pytest.raises(NotRepresentableError) as exc:
            set_aside_cells(pd.Series(["a", bad], dtype=object), [1])
        assert str(bad) not in str(exc.value)
        assert exc.value.__cause__ is None and exc.value.__context__ is None

    @pytest.mark.parametrize("cell", ["secret-cell", 2**53 + 1], ids=["text", "integer"])
    def test_an_allocation_failure_is_not_a_not_representable_cell(
        self, cell: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from decoy_engine._safe_text._resource import is_memory_failure
        from decoy_engine.internal.exact_values import _frame, set_aside_cells

        def failing(*_args: object, **_kwargs: object) -> object:
            raise pa.ArrowMemoryError(f"malloc of size {cell} failed")

        monkeypatch.setattr(_frame.pa, "array", failing)
        with pytest.raises(pa.ArrowMemoryError) as exc:
            set_aside_cells(pd.Series(["a", cell], dtype=object), [1])
        assert is_memory_failure(exc.value)
        assert str(cell) not in str(exc.value)
        assert exc.value.__cause__ is None and exc.value.__context__ is None

    def test_the_input_series_is_not_changed(self) -> None:
        from decoy_engine.internal.exact_values import set_aside_cells

        series = pd.Series(["102", BIG], dtype=object)
        set_aside_cells(series, [1])
        assert series.tolist() == ["102", BIG]
