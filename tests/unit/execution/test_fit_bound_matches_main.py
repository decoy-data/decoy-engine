"""`fit_bound_bytes` is main's lower bound, unchanged.

This slice may only add refusals. Every FIT, probe-FIT and UNKNOWN-cap decision reads
`fit_bound_bytes`, so it must equal the number `origin/main` computed. The expected figures are
`lower_bound_bytes([resident_spec(table)])` from an `origin/main` checkout (a throwaway worktree,
removed afterwards), run on the node with:

    git worktree add --detach ~/worktrees/decoy-engine/memlimit-m3-mainref origin/main
    cp ~/scratch/memlimit-m3/main_numbers.py <that worktree>/_main_numbers.py
    vm-run engine <that worktree> '$PY _main_numbers.py'

The tables below are the ones that script builds. A caller table is priced through
`caller_table_spec` here, which is the spec the gatherers build for a caller-held table.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline._resident_bytes import (
    caller_table_spec,
    fit_bound_bytes,
    lazy_spec,
    lower_bound_bytes,
)
from tests.unit.execution._mapped_support import mapped_slice

pytestmark = pytest.mark.filterwarnings("ignore")

SMALL_KILL = 64 << 20  # the reported case at 1/16 scale: the same arithmetic, a smaller buffer


def _float() -> pa.Table:
    return pa.table({"v": pa.array([float(i) for i in range(1000)], pa.float64())})


def _nullable_int() -> pa.Table:
    return pa.table({"v": pa.array([None if i == 3 else i for i in range(1000)], pa.int64())})


def _string() -> pa.Table:
    return pa.table({"s": pa.array([f"name{i:04d}" for i in range(1000)], pa.string())})


def _arrow_backed_string() -> pa.Table:
    values = [f"name{i:04d}" for i in range(1000)]
    frame = pd.DataFrame({"s": pd.array(values, dtype=pd.ArrowDtype(pa.string()))})
    return pa.Table.from_pandas(frame, preserve_index=False)


@pytest.mark.parametrize(
    ("make", "main_bound"),
    [
        (_float, 16_000),
        (_nullable_int, 16_125),
        (_string, 20_004),
        (_arrow_backed_string, 20_012),
    ],
    ids=["float64", "nullable_int", "string", "arrow_backed_string"],
)
def test_fit_bound_equals_main_for_a_caller_table(make, main_bound: int) -> None:  # type: ignore[no-untyped-def]
    assert fit_bound_bytes([caller_table_spec(make())]) == main_bound


def test_fit_bound_equals_main_for_a_caller_memory_map_slice(tmp_path: Path) -> None:
    sliced = mapped_slice(tmp_path, "v", [1, 2])
    assert fit_bound_bytes([caller_table_spec(sliced)]) == 32_000_016


def test_fit_bound_equals_main_for_a_lazy_table() -> None:
    schema = pa.schema([("a", pa.int64()), ("s", pa.string()), ("f", pa.float64())])
    assert fit_bound_bytes([lazy_spec(1000, schema)]) == 44_000


@pytest.mark.serial
def test_the_refusal_floor_stays_below_the_fit_bound_for_a_caller_table() -> None:
    spec = caller_table_spec(_float())
    assert lower_bound_bytes([spec]) == 0 < fit_bound_bytes([spec])


@pytest.mark.serial
def test_codex_case_a_plain_float64_caller_slice_stays_unknown() -> None:
    """1,024 float64 rows over a backing buffer 4 KiB under the admission ceiling. Main's 8 KiB
    pandas term lifts the bound over admission, so main said UNKNOWN."""
    admission = rf.admission_ceiling_bytes(SMALL_KILL)
    rows = 1024
    backing = admission - 4096
    # One physical buffer of `backing` bytes that the 1,024-row slice leaves mostly unused.
    buffer = pa.py_buffer(bytearray(backing))
    column = pa.Array.from_buffers(pa.float64(), rows, [None, buffer])
    table = pa.table({"v": column})
    spec = caller_table_spec(table)
    assert spec.resident_input_bytes == backing
    assert fit_bound_bytes([spec]) == backing + rows * 8
    assert fit_bound_bytes([spec]) > admission > backing
    facts = rf.ResidentFitFacts(
        table_count=1,
        lower_bound_bytes=lower_bound_bytes([spec]),
        fit_bound_bytes=fit_bound_bytes([spec]),
        static_estimate_bytes=1 << 20,
        risk_columns=False,
        kill_ceiling_bytes=SMALL_KILL,
    )
    assert rf.resident_fit_verdict(facts).verdict == rf.UNKNOWN
