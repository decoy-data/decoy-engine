"""The facts the current run resolved or observed, readable from any layer: its thread count and
whether a compiled index kernel drew for the node now running.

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

__all__ = [
    "KernelWitness",
    "kernel_witness",
    "note_compiled_index_kernel",
    "run_native_threads",
    "run_native_threads_budget",
]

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


class KernelWitness:
    """Whether the compiled index kernel drew while the witness was open."""

    compiled = False


_WITNESS: contextvars.ContextVar[KernelWitness | None] = contextvars.ContextVar(
    "decoy_kernel_witness", default=None
)


@contextmanager
def kernel_witness() -> Iterator[KernelWitness]:
    """Open a witness for the body. The draw site (`generation`) notes into it; the dispatch
    point (`execution`) reads it, so the evidence names the kernel that ran, never the one planned."""
    witness = KernelWitness()
    token = _WITNESS.set(witness)
    try:
        yield witness
    finally:
        _WITNESS.reset(token)


def note_compiled_index_kernel(drew: bool = True) -> None:
    """Record that the compiled index kernel drew (`drew`), when a witness is open."""
    witness = _WITNESS.get()
    if witness is not None and drew:
        witness.compiled = True
