"""What a finished run says beside its output: a Python fallback, memory it did not measure, or
fixed-width lines of different length.

The fallback: whether a run fell back to Python because the compiled companion is missing.

One decision, made once per run from the compiled plan: the CLI reads the answer off
`ExecutionResult.native_fallback_code` and prints it, so no caller keeps its own copy of the
strategy-to-kernel map. A static plan-and-probe predicate is used because SEQ and OOC write no
lane evidence for `route_summary`, so only this predicate answers the same on every route.
The result carries a registered reason code and never a column, table or value.
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
from collections.abc import Iterator, Mapping
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

from decoy_engine import reasons
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution.native._companion_status import (
    KernelAvailability,
    native_kernel_availability,
)
from decoy_engine.generation.pool import QualityWarning
from decoy_engine.profile._types import recorded_spreads

_LOG = logging.getLogger(__name__)

if TYPE_CHECKING:
    from decoy_engine.plan._types import Plan


def _needed_kernels(plan: Plan) -> frozenset[str]:
    """The compiled kernels the plan's mask columns ask for; generate columns do not count."""
    needed: set[str] = set()
    for _table, table_seed in plan.seed_envelope.per_table:
        for _column, seed in table_seed.per_column:
            spec = OPERATORS.get(seed.strategy)
            if spec is not None and spec.required_kernel is not None:
                needed.add(spec.required_kernel)
    return frozenset(needed)


def native_fallback_code(plan: Plan, availability: KernelAvailability | None = None) -> str | None:
    """`native_companion_missing` when the plan needs a compiled kernel and none of the kernels
    it needs is available; else None.

    `availability` is a test seam. Without it the companion is probed once, and only when the
    plan needs a kernel at all, so a Python-only plan pays nothing."""
    needed = _needed_kernels(plan)
    if not needed:
        return None
    probe = availability if availability is not None else native_kernel_availability()
    if any(getattr(probe, kernel) for kernel in needed):
        return None
    # A registered `ReasonCode` is the wire string itself; `str` drops the namespace carrier.
    return str(reasons.warning.NATIVE_COMPANION_MISSING)


def with_native_notice(result: Any, plan: Plan) -> Any:
    """`result` with `native_fallback_code` set, for the one call after `execute_route`.

    Setting it there, not inside a route, makes every route report the same way, and a run
    refused before it starts never claims a fallback. The notice is advisory and the job is
    done by now, so a failure here is logged without detail and leaves the field None."""
    try:
        code = native_fallback_code(plan)
    except Exception as exc:
        _LOG.debug("native fallback notice skipped (%s)", type(exc).__name__)
        return result
    return dataclasses.replace(result, native_fallback_code=code)


# A probe of fewer rows gets a log line only: a job that small does not run out of memory.
_NOTICE_ROWS = 20_000
_WHY = {
    "key_provider_object": "the mask key is a provider object; name global_settings."
    "mask_secret_ref to have it measured.",
    "registered_function": "the job draws from a registered Faker function, which the measuring "
    "process does not have.",
    "child_failed": "the measuring process gave no number.",
}
# What the run's probe attempts came to, told once when the run is over.
_PROBE: ContextVar[dict[str, Any] | None] = ContextVar("probe_state", default=None)


@contextlib.contextmanager
def memory_scope(key_provider: object) -> Iterator[None]:
    state = {"provider": key_provider is not None, "rows": None, "measured": False}
    token = _PROBE.set({**state, "cause": "child_failed"})
    try:
        yield
    finally:
        _PROBE.reset(token)


def child_lacks_key(config: Mapping[str, Any], handed: Mapping[str, Any]) -> bool:
    """True when the job's only key is a provider object, which no probe child can be given."""
    from decoy_engine.secret_providers import secret_requirements_for_config

    state = _PROBE.get() or {}
    if not (handed.get("key_provider") is not None or state.get("provider")):
        return False
    if (config.get("global_settings") or {}).get("mask_secret_ref"):
        return False
    if not secret_requirements_for_config(config):
        return False
    state["cause"] = "key_provider_object"
    return True


def child_lacks_function(config: Mapping[str, Any]) -> bool:
    """True when the job draws from a function of the caller: the child would measure other values."""
    from decoy_engine.execution.isolated._functions import registered_functions_of

    if next(registered_functions_of(config), None) is None:
        return False
    if (state := _PROBE.get()) is not None:
        state["cause"] = "registered_function"
    return True


def measurement_wanted(rows: int) -> None:
    """Call before a probe starts, so one that cannot start counts as wanted too."""
    if (state := _PROBE.get()) is not None:
        state["rows"] = max(rows, state["rows"] or 0)


def measurement_succeeded() -> None:
    if (state := _PROBE.get()) is not None:
        state["measured"] = True


def with_memory_notice(result: Any) -> Any:
    """Log, once, a run that wanted a measurement and got none; a large run also carries it."""
    from decoy_engine.generation.pool import QualityWarning

    state = _PROBE.get()
    if state is None or state["rows"] is None or state["measured"]:
        return result
    cause = state["cause"]
    _LOG.info("memory was not measured (%d rows): %s", state["rows"], cause)
    if state["rows"] < _NOTICE_ROWS:
        return result
    detail = {"cause": cause, "message": f"Memory was not measured: {_WHY[cause]}"}
    notice = QualityWarning(reasons.warning.MEMORY_NOT_MEASURED, "memory_probe", detail=detail)
    return dataclasses.replace(result, warnings=(*result.warnings, notice))


_LINE_LENGTHS = (
    "Lines of this fixed-width source differ in length from its first line. A value may have "
    "shifted into the next column."
)


def with_line_length_notice(result: Any) -> Any:
    """`result` with one warning for each fixed-width table whose lines differ in length.

    The counts come from the one fixed-width parser, which records them once per table."""
    notices = tuple(
        QualityWarning(
            code=reasons.warning.FIXED_WIDTH_LINE_LENGTHS_DIFFER,
            provider="fixed_width",
            detail={
                "table": table,
                "rows": spread.rows,
                "first_line": spread.first_line,
                "message": _LINE_LENGTHS,
            },
        )
        for table, spread in recorded_spreads().items()
    )
    return dataclasses.replace(result, warnings=(*result.warnings, *notices)) if notices else result
