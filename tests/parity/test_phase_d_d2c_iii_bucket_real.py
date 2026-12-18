"""Phase D / D2c-iii: SEQ bucket_perturb on the REAL compiled index kernel, against the Python
handler.

Needs the abi-3 companion (skipped without it). The oracle is the full-frame route, which runs
the shipped Python handler on the same job; the SEQ run must match it on every strict dimension.
There is no Unicode exemption: the format literal and the unparseable or preserved rows below
are non-ASCII, and the keyed offset is derived from NFC-normalized text on both sides.
"""

from __future__ import annotations

import datetime as dt
import random
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution.native._crypto_ext import CryptoExtensionUnavailableError
from decoy_engine.execution.native._index_ext import (
    _CompiledIndexKernel,
    load_compiled_index_kernel,
)
from decoy_engine.transforms.date_preserve import DateRangeError
from tests.parity import _strict_compare as sc
from tests.parity._d2b_shapes import run_full, run_seq, strs
from tests.parity._d2c_bucket_data import (
    ADMITTED,
    bucket_payload_shape,
    bucket_seed,
)


def _companion_loads() -> bool:
    try:
        load_compiled_index_kernel()
    except CryptoExtensionUnavailableError:
        return False
    return True


pytestmark = pytest.mark.skipif(not _companion_loads(), reason="needs the abi-3 companion")

NATIVE = "rust_companion"
# `e` + U+0301 (decomposed) and the precomposed U+00E9: one string after NFC.
DECOMPOSED = "é"
PRECOMPOSED = "é"


@pytest.fixture
def kernel_rows(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Row counts of every call that reaches the real compiled index kernel."""
    rows: list[int] = []
    real = _CompiledIndexKernel.derive_index_batch

    def spy(self: _CompiledIndexKernel, values: Any, **kwargs: Any) -> Any:
        rows.append(len(values))
        return real(self, values, **kwargs)

    monkeypatch.setattr(_CompiledIndexKernel, "derive_index_batch", spy)
    return rows


def _assert_strict(oracle: Any, seq: Any) -> None:
    for table in oracle.outputs:
        report = sc.compare_strict(oracle.outputs[table], seq.outputs[table])
        assert all(report.values()), (table, report)
    assert seq.quality_metrics.get("date_preserve") == oracle.quality_metrics.get("date_preserve")


def _backends(seq: Any) -> dict[str, str]:
    return {
        e["column"]: e["executed_backend"] for e in seq.quality_metrics["sequential_bucket_perturb"]
    }


def test_every_admitted_configuration_matches_the_python_handler_on_every_strict_dimension(
    kernel_rows: list[int],
) -> None:
    shape = bucket_payload_shape()
    oracle, seq = run_full(shape), run_seq(shape)
    _assert_strict(oracle, seq)
    assert kernel_rows
    assert _backends(seq) == dict.fromkeys(ADMITTED, NATIVE)


@pytest.mark.parametrize("bucket", ["week", "month", "quarter"])
def test_a_larger_random_column_matches_the_python_handler(
    bucket: str, kernel_rows: list[int]
) -> None:
    rng = random.Random(20261013)
    base = dt.date(1990, 1, 1)
    cells: list[str | None] = []
    for i in range(4000):
        if i % 19 == 0:
            cells.append(None)
        else:
            cells.append((base + dt.timedelta(days=rng.randrange(0, 12000))).isoformat())
    shape = bucket_payload_shape({"d": (strs(cells), bucket_seed(bucket))})
    _assert_strict(run_full(shape), run_seq(shape))
    assert kernel_rows


def test_an_all_null_column_matches_the_python_handler(kernel_rows: list[int]) -> None:
    shape = bucket_payload_shape({"z": (strs([None] * 7), bucket_seed("month"))})
    oracle, seq = run_full(shape), run_seq(shape)
    _assert_strict(oracle, seq)
    assert kernel_rows == []
    # No observed row work names no backend (ROA E2).
    (entry,) = seq.quality_metrics["sequential_bucket_perturb"]
    assert entry["column"] == "z" and "executed_backend" not in entry


def test_unparseable_cells_are_the_same_row_errors_on_both_routes(kernel_rows: list[int]) -> None:
    """The sequential native route and the Python handler stop on the same cells with the
    same value-free records. The native route reports them; it never writes the source text."""
    from decoy_engine.errors import RowErrorsFailedError

    cells = ["nope", "", "2024-99-99", "x" * 30, "31/12/2024", None, "?", "2024-03-05"]
    shape = bucket_payload_shape({"u": (strs(cells), bucket_seed("week"))})
    oracle = run_full(shape)  # the Python handler's records, before the pipeline decides
    with pytest.raises(RowErrorsFailedError) as seq:
        run_seq(shape)
    assert seq.value.records == oracle.row_errors
    assert {r.row_index for r in seq.value.records} == {0, 1, 2, 3, 4, 6}
    assert {r.reason for r in seq.value.records} == {
        "value is not a parseable date under bucket_perturb"
    }
    assert "nope" not in str(seq.value)


def test_non_ascii_unparseable_cells_are_the_same_row_errors_on_both_routes(
    kernel_rows: list[int],
) -> None:
    """The precomposed-versus-decomposed literal, bare accented text, CJK text and an empty cell
    all fail the decomposed format. Both routes record the same value-free errors for them."""
    from decoy_engine.errors import RowErrorsFailedError

    fmt = f"%Y-%m-%d {DECOMPOSED}"
    cells = [
        f"2024-03-05 {DECOMPOSED}",
        f"2024-03-06 {PRECOMPOSED}",
        "日本",
        DECOMPOSED,
        PRECOMPOSED,
        "",
        None,
        f"2022-05-05 {DECOMPOSED}",
    ]
    shape = bucket_payload_shape({"u": (strs(cells), bucket_seed("month", fmt))})
    oracle = run_full(shape)
    with pytest.raises(RowErrorsFailedError) as seq:
        run_seq(shape)
    assert seq.value.records == oracle.row_errors
    assert {r.row_index for r in seq.value.records} >= {2, 3, 4, 5}
    assert {r.reason for r in seq.value.records} == {
        "value is not a parseable date under bucket_perturb"
    }
    assert "日本" not in str(seq.value)


def test_a_near_boundary_date_is_refused_on_both_routes_before_the_kernel(
    kernel_rows: list[int],
) -> None:
    """DATE-RANGE-SENTINEL: a date within one bucket of the pandas bound is refused, not declined
    to Python, unless the column declares it in preserve_values."""
    cells = ["2024-03-05", "2262-04-10", None, "1677-09-22", "2021-01-01"]
    shape = bucket_payload_shape({"b": (strs(cells), bucket_seed("month"))})
    with pytest.raises(DateRangeError) as full:
        run_full(shape)
    with pytest.raises(DateRangeError) as seq:
        run_seq(shape)
    assert full.value.code == seq.value.code == "date_outside_strategy_range"
    assert kernel_rows == []
    assert "2262-04-10" not in str(seq.value)


@pytest.mark.parametrize("sentinel", ["2262-04-10", "1677-09-22", "9999-12-31", "2024-03-05"])
def test_preserved_sentinels_survive_and_the_count_matches_the_python_handler(
    sentinel: str, kernel_rows: list[int]
) -> None:
    # Both near-boundary dates must be declared or the batch is refused, so the declared set is
    # the two of them plus the parametrised sentinel.
    declared = {"2262-04-10", "1677-09-22", sentinel}
    cells = ["2024-03-05", "2262-04-10", "1677-09-22", None, sentinel, "2023-07-19"]
    seed = bucket_seed("month", extra=(("preserve_values", sorted(declared)),))
    shape = bucket_payload_shape({"b": (strs(cells), seed)})
    oracle, seq = run_full(shape), run_seq(shape)
    _assert_strict(oracle, seq)
    expected = sum(c in declared for c in cells)
    assert oracle.quality_metrics["date_preserve"][0]["preserved_rows"] == expected


def test_preserved_near_boundary_rows_keep_the_column_on_the_kernel(
    kernel_rows: list[int],
) -> None:
    cells = ["2024-03-05", "2262-04-10", "1677-09-22", None, "2023-07-19"]
    seed = bucket_seed("month", extra=(("preserve_values", ["2262-04-10", "1677-09-22"]),))
    shape = bucket_payload_shape({"b": (strs(cells), seed)})
    oracle, seq = run_full(shape), run_seq(shape)
    _assert_strict(oracle, seq)
    assert kernel_rows and sum(kernel_rows) == 2
    assert _backends(seq) == {"b": NATIVE}


def test_a_decomposed_unicode_format_literal_and_non_ascii_rows_are_byte_identical(
    kernel_rows: list[int],
) -> None:
    fmt = f"%Y-%m-%d {DECOMPOSED}"
    cells = [
        f"2024-03-05 {DECOMPOSED}",
        f"2023-07-19 {DECOMPOSED}",
        f"2021-12-31 {DECOMPOSED}",
        f"2020-02-29 {DECOMPOSED}",
        None,
        f"2022-05-05 {DECOMPOSED}",
        f"2022-05-05 {DECOMPOSED}",
    ]
    for bucket in ("week", "month", "quarter"):
        seed = bucket_seed(bucket, fmt)
        shape = bucket_payload_shape({"b": (strs(cells), seed)})
        _assert_strict(run_full(shape), run_seq(shape))
    assert kernel_rows


def test_non_ascii_text_beside_a_preserved_sentinel_is_byte_identical(
    kernel_rows: list[int],
) -> None:
    fmt = f"%Y-%m-%d {DECOMPOSED}"
    cells = [
        f"2024-03-05 {DECOMPOSED}",
        f"2023-07-19 {DECOMPOSED}",
        f"2021-01-01 {DECOMPOSED}",
    ]
    seed = bucket_seed("month", fmt, extra=(("preserve_values", ["2023-07-19"]),))
    shape = bucket_payload_shape({"b": (strs(cells), seed)})
    oracle, seq = run_full(shape), run_seq(shape)
    _assert_strict(oracle, seq)
    assert oracle.quality_metrics["date_preserve"][0]["preserved_rows"] >= 1
    assert kernel_rows


def test_a_large_string_source_declines_and_matches_the_python_handler(
    kernel_rows: list[int],
) -> None:
    source = pa.array(["2024-03-05", None, "2021-11-14"], pa.large_string())
    shape = bucket_payload_shape({"b": (source, bucket_seed("month"))})
    _assert_strict(run_full(shape), run_seq(shape))
    assert kernel_rows == []
