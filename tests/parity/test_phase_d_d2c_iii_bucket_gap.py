"""Phase D / D2c-iii gap closure: behaviors a mutation run showed no test pinned.

1. A one-row and a zero-row native bucket column.
2. The reach boundary of the domain and of the native invariant, and that both honor `date_format`.
3. The thread budget reaching the index kernel.
4. The extension-dtype branch of the range predicate.

Stand-in kernels only; no companion is needed.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution import _sequential_native
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._sequential_native import SeqNativeRun
from decoy_engine.execution.native._bucket_perturb_ext import native_range_exceeded
from decoy_engine.transforms.date_preserve import DateRangeError
from tests._date_domain import bucket_partition, domain_for, widened_bucket_partition
from tests.parity._d1a_hash_data import JOB_SEED, column_seed
from tests.parity._d2b_shapes import run_full, run_seq, strs
from tests.parity._d2c_bucket_data import (
    DMY,
    ISO,
    BucketMarkingKernel,
    ReferenceBucketKernel,
    bucket_payload_shape,
    bucket_seed,
    expect_last_offset,
    install_bucket,
)

NATIVE = "rust_companion"
PYTHON = "python_scalar"
DISPOSITION = "sequential_bucket_perturb"


def _entries(result: Any) -> list[dict[str, Any]]:
    return result.quality_metrics[DISPOSITION]


# One-row and zero-row frames.


def test_a_one_row_frame_runs_natively_and_consumes_the_kernel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kills bucket_column `rows == 0` -> `rows == 1`: a 1-row frame must reach the kernel."""
    kernel = install_bucket(monkeypatch, ReferenceBucketKernel())
    shape = bucket_payload_shape({"b": (strs(["2024-03-05"]), bucket_seed("month"))})
    result = run_seq(shape)
    [entry] = _entries(result)
    assert [c.rows for c in kernel.calls] == [1]
    assert entry["executed_backend"] == NATIVE and "reason" not in entry
    assert result.outputs["P"].equals(run_full(shape).outputs["P"])


def test_a_one_row_frame_takes_the_kernel_result_not_the_python_pick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kills the same `rows == 1` mutant from the output side: the marker proves consumption."""
    install_bucket(monkeypatch, BucketMarkingKernel())
    out = run_seq(bucket_payload_shape({"b": (strs(["2024-03-05"]), bucket_seed("month"))}))
    assert out.outputs["P"].column("b").to_pylist() == expect_last_offset(
        ["2024-03-05"], "month", ISO
    )


def test_a_zero_row_frame_never_reaches_the_kernel(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kills `or bound is None` -> `and bound is None`: with a bound kernel present, only the
    row-count test keeps an empty selection away from it."""
    kernel = install_bucket(monkeypatch, BucketMarkingKernel())
    run = SeqNativeRun()
    ctx = _ctx()
    _decide(run, seed=bucket_seed("month"))
    out = run.bucket_column(
        ctx,
        pd.DataFrame({"x": pd.Series([], dtype=object)}),
        "x",
        namespace="n",
        mask_key=JOB_SEED,
        domain=domain_for("bucket_perturb", {"bucket": "month", "date_format": ISO}),
    )
    assert out is None
    assert kernel.calls == []
    decision = run._decisions[("t", "x")]
    assert decision.rows == 0 and decision.native_calls == 0


def test_an_empty_selection_through_the_route_records_the_skip_form(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kernel = install_bucket(monkeypatch, BucketMarkingKernel())
    shape = bucket_payload_shape(
        {"b": (strs(["2024-03-05", "2023-07-19"]), bucket_seed("month"))},
        extra_cols={"flag": pa.array([0, 0], pa.int64())},
        extra_seeds={"flag": column_seed("passthrough", namespace=None)},
        when={"b": "flag == 1"},
    )
    [entry] = _entries(run_seq(shape))
    assert kernel.calls == []
    assert entry["executed_backend"] == "none" and entry["reason"] == "no_rows_hashed"


# The reach boundary. The old nanosecond-exact predicate is a whole-day range now, stated once in
# the domain: a date inside the reach of a pandas bound is refused before any route computes it,
# and the native range check is an internal invariant on the partition.


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        # pandas min is 1677-09-21 and a month reaches 32 days, so the lowest day the kernel may
        # see is 1677-10-23; the max side mirrors it at 2262-03-10.
        ("1677-10-22", True),
        ("1677-10-23", False),
        ("2262-03-10", False),
        ("2262-03-11", True),
    ],
)
def test_the_native_invariant_is_exact_to_the_day(cell: str, expected: bool) -> None:
    """Strict `<` / `>` at the day of the threshold, on a partition widened past the text range."""
    part = widened_bucket_partition(pd.Series([cell], dtype=object))
    assert native_range_exceeded(part) is expected


@pytest.mark.parametrize(
    ("cell", "refused"),
    [
        ("1677-10-23", True),
        ("1677-10-24", False),
        ("2262-03-09", False),
        ("2262-03-10", True),
    ],
)
def test_the_domain_refuses_one_day_past_the_reach(cell: str, refused: bool) -> None:
    """The text domain is the whole days inside the pandas range, less the month reach."""
    series = pd.Series([cell], dtype=object)
    if refused:
        with pytest.raises(DateRangeError):
            bucket_partition(series)
    else:
        assert bucket_partition(series).compute_rows.tolist() == [0]


@pytest.mark.parametrize(
    ("cell", "refused"),
    [("1677-10-23", True), ("1677-10-24", False), ("2262-03-09", False), ("2262-03-10", True)],
)
def test_the_seam_refuses_one_day_past_the_reach_and_runs_natively_at_it(
    cell: str, refused: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    kernel = install_bucket(monkeypatch, ReferenceBucketKernel())
    shape = bucket_payload_shape({"b": (strs([cell, "2024-03-05"]), bucket_seed("month"))})
    if refused:
        with pytest.raises(DateRangeError):
            run_seq(shape)
        assert kernel.calls == []
        return
    result = run_seq(shape)
    [entry] = _entries(result)
    assert kernel.calls
    assert entry["executed_backend"] == NATIVE
    assert result.outputs["P"].equals(run_full(shape).outputs["P"])


# The configured date_format is what the range check parses with.

# Day-first 10 April 2262 is inside the reach of the pandas max. Parsed without the format,
# pandas reads it month-first (10 April -> October 4th, 2262), which is past the range, so it
# would be NaT and nothing would be flagged.
DMY_NEAR_MAX = "10/04/2262"


def test_the_domain_parses_with_the_configured_format() -> None:
    series = pd.Series([DMY_NEAR_MAX], dtype=object)
    with pytest.raises(DateRangeError):
        bucket_partition(series, date_format=DMY)
    assert pd.isna(pd.to_datetime(series, errors="coerce").max())


def test_the_seam_range_check_uses_the_configured_format(monkeypatch: pytest.MonkeyPatch) -> None:
    kernel = install_bucket(monkeypatch, ReferenceBucketKernel())
    shape = bucket_payload_shape(
        {"b": (strs([DMY_NEAR_MAX, "25/12/2023"]), bucket_seed("month", DMY))}
    )
    with pytest.raises(DateRangeError):
        run_seq(shape)
    assert kernel.calls == []


# The thread budget.


def _ctx(table: str = "t") -> StrategyContext:
    ctx = object.__new__(StrategyContext)
    object.__setattr__(ctx, "current_table", table)
    object.__setattr__(ctx, "nested_outer_column", "")
    object.__setattr__(ctx, "row_errors", [])
    return ctx


def _decide(run: SeqNativeRun, seed: Any, col: str = "x") -> None:
    run._decisions[("t", col)] = run._decide(
        _sequential_native._OPS["bucket_perturb"], "t", col, pa.string(), seed
    )


def test_the_thread_budget_reaches_the_index_kernel_through_a_bucket_column(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Kills the dropped / None `native_threads` mutants in `_load_bucket` and `_bucket_apply`."""
    kernel = install_bucket(monkeypatch, BucketMarkingKernel())
    run = SeqNativeRun(native_threads=3)
    _decide(run, bucket_seed("month"))
    assert run._bound["bucket_perturb"].native_threads == 3
    out = run.bucket_column(
        _ctx(),
        pd.DataFrame({"x": ["2024-03-05", "2024-02-10"]}),
        "x",
        namespace="n",
        mask_key=JOB_SEED,
        domain=domain_for("bucket_perturb", {"bucket": "month", "date_format": ISO}),
    )
    assert out is not None
    assert kernel.threads and set(kernel.threads) == {3}


# The extension-dtype branch of the partition.


@pytest.mark.parametrize(("cell", "expected"), [("2262-03-11", True), ("2024-03-05", False)])
def test_the_native_invariant_agrees_across_object_and_extension_dtypes(
    cell: str, expected: bool
) -> None:
    """An extension series is coerced to object before the parse, so both dtypes agree."""
    extension = pd.Series([cell, None], dtype="string[python]")
    assert pd.api.types.is_extension_array_dtype(extension.dtype)
    as_object = pd.Series([cell, None], dtype=object)
    assert native_range_exceeded(widened_bucket_partition(extension)) is expected
    assert native_range_exceeded(widened_bucket_partition(as_object)) is expected
