"""The gated write at its edges: fresh all-null columns, exact integers, uint64 and wide text.

Fixtures hold a synthetic marker where a masked source value would sit, so a leak through a
category, a dictionary or a refusal message fails the test.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import _arrow_types
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._fk_keys import lossless_int_columns, lossless_int_columns_from_config
from decoy_engine.execution._gated_string_guard import gated_column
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
        current = pd.Series(["a" * 30, "b" * 30, "c" * 2], dtype="string[pyarrow]")
        out = _write(current, ["z" * 50], [0], 3)
        assert [len(v) for v in pd.Series(out)] == [50, 30, 2]


class TestSharedResourceRethrow:
    def test_both_conversion_directions_use_one_rethrow(self) -> None:
        from decoy_engine.execution.pipeline import _source_types
        from decoy_engine.internal import pandas_compat, resource_raise

        assert pandas_compat._raise_resource is resource_raise.raise_resource
        assert _source_types.raise_if_resource.__module__ == resource_raise.__name__

    def test_a_memory_failure_is_raised_value_free_and_unchained(self) -> None:
        from decoy_engine.execution.pipeline._source_types import _converted

        def convert() -> pa.Table:
            raise pa.ArrowMemoryError(_MARKER)

        with pytest.raises(pa.ArrowMemoryError) as exc:
            _converted(pd.DataFrame({"a": [1]}), convert)
        assert _MARKER not in str(exc.value)
        assert exc.value.__cause__ is None and exc.value.__context__ is None
