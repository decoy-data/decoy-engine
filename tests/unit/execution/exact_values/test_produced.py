"""Produced values keep their exact integers: the derived handler and the checked conversion.

The derived expression `a * 0 + <big>` gives the large constant on every row where `a` is
present and a missing result where `a` is missing, so the red does not depend on how the source
column was read. Values are synthetic.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.pipeline._source_types import table_from_pandas_keeping_source_types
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
            "a": pa.array([1, None, 3], pa.int64()),
            "g": pa.array([1, 2, 3], pa.int64()),
            "d": pa.array([0, 0, 0], pa.int64()),
        }
    )


def _run(tmp_path: Path, cols: list[dict[str, Any]]) -> pa.Table:
    return _run_two(tmp_path, _table(), [*cols, {"name": "a", "strategy": "passthrough"}, _PASS])


class TestDerivedKeepsExactIntegers:
    def test_whole_column_keeps_the_constant_and_the_null(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", f"a * 0 + {BIG}")])
        assert out.schema.field("c").type == pa.int64()
        assert out.column("c").to_pylist() == [BIG, None, BIG]

    def test_unsigned_constant_beside_a_null_stays_unsigned(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", f"a * 0 + {U64_BIG}")])
        assert out.schema.field("c").type == pa.uint64()
        assert out.column("c").to_pylist() == [U64_BIG, None, U64_BIG]

    def test_gated_write_keeps_retained_rows_and_the_exact_value(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", f"a * 0 + {BIG}", when="g != 1")])
        assert out.schema.field("c").type == pa.int64()
        assert out.column("c").to_pylist() == [10, None, BIG]

    def test_a_later_derived_reader_sees_the_exact_value(self, tmp_path: Path) -> None:
        cols = [_derived("c", f"a * 0 + {BIG}"), _derived("d", f"c - {BIG - 1}")]
        out = _run(tmp_path, cols)
        assert out.column("d").to_pylist() == [1, None, 1]

    def test_a_later_reader_of_an_unsigned_value_sees_it_exactly(self, tmp_path: Path) -> None:
        cols = [_derived("c", f"a * 0 + {U64_BIG}"), _derived("d", f"c - {2**63}")]
        out = _run(tmp_path, cols)
        assert out.column("d").to_pylist() == [5, None, 5]

    def test_unchanged_float_and_string_results(self, tmp_path: Path) -> None:
        out = _run(tmp_path, [_derived("c", "a * 0.5")])
        assert out.column("c").to_pylist() == [0.5, None, 1.5]
        assert out.schema.field("c").type == pa.float64()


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
        self, cells: list[Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A release of Arrow that accepts the mixture must not turn the refusal into a lossy write.
        lenient = classmethod(lambda cls, *_a, **_k: pa.table({"c": [0]}))
        monkeypatch.setattr(pa.Table, "from_pandas", lenient)
        with pytest.raises(ExecutionError) as exc:
            table_from_pandas_keeping_source_types(_object_frame(cells), None, ())
        assert exc.value.code == reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE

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
