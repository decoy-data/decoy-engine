"""The frozen route view of a run's `quality_metrics`.

The engine already records `execution`, `auto_chunk`, `chunked_route` and
`resources.out_of_core` blocks. A caller that renders a run summary reads this one record
instead of those dict paths. A resource is reported as applied only from evidence a route wrote:
a configured cap alone never counts, so a route that never opened DuckDB or a native kernel
reports `None` / an empty tuple. Unknown keys are ignored; missing blocks give `route="unknown"`.

Nothing here carries a data value, an expression or a path: every field is a code, a mode name
or a number. Cap provenance (`auto`, a flag, an env var) belongs to whoever chose the cap, so
the caller passes the two source labels in.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from decoy_engine import reasons
from decoy_engine.execution._operator_registry import (
    ARROW_PYTHON,
    COMPILED_BACKENDS,
    NOT_OBSERVED,
    PANDAS_ORACLE,
)
from decoy_engine.execution.pipeline._route_plan import (
    final_lane,
    native_state,
    read_route_plan,
    registered_reason_code,
    route_label,
)
from decoy_engine.run_result import ROUTE_NAMES, route_name
from decoy_engine.run_result._route_names import ROUTE_AUTO_CHUNK, ROUTE_UNKNOWN

NATIVE_ADMITTED = "admitted"
NATIVE_NOT_INSTALLED = "not_installed"
NATIVE_DECLINED_PREFIX = "declined: "
# A native kernel that is missing or ABI-incompatible is reported under one code family:
# `<kernel>_extension_unavailable` / `<kernel>_ext_unavailable` (route namespace) and the
# physical companion's own code. One rule, so a new kernel needs no second list.
_NOT_INSTALLED_SUFFIXES = ("_extension_unavailable", "_ext_unavailable")
# The out-of-core and sequential routes publish one list of per-column disposition entries per
# strategy, at the top level of `quality_metrics`, under a key each writer registers
# (`out_of_core_<strategy>`, `sequential_<strategy>`). The prefix is the writers' shared naming
# rule, so a strategy added to either route is read without an edit here; a guard test checks
# every registered key against it.
_DISPOSITION_PREFIXES = ("out_of_core_", "sequential_")
# A REMAP entry that ran native and Python rows both (`_sequential_native_decisions.MIXED`).
MIXED_DISPOSITION = "mixed"
# Entries that say no backend ran: a column no kernel call touched, or a key copied from its
# parent (`none`, `inherited`). They are neither compiled nor Python evidence.
_NO_BACKEND_EVIDENCE = frozenset({"none", "inherited"})
# Two writers record a `python_scalar` entry at table preparation from the schema alone: the
# sequential route's declined FK key column and the out-of-core route's deferred REMAP. Neither
# says a row ran, so neither is execution evidence. The out-of-core join adds `python_rows` to
# its REMAP entries once it hashed child keys, which makes them evidence. A sequential REMAP
# record (same path word) counts rows and is always evidence.
DECLARED_KEY_PATH = "fk_key_declined"
DECLARED_REMAP_PATH = "fk_remap"
_OUT_OF_CORE_PREFIX = "out_of_core_"


@dataclass(frozen=True)
class RouteDecline:
    """The first cause that kept one routed table off the native lane.

    `column` and `strategy` are `None` for a table-wide cause. `code` is a registered `route`
    reason and `summary` its fixed text; no value, expression or exception text is carried."""

    table: str
    column: str | None
    strategy: str | None
    code: str
    summary: str


@dataclass(frozen=True)
class RouteSummary:
    """What route ran, why, and which resource settings the route actually applied."""

    route: str
    reason_code: str | None
    reason_text: str | None
    input_mode: str | None
    output_mode: str | None
    thread_cap: int | None
    thread_cap_source: str | None
    native_threads_applied: int | None
    duckdb_threads_applied: tuple[int, ...]
    out_of_core_memory_cap_bytes: int | None
    out_of_core_memory_cap_source: str | None
    out_of_core_memory_limits_applied_bytes: tuple[int, ...]
    native: str | None
    # True only when a column ran its planned backend and that backend is a registry-owned
    # compiled one. False: lane evidence exists but no compiled kernel ran (a decline, an idle
    # kernel, a Python-planned column). None: no lane evidence.
    native_executed: bool | None
    # Per routed table, its first decline: the unified-slice block, else the first usable
    # chunked `decline_records` entry. Empty when nothing declined.
    declines: tuple[RouteDecline, ...] = ()
    # Sorted distinct `executed_backend` over every lane column (unified-slice nodes and chunked
    # columns). Empty when no lane evidence exists.
    executed_backends: tuple[str, ...] = ()
    # True when any writer (slice node, chunked column, out-of-core or sequential disposition
    # entry) recorded a compiled call. Read this, not `native_executed`, to say a kernel ran.
    compiled_kernel_ran: bool = False
    # What the run's columns ran on: "compiled" (compiled, perhaps beside Arrow), "arrow" (Arrow
    # in Python only), "mixed" (compiled or Arrow beside Python columns), "python", or None when
    # no writer recorded a backend, or `not_observed` for a sequential or out_of_core run whose
    # masked columns published none.
    backend_mix: str | None = None
    # The plan the engine made before dispatch, read from `route_plan`; `None` for a run that
    # carries no plan block. `lane` is the planned lane. `planned_route` is a `route_name`.
    planned_route: str | None = None
    planned_reason_code: str | None = None
    lane: str | None = None
    # One entry per late change of route, in order.
    transitions: tuple[Mapping[str, str], ...] = field(default=(), hash=False)
    # The route that ran and the backend that ran on it, built by `route_label`.
    label: str | None = None
    # True when the run recorded a backend (`backend_mix` is not `None`), whichever route ran.
    # None when the backend was not observed (`backend_mix` is `not_observed`).
    native_applicable: bool | None = False
    # `native_state(...)`: `native`, `arrow`, `python`, `mixed`, or `None` with no backend evidence.
    native_state: str | None = None


def _block(metrics: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = metrics.get(key)
    return value if isinstance(value, Mapping) else {}


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _mode(block: Mapping[str, Any]) -> str | None:
    return _text_or_none(block.get("mode"))


def _distinct(values: list[Any]) -> tuple[int, ...]:
    return tuple(sorted({v for v in map(_int_or_none, values) if v is not None}))


def is_native_not_installed(code: str) -> bool:
    """Whether a native decline code means the compiled companion or a kernel is absent."""
    return code == reasons.physical.NATIVE_COMPANION_UNAVAILABLE or code.endswith(
        _NOT_INSTALLED_SUFFIXES
    )


@dataclass(frozen=True)
class _Unit:
    """One routed table's lane stamp and native evidence."""

    lane: Mapping[str, Any]
    chunked: Mapping[str, Any]


def _units(metrics: Mapping[str, Any]) -> list[_Unit]:
    """Every routed table's evidence: the single lane, the multi-table split or the mixed route."""
    lane = _block(metrics, "auto_chunk")
    by_table = _block(metrics, "chunked_route_by_table")
    if by_table:
        entries = _mappings(lane, "tables")
        return [
            _Unit(t, _block(by_table, name))
            for t in entries
            if t.get("dispatched") and isinstance(name := t.get("table"), str)
        ]
    mixed = _block(_block(metrics, "mixed_route"), "mask_tables")
    if mixed:
        return [
            _Unit(_block(m, "auto_chunk"), _block(m, "chunked_route"))
            for m in mixed.values()
            if isinstance(m, Mapping)
        ]
    if lane or "chunked_route" in metrics:
        return [_Unit(lane, _block(metrics, "chunked_route"))]
    return []


def _unit_status(chunked: Mapping[str, Any]) -> str | None:
    if not chunked:
        return None
    if chunked.get("native_admitted") is True:
        return NATIVE_ADMITTED
    code = _text_or_none(chunked.get("reroute_reason"))
    if code is None:
        return None
    if is_native_not_installed(code):
        return NATIVE_NOT_INSTALLED
    return f"{NATIVE_DECLINED_PREFIX}{code}"


def _native_status(units: list[_Unit]) -> str | None:
    """`admitted` when native ran for any table; else the first decline (not_installed first)."""
    found = {s for s in (_unit_status(u.chunked) for u in units) if s is not None}
    if NATIVE_ADMITTED in found:
        return NATIVE_ADMITTED
    return min(found, key=lambda s: (s != NATIVE_NOT_INSTALLED, s)) if found else None


def _native_executed(units: list[_Unit]) -> bool | None:
    """Whether a registry-owned compiled backend actually ran for any routed table."""
    evidence = [u.chunked for u in units if u.chunked]
    if not evidence:
        return None
    return any(
        chunked.get("native_admitted") is True
        and any(
            _text_or_none(col.get("planned_backend")) in COMPILED_BACKENDS
            and col.get("executed_backend") == col.get("planned_backend")
            for col in _mappings(chunked, "columns")
        )
        for chunked in evidence
    )


def _native_applied(units: list[_Unit]) -> int | None:
    """The clamp native actually ran with; a clamp recorded for a declined table is not evidence."""
    ran = [
        _int_or_none(_block(u.lane, "native_thread_clamp").get("applied"))
        for u in units
        if u.chunked.get("native_admitted") is True
    ]
    return max((v for v in ran if v is not None), default=None)


def _agreed_mode(units: list[_Unit], key: str) -> str | None:
    modes = {_mode(_block(u.lane, key)) for u in units}
    return modes.pop() if len(modes) == 1 else None


def _slice_decline(metrics: Mapping[str, Any]) -> RouteDecline | None:
    block = _block(metrics, "unified_slice_decline")
    return _decline(block, _text_or_none(block.get("strategy")))


def _decline(entry: Mapping[str, Any], strategy: str | None) -> RouteDecline | None:
    """One decline from a record dict, or None when the entry is malformed or unregistered."""
    code, table, column = entry.get("code"), entry.get("table"), entry.get("column")
    if not isinstance(code, str) or not isinstance(table, str):
        return None
    if column is not None and not isinstance(column, str):
        return None
    spec = reasons.find("route", code)
    if spec is None:
        return None
    return RouteDecline(table, column, strategy if column is not None else None, code, spec.summary)


def _mappings(container: Mapping[str, Any], key: str) -> tuple[Mapping[str, Any], ...]:
    """The mapping items of a list-valued evidence key; anything else reads as empty."""
    value = container.get(key)
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(v for v in value if isinstance(v, Mapping))


def _chunked_decline(chunked: Mapping[str, Any]) -> RouteDecline | None:
    strategies = {
        c["column"]: _text_or_none(c.get("strategy"))
        for c in _mappings(chunked, "columns")
        if isinstance(c.get("column"), str)
    }
    for entry in _mappings(chunked, "decline_records"):
        column = entry.get("column")
        if column is not None and not isinstance(column, str):
            continue
        found = _decline(entry, strategies.get(column) if column is not None else None)
        if found is not None:
            return found
    return None


def _declines(metrics: Mapping[str, Any], units: list[_Unit]) -> tuple[RouteDecline, ...]:
    chunked = [d for d in (_chunked_decline(u.chunked) for u in units) if d is not None]
    # A table-wide slice block (for example "not a single mask table" on a split job) must not
    # shadow a table's own chunked record, nor blame a table the chunked lane ran natively.
    own = {d.table for d in chunked}
    native = {
        t
        for u in units
        if u.chunked.get("native_admitted") is True and isinstance(t := u.chunked.get("table"), str)
    }
    sliced = _slice_decline(metrics)
    if sliced is not None and sliced.table not in own | native:
        return (sliced, *chunked)
    return tuple(chunked)


def _split_ran_pandas(metrics: Mapping[str, Any]) -> bool:
    """A split table that was not dispatched ran full frame on the pandas adapter.

    `source_rows` of 0 means nothing ran; `None` (unknown) counts as not empty."""
    return any(
        t.get("dispatched") is False and t.get("source_rows") != 0
        for t in _mappings(_block(metrics, "auto_chunk"), "tables")
    )


def _full_frame_backends(metrics: Mapping[str, Any]) -> set[str]:
    """The backends the adapter observed for the columns it masked, on any lane that ran it."""
    # What the adapter's dispatch point can record: the oracle, or the compiled kernel that drew.
    known = COMPILED_BACKENDS | {PANDAS_ORACLE}
    columns = _mappings(_block(metrics, "full_frame_backends"), "columns")
    return {b for c in columns if isinstance(b := c.get("executed_backend"), str) and b in known}


def _executed_backends(metrics: Mapping[str, Any], units: list[_Unit]) -> tuple[str, ...]:
    nodes = _block(_block(metrics, "unified_slice_activation"), "nodes").values()
    chunked = (c for u in units for c in _mappings(u.chunked, "columns"))
    found = {
        b
        for c in (*nodes, *chunked)
        if isinstance(c, Mapping) and isinstance(b := c.get("executed_backend"), str)
    }
    found |= _full_frame_backends(metrics)
    # A record without `route_plan` predates `full_frame_backends`: guess from the split table
    # entries. With the plan, the evidence block is the witness and a guess would only repeat it.
    if "route_plan" not in metrics and _split_ran_pandas(metrics):
        found.add(PANDAS_ORACLE)
    return tuple(sorted(found))


def _is_declaration(key: str, entry: Mapping[str, Any]) -> bool:
    """Whether a disposition entry is a preparation-time declaration, not a record of rows run."""
    path = entry.get("path")
    if path == DECLARED_KEY_PATH:
        return True
    minted = entry.get("python_rows")
    ran = isinstance(minted, int) and not isinstance(minted, bool) and minted > 0
    return path == DECLARED_REMAP_PATH and key.startswith(_OUT_OF_CORE_PREFIX) and not ran


def _disposition_backends(metrics: Mapping[str, Any]) -> set[str]:
    """Every `executed_backend` the out-of-core and sequential disposition entries name."""
    keys = [k for k in metrics if isinstance(k, str) and k.startswith(_DISPOSITION_PREFIXES)]
    return {
        b
        for key in keys
        for e in _mappings(metrics, key)
        if not _is_declaration(key, e) and isinstance(b := e.get("executed_backend"), str)
    }


def _backend_mix(backends: set[str]) -> tuple[bool, str | None]:
    """`(compiled_kernel_ran, backend_mix)` over every executed backend any writer named."""
    compiled = bool(backends & COMPILED_BACKENDS) or MIXED_DISPOSITION in backends
    arrow = ARROW_PYTHON in backends
    python = MIXED_DISPOSITION in backends or bool(
        backends - COMPILED_BACKENDS - _NO_BACKEND_EVIDENCE - {ARROW_PYTHON, MIXED_DISPOSITION}
    )
    if (compiled or arrow) and python:
        return compiled, "mixed"
    if compiled:
        return True, "compiled"
    if arrow:
        return False, "arrow"
    return False, "python" if python else None


def _label_route(route: str) -> str:
    """The route as a label names it: a known route name, else ``unknown``."""
    name = route_name(route)
    return name if name in ROUTE_NAMES else ROUTE_UNKNOWN


def route_summary(
    quality_metrics: Mapping[str, Any] | None,
    *,
    thread_cap_source: str | None = None,
    out_of_core_memory_cap_source: str | None = None,
) -> RouteSummary:
    """Read the route, its reason and the applied resources out of `quality_metrics`."""
    metrics = quality_metrics if isinstance(quality_metrics, Mapping) else {}
    execution = _block(metrics, "execution")
    lane = _block(metrics, "auto_chunk")
    ooc = _block(_block(metrics, "resources"), "out_of_core")
    units = _units(metrics)

    if final_lane(metrics) is not None:
        route = ROUTE_AUTO_CHUNK
    else:
        route = _text_or_none(execution.get("execution_mode")) or ROUTE_UNKNOWN
    reason_code = _text_or_none(execution.get("route_reason")) or _text_or_none(
        lane.get("lane_reason")
    )
    spec = reasons.find("route", reason_code)

    applied = _mappings(ooc, "applied")
    thread_cap = _int_or_none(ooc.get("thread_cap"))
    if thread_cap is None:
        requested = [_int_or_none(u.lane.get("native_threads")) for u in units]
        thread_cap = next((v for v in requested if v is not None), None)
    memory_cap = _int_or_none(ooc.get("memory_cap_bytes"))
    mixed_output = _mode(_block(_block(metrics, "mixed_route"), "output"))
    kernel_ran, mix = _backend_mix(
        {*_executed_backends(metrics, units), *_disposition_backends(metrics)}
    )
    plan = read_route_plan(metrics)
    planned_transitions = () if plan is None else plan.transitions
    label_route = _label_route(route)
    # Sequential and streamed out-of-core runs publish no dispatch evidence for an ordinary
    # column: say so, never leave a bare route that reads as one backend.
    if mix is None and label_route in {"sequential", "out_of_core"}:
        mix = NOT_OBSERVED

    return RouteSummary(
        route=route,
        reason_code=reason_code,
        reason_text=None if spec is None else spec.summary,
        input_mode=_agreed_mode(units, "input"),
        output_mode=mixed_output or _agreed_mode(units, "output"),
        thread_cap=thread_cap,
        thread_cap_source=thread_cap_source if thread_cap is not None else None,
        native_threads_applied=_native_applied(units),
        duckdb_threads_applied=_distinct([p.get("threads") for p in applied]),
        out_of_core_memory_cap_bytes=memory_cap,
        out_of_core_memory_cap_source=out_of_core_memory_cap_source if memory_cap else None,
        out_of_core_memory_limits_applied_bytes=_distinct(
            [p.get("memory_limit_bytes") for p in applied]
        ),
        native=_native_status(units),
        native_executed=_native_executed(units),
        declines=_declines(metrics, units),
        executed_backends=_executed_backends(metrics, units),
        compiled_kernel_ran=kernel_ran,
        backend_mix=mix,
        planned_route=None if plan is None else route_name(plan.route, plan.lane),
        planned_reason_code=None if plan is None else registered_reason_code(plan.route_reason),
        lane=None if plan is None else plan.lane,
        transitions=tuple(asdict(t) for t in planned_transitions),
        label=route_label(label_route, mix, planned_transitions),
        native_applicable=None if mix == NOT_OBSERVED else mix is not None,
        native_state=native_state(
            mix, kernel_ran, bool(_block(metrics, "unified_slice_activation"))
        ),
    )
