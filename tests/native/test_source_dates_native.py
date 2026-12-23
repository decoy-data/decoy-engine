"""AT-M7: the native routes refuse a source date before any kernel or conversion runs.

F12 (a `date64` at 1 ms under `date_shift` on `c`) on the native chunked route, on the unified
slice and on the out-of-core runner. The date kernels record zero calls. On the unified slice the
refusal raises: it is not a decline to the oracle, and the lane's outer handler lets it through.
The tests skip without the native companion, and the companion CI leg runs them.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pyarrow.parquet as pq
import pytest

import decoy_engine.execution._unified_slice_admission as admission
import decoy_engine.execution.native._operator_step as operator_step
import decoy_engine.execution.physical._live_inputs as live_inputs
from decoy_engine import RunTuning
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.native.chunked._core import mask_chunked
from decoy_engine.io import SourceDateTypeUnsupportedError
from decoy_engine.io.bounded_reader import SourceDateUnrepresentableError
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    key_provider,
)
from tests.unit.execution.source_dates._support import TABLE, clean, config
from tests.unit.execution.source_dates.test_door2_reach import TIME_OF_DAY, Spy, f12

pytestmark = NEEDS_COMPANION


def _pipeline(table, *, path: str | None = None):  # type: ignore[no-untyped-def]
    return run_pipeline(
        config(path=path),
        {TABLE: table},
        engine_version=ENGINE_VERSION,
        execution_mode="full_frame",
        auto_chunk=False,
        key_provider=key_provider(),
        tuning=RunTuning(unified_slice=True),
    )


def test_the_native_chunked_route_refuses_before_the_date_kernel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kernel = Spy(monkeypatch, operator_step, "native_date_shift")
    with pytest.raises(SourceDateTypeUnsupportedError) as caught:
        list(
            mask_chunked(
                config(),
                [f12(), clean()],
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
                sources=NO_SOURCES,
            )
        )
    assert str(caught.value) == TIME_OF_DAY
    assert kernel.calls == 0


def test_the_unified_slice_raises_before_admission_and_does_not_reroute(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cheap = Spy(monkeypatch, admission, "cheap_admission")
    kernel = Spy(monkeypatch, operator_step, "native_date_shift")
    with caplog.at_level(logging.WARNING), pytest.raises(SourceDateTypeUnsupportedError) as caught:
        _pipeline(f12())
    assert str(caught.value) == TIME_OF_DAY
    assert cheap.calls == 0 and kernel.calls == 0
    assert not [r for r in caplog.records if "unified_slice_unexpected" in r.getMessage()]


def test_a_date_error_raised_inside_the_lane_passes_the_outer_handler(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A file source descriptor is what lets the cheap admission admit the table, so the lane runs.
    path = str(tmp_path / "t.parquet")
    pq.write_table(clean(), path)

    def boom(**_kwargs: object) -> object:
        raise SourceDateUnrepresentableError(table=TABLE, column="c", count=1)

    monkeypatch.setattr(live_inputs, "build_live_physical_plan_inputs", boom)
    with pytest.raises(SourceDateUnrepresentableError):
        _pipeline(clean(), path=path)
