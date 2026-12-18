"""S1d: operator diagnostics for bucketize and top_code, and the reason leaf.

Expected values are literals written here, never read back from production tables. The reducer
and drain cases call the steps and the chunk reducer directly; coordinator rebasing and failing-chunk
publication belong to the activation head.
"""

from __future__ import annotations

import pathlib
import re
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.contracts.format_error_reasons import format_error_reason as leaf_reason
from decoy_engine.execution._operator_registry import NATIVE_OPERATORS, OPERATORS
from decoy_engine.execution.native import _chunk_masking, _date_shift_ext
from decoy_engine.execution.native._chunked_row_errors import format_error_records
from decoy_engine.execution.native._date_shift_ext import format_error_reason
from decoy_engine.execution.native._kernels_scalar import raw_nan_labels
from decoy_engine.execution.native._operator_params import BucketizeParams, TopCodeParams
from decoy_engine.execution.native._operator_step import run_kernel_step
from decoy_engine.execution.physical._shadow_assembly import top_code_node_warnings
from decoy_engine.execution.physical._shadow_operators import OperatorCallEvidence

_BUCKET_PERTURB = "value is not a parseable date under bucket_perturb"
_DATE_SHIFT = "value is not a parseable date under date_shift"
_BUCKETIZE = "value is out of range under bucketize"
_SRC = pathlib.Path(__file__).resolve().parents[2] / "src" / "decoy_engine"

_INT_WIDTH = BucketizeParams(10, "lower", False)
_FLOAT_RANGE = BucketizeParams(2.5, "range", False)
_FLOAT_LOWER = BucketizeParams(2.5, "lower", False)
_TOP = TopCodeParams(89, "90+", 40, "under 40")


def _step(params: Any, values: pa.Array, **kw: Any) -> Any:
    return run_kernel_step(params, values, mask_key=None, native_threads=1, **kw)


def _with_operator_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rows for the two operators the activation slice registers, so the lookup can be run."""
    rows: dict[str, Any] = dict(NATIVE_OPERATORS)
    rows["bucketize"] = SimpleNamespace(operator_id="native_bucketize", strategy="bucketize")
    rows["top_code"] = SimpleNamespace(operator_id="native_top_code", strategy="top_code")
    monkeypatch.setattr(_date_shift_ext, "NATIVE_OPERATORS", rows)
    monkeypatch.setattr(_chunk_masking, "NATIVE_OPERATORS", rows)


def _chunk_evidence() -> Any:
    return SimpleNamespace(
        compiled_kernel_executed=False, kernel_calls={}, kernel_elapsed_s={}, ran_backend={}
    )


# -- the reason leaf --------------------------------------------------------------------------


def test_leaf_owns_the_three_texts() -> None:
    assert leaf_reason("bucket_perturb") == _BUCKET_PERTURB
    assert leaf_reason("date_shift") == _DATE_SHIFT
    assert leaf_reason("bucketize") == _BUCKETIZE
    with pytest.raises(LookupError):
        leaf_reason("hash")


def test_operator_id_resolves_to_the_leaf_text_through_its_spec() -> None:
    assert format_error_reason(OPERATORS["bucket_perturb"].operator_id) == _BUCKET_PERTURB
    assert format_error_reason(OPERATORS["date_shift"].operator_id) == _DATE_SHIFT
    with pytest.raises(LookupError):
        format_error_reason("native_no_such_operator")


def test_old_constant_names_are_gone() -> None:
    """The reason text has one owner; no module keeps a copy under the old constant name."""
    from decoy_engine.execution.native import _bucket_perturb_ext
    from decoy_engine.transforms import bucket_perturb

    for module in (bucket_perturb, _bucket_perturb_ext, _date_shift_ext):
        assert not hasattr(module, "FORMAT_ERROR_REASON")


@pytest.mark.parametrize("text", [_BUCKET_PERTURB, _DATE_SHIFT, _BUCKETIZE])
def test_each_reason_literal_has_one_production_owner(text: str) -> None:
    owners = [
        str(path.relative_to(_SRC))
        for path in _SRC.rglob("*.py")
        if text in path.read_text(encoding="utf-8")
    ]
    assert owners == ["contracts/format_error_reasons.py"]


def test_leaf_imports_only_the_standard_library() -> None:
    source = (_SRC / "contracts" / "format_error_reasons.py").read_text(encoding="utf-8")
    imports = re.findall(r"^(?:from|import) (\S+)", source, flags=re.MULTILINE)
    assert set(imports) <= {"__future__", "collections.abc", "types"}


# -- the attributed row-error map -------------------------------------------------------------


def test_attributed_map_picks_each_columns_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_operator_rows(monkeypatch)
    records = format_error_records(
        "t",
        {
            "d": (OPERATORS["date_shift"].operator_id, (2,)),
            "b": (OPERATORS["bucket_perturb"].operator_id, (1, 4)),
            "a": ("native_bucketize", (0, 7)),
        },
    )
    assert [(r.table, r.column, r.row_index, r.trigger, r.reason) for r in records] == [
        ("t", "a", 0, "format_error", _BUCKETIZE),
        ("t", "a", 7, "format_error", _BUCKETIZE),
        ("t", "b", 1, "format_error", _BUCKET_PERTURB),
        ("t", "b", 4, "format_error", _BUCKET_PERTURB),
        ("t", "d", 2, "format_error", _DATE_SHIFT),
    ]


def test_bucketize_step_exits_carry_literal_positions_and_null_cells() -> None:
    values = pa.array(
        [5.0, float("inf"), 2.0**60, None, float("nan"), 12.0, float("-inf")], pa.float64()
    )
    result = _step(_INT_WIDTH, values)
    assert result.format_error_positions == (1, 2, 6)
    assert result.out.to_pylist() == ["0", None, None, None, None, "10", None]
    assert result.top_code_counts is None


def test_bucketize_chunk_reducer_publishes_exits_as_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _with_operator_rows(monkeypatch)
    errors: dict[str, tuple[str, tuple[int, ...]]] = {}
    chunk = pa.table({"x": pa.array([1.0, float("inf"), 2.0**60, 3.0], pa.float64())})
    out = _chunk_masking._mask_chunk_native(
        chunk,
        col_seed_by_name={"x": SimpleNamespace(strategy="bucketize")},
        mask_key=None,
        evidence=_chunk_evidence(),
        pool_by_column={},
        params_by_column={"x": _INT_WIDTH},
        format_errors=errors,
        raw_chunk=chunk,
        table="t",
    )
    assert out.column("x").to_pylist() == ["0", None, None, "0"]
    assert errors == {"x": ("native_bucketize", (1, 2))}
    records = format_error_records("t", errors)
    assert [(r.column, r.row_index, r.reason) for r in records] == [
        ("x", 1, _BUCKETIZE),
        ("x", 2, _BUCKETIZE),
    ]


def test_the_operator_attribution_decides_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    _with_operator_rows(monkeypatch)
    wrong = format_error_records("t", {"x": (OPERATORS["date_shift"].operator_id, (1,))})
    right = format_error_records("t", {"x": ("native_bucketize", (1,))})
    assert wrong[0].reason == _DATE_SHIFT
    assert right[0].reason == _BUCKETIZE


# -- warning accumulation ---------------------------------------------------------------------


def _run_top_code_chunk(values: list[int | None]) -> tuple[list[str | None], list[Any]]:
    chunk = pa.table({"age": pa.array(values, pa.int64())})
    warnings: list[Any] = []
    out = _chunk_masking._mask_chunk_native(
        chunk,
        col_seed_by_name={"age": SimpleNamespace(strategy="top_code")},
        mask_key=None,
        evidence=_chunk_evidence(),
        pool_by_column={},
        params_by_column={"age": _TOP},
        operator_warnings=warnings,
        raw_chunk=chunk,
        table="t",
    )
    return out.column("age").to_pylist(), warnings


def test_top_code_chunk_builds_one_warning_from_its_own_counts() -> None:
    labels, warnings = _run_top_code_chunk([30, 95, 120, None, 50, 10])
    assert labels == ["under 40", "90+", "90+", None, "50", "under 40"]
    assert [(w.column, w.detail) for w in warnings] == [
        ("age", {"over_count": 2, "under_count": 2})
    ]
    _, next_chunk = _run_top_code_chunk([50, 95])
    assert [w.detail for w in next_chunk] == [{"over_count": 1, "under_count": 0}]


def test_top_code_chunk_with_nothing_generalized_has_no_warning() -> None:
    labels, warnings = _run_top_code_chunk([50, 60, None])
    assert labels == ["50", "60", None]
    assert warnings == []


def test_top_code_step_reports_over_and_under_counts() -> None:
    result = _step(_TOP, pa.array([30, 95, 120, None, 50, 10], pa.int64()))
    assert result.top_code_counts == (2, 2)
    assert result.format_error_positions == ()


def test_unified_counts_accumulate_across_batches_into_one_warning() -> None:
    evidence = OperatorCallEvidence(planned_operator="native_top_code")
    evidence.add_top_code_counts((2, 1))
    evidence.add_top_code_counts((3, 4))
    binding: Any = SimpleNamespace(params=_TOP)
    warnings = top_code_node_warnings(binding, "age", evidence)
    assert [(w.column, w.detail) for w in warnings] == [
        ("age", {"over_count": 5, "under_count": 5})
    ]


def test_unified_node_with_nothing_generalized_has_no_warning() -> None:
    evidence = OperatorCallEvidence(planned_operator="native_top_code")
    evidence.add_top_code_counts((0, 0))
    assert top_code_node_warnings(SimpleNamespace(params=_TOP), "age", evidence) == []  # type: ignore[arg-type]
    evidence.add_top_code_counts((4, 4))
    assert top_code_node_warnings(SimpleNamespace(params=_INT_WIDTH), "age", evidence) == []  # type: ignore[arg-type]


# -- raw NaN rendering ------------------------------------------------------------------------


def _physical_nan_table(kind: str) -> pa.Table:
    """Physical doubles [NaN, 4, null] carrying the pandas metadata of `kind`."""
    dtype = {"plain": "float64", "masked": "Float64", "arrow": "double[pyarrow]"}[kind]
    donor = pa.Table.from_pandas(
        pd.DataFrame({"x": pd.array([1.0], dtype=dtype)}), preserve_index=False
    )
    physical = pa.array([float("nan"), 4.0, None], pa.float64())
    assert physical.null_count == 1 and np.isnan(physical.to_numpy(zero_copy_only=False)[0])
    return pa.table({"x": physical}).replace_schema_metadata(donor.schema.metadata)


@pytest.mark.parametrize(
    ("kind", "params", "expected"),
    [
        ("plain", _FLOAT_LOWER, [None, "2.5", None]),
        ("masked", _FLOAT_LOWER, ["nan", "2.5", None]),
        ("arrow", _FLOAT_LOWER, ["nan", "2.5", None]),
        ("plain", _FLOAT_RANGE, [None, "2.5-5.0", None]),
        ("masked", _FLOAT_RANGE, ["nan-nan", "2.5-5.0", None]),
        ("masked", TopCodeParams(89, "90+", None, None), ["nan", "4", None]),
        ("plain", TopCodeParams(89, "90+", None, None), [None, "4", None]),
    ],
)
def test_valid_nan_renders_as_the_oracle_renders_it(
    kind: str, params: Any, expected: list[str | None]
) -> None:
    table = _physical_nan_table(kind)
    nan_labels = raw_nan_labels(table, "x", params)
    result = _step(params, table.column("x").combine_chunks(), nan_labels=nan_labels)
    assert result.out.to_pylist() == expected
    assert result.format_error_positions == ()


def test_nan_labels_cover_only_the_nan_rows_and_are_none_when_absent() -> None:
    clean = pa.table({"x": pa.array([1.0, None], pa.float64())})
    assert raw_nan_labels(clean, "x", _FLOAT_LOWER) is None
    ints = pa.table({"x": pa.array([1, 2], pa.int64())})
    assert raw_nan_labels(ints, "x", _INT_WIDTH) is None
    sparse = raw_nan_labels(_physical_nan_table("masked"), "x", _FLOAT_LOWER)
    assert sparse is not None
    assert sparse.positions.to_pylist() == [0]
    assert sparse.labels.to_pylist() == ["nan"]


def test_chunk_masking_reads_the_raw_chunk_not_the_normalized_one() -> None:
    raw = _physical_nan_table("masked")
    plain = pa.table({"x": raw.column("x")})  # the normalized copy has lost its metadata
    out = _chunk_masking._mask_chunk_native(
        plain,
        col_seed_by_name={"x": SimpleNamespace(strategy="bucketize")},
        mask_key=None,
        evidence=_chunk_evidence(),
        pool_by_column={},
        params_by_column={"x": _FLOAT_LOWER},
        format_errors={},
        raw_chunk=raw,
        table="t",
    )
    assert out.column("x").to_pylist() == ["nan", "2.5", None]


def test_valid_nan_is_not_a_range_exit_under_an_integer_width() -> None:
    table = _physical_nan_table("masked")
    result = _step(
        _INT_WIDTH,
        table.column("x").combine_chunks(),
        nan_labels=raw_nan_labels(table, "x", _INT_WIDTH),
    )
    assert result.format_error_positions == ()
