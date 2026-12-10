"""The thread count the current run resolved, readable from any layer.

The index draws behind faker, pool and windowed_date columns (`generation`) and the FF1 worker
pool (`execution`) need the run's count, but `generation` sits below `execution` and may not
import the pipeline that sets it. The value lives here, in a leaf that imports nothing from the
engine, so both sides read it without a back import.

A ContextVar so two runs in one process each see their own value, and `map_in_context` carries
it into worker threads.
"""

from __future__ import annotations

import contextvars
from collections.abc import Iterator
from contextlib import contextmanager

__all__ = ["run_native_threads", "run_native_threads_budget"]

_RUN_BUDGET: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "decoy_run_native_threads", default=None
)


@contextmanager
def run_native_threads(count: int) -> Iterator[None]:
    """Make `count` the run's thread budget for the body, and always clear it on exit."""
    token = _RUN_BUDGET.set(count)
    try:
        yield
    finally:
        _RUN_BUDGET.reset(token)


def run_native_threads_budget() -> int | None:
    """The enclosing run's thread count, or None outside a run."""
    return _RUN_BUDGET.get()
