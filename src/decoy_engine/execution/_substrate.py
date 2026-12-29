"""Execution-adapter selection.

Pandas is the only masking adapter and the parity oracle every native route is
graded against; which compute backend runs a strategy is decided by the routing
layers and the native operator registry, never by a caller-chosen "substrate"
(see docs/execution-backends.md). The former `substrate` / `DECOY_SUBSTRATE`
knob and the `max_workers` / `fallback_to_pandas` no-ops were removed pre-GA.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from decoy_engine import reasons
from decoy_engine._execution_error import name_text
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.progress import get_active_channel

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import ExecutionAdapter
    from decoy_engine.execution._row_errors import FailedCells

# The adapter label stamped into plans, telemetry and evidence. One value.
SUBSTRATE = "pandas"


def require_positive_int(name: str, value: int) -> None:
    """Fail-fast typed validation for runtime count knobs. bool is excluded
    explicitly because it passes an `isinstance(..., int)` check while being a
    config mistake (`fpe_chunk_count: true`), the same silent-coercion trap the
    job-seed normalizer closes."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ExecutionError(
            code=reasons.runtime.INVALID_EXECUTION_KNOB,
            message=f"{name_text(name)} must be a positive int; got {value!r}.",
        )


def require_bool(name: str, value: bool) -> None:
    """Fail-fast typed validation for boolean knobs. A str like ``"false"`` is
    truthy, so an untyped job-payload value would silently invert the intended
    behavior; reject anything that is not a real bool. The message names the knob and the type,
    never the value."""
    if not isinstance(value, bool):
        raise ExecutionError(
            code=reasons.runtime.INVALID_EXECUTION_KNOB,
            message=f"{name_text(name)} must be a bool.",
        )


def require_optional_nonempty_str(name: str, value: object) -> None:
    """Fail-fast typed validation for an optional path-like knob: `None`, or a `str` with a
    non-blank character. The message names the knob and the type, never the value."""
    if value is None:
        return
    if not isinstance(value, str) or not value.strip():
        shown = type(value).__name__ if not isinstance(value, str) else "a blank str"
        raise ExecutionError(
            code=reasons.runtime.INVALID_EXECUTION_KNOB,
            message=f"{name_text(name)} must be a non-empty str or None; got {shown}.",
        ) from None


def select_execution_adapter(
    *, fpe_chunk_count: int = 4, native_enabled: bool = True
) -> ExecutionAdapter:
    """Construct the pandas execution adapter.

    `native_enabled=False` returns the marked variant the chunked lane reads as "native off"
    (`run_pipeline(unified_slice_enabled=False)`); it masks exactly as the stock adapter does.

    Raises:
        ExecutionError: ``code='invalid_execution_knob'`` for a non-positive-int
            `fpe_chunk_count`, BEFORE any adapter work so callers fail at
            selection time, not mid-job.
    """
    require_positive_int("fpe_chunk_count", fpe_chunk_count)
    require_bool("native_enabled", native_enabled)
    from decoy_engine.execution._pandas_adapter import (
        NativeOffPandasAdapter,
        PandasExecutionAdapter,
    )

    cls = PandasExecutionAdapter if native_enabled else NativeOffPandasAdapter
    return cls(fpe_chunk_count=fpe_chunk_count)


@contextmanager
def resident_mask_phase(rows_in: int) -> Iterator[list[int]]:
    """The `mask` phase of tables masked whole, in one run: it names no table.

    Yields the row count the finish reports, preset to `rows_in` for a lane that keeps every row.
    A failure leaves the phase open for the run's scope to close. So does a lane that hands the job
    back, and the start of the lane that takes it replaces this one.
    """
    channel = get_active_channel()
    started = channel.phase_start("mask", rows_in=rows_in)
    rows_out = [rows_in]
    yield rows_out
    channel.phase_finish("mask", started, rows_out=rows_out[0])


def run_resident(
    adapter: Any, failed: FailedCells, plan: Any, sources: Mapping[str, Any], **kwargs: Any
) -> Any:
    """The pipeline's resident mask run: `adapter.run(plan, sources, **kwargs)`, filling `failed`
    and reporting the run's `mask` phase.

    A pandas adapter takes `failed` through `_run_into`, which hands it to the `run` it calls, so
    a subclass that overrides `run` (and forwards to `super().run`) or only `_run_into` still
    shares the store and the exact failed cells reach quarantine. An adapter with no `_run_into`
    (a test double, a custom class) is called through its own `run` with the public arguments
    only: it gets no store, and its quarantine record shows null for a failed cell."""
    run_into = getattr(adapter, "_run_into", None)
    with resident_mask_phase(sum(getattr(t, "num_rows", 0) for t in sources.values())) as rows_out:
        if run_into is None:
            result = adapter.run(plan, sources, **kwargs)
        else:
            result = run_into(plan, sources, failed, **kwargs)
        rows_out[0] = sum(t.num_rows for t in result.outputs.values())
    return result


__all__ = [
    "SUBSTRATE",
    "require_bool",
    "require_positive_int",
    "resident_mask_phase",
    "run_resident",
    "select_execution_adapter",
]
