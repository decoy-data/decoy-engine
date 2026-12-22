"""Execution-adapter selection.

Pandas is the only masking adapter and the parity oracle every native route is
graded against; which compute backend runs a strategy is decided by the routing
layers and the native operator registry, never by a caller-chosen "substrate"
(see docs/execution-backends.md). The former `substrate` / `DECOY_SUBSTRATE`
knob and the `max_workers` / `fallback_to_pandas` no-ops were removed pre-GA.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from decoy_engine import reasons
from decoy_engine._execution_error import name_text
from decoy_engine.execution._errors import ExecutionError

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
    *,
    fpe_chunk_count: int = 4,
    native_enabled: bool = True,
    declared_text_types: Mapping[tuple[str, str], Any] | None = None,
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
    return cls(fpe_chunk_count=fpe_chunk_count, declared_text_types=declared_text_types)


def run_resident(
    adapter: Any, failed: FailedCells, plan: Any, sources: Mapping[str, Any], **kwargs: Any
) -> Any:
    """The pipeline's resident mask run: `adapter.run(plan, sources, **kwargs)`, filling `failed`.

    A pandas adapter takes `failed` through `_run_into`, which hands it to the `run` it calls, so
    a subclass that overrides `run` (and forwards to `super().run`) or only `_run_into` still
    shares the store and the exact failed cells reach quarantine. An adapter with no `_run_into`
    (a test double, a custom class) is called through its own `run` with the public arguments
    only: it gets no store, and its quarantine record shows null for a failed cell."""
    run_into = getattr(adapter, "_run_into", None)
    if run_into is None:
        return adapter.run(plan, sources, **kwargs)
    return run_into(plan, sources, failed, **kwargs)


__all__ = [
    "SUBSTRATE",
    "require_bool",
    "require_positive_int",
    "run_resident",
    "select_execution_adapter",
]
