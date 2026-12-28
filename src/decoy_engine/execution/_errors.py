"""Exception hierarchy for the execution adapter (engine-v2 S9).

`ExecutionError` covers boundary/runner failures (orphan-FK violations, a cyclic
work ordering, an unsupported strategy). `StrategyError` is a narrower subclass
that wraps a strategy-internal failure so the runner can attribute it to a named
strategy at the boundary.

Codes used in S9:
- `cyclic_work_ordering`: the work-node dependency graph has a cycle (a bug; FK
  + composite ordering constraints should be acyclic).
- `orphan_fk_violation`: an orphan FK row hit an OrphanPolicy of `fail`.
- `unsupported_strategy`: no concrete handler for the named strategy.
- `dtype_unsafe_at_boundary`: an Arrow<->pandas conversion would lose or corrupt dtype.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from inspect import signature
from typing import Any, Literal, ParamSpec, TypeVar

from decoy_engine import reasons
from decoy_engine._capacity.codes import MEMORY_FIT_COUNT_KEYS
from decoy_engine._execution_error import _CAPACITY_SEAL
from decoy_engine._execution_error import ExecutionError as ExecutionError
from decoy_engine._execution_error import lazy_source_changed as lazy_source_changed
from decoy_engine._execution_error import name_repr as name_repr
from decoy_engine._execution_error import name_text as name_text
from decoy_engine._execution_error import names_text as names_text
from decoy_engine.errors import ConfigError
from decoy_engine.reason_adapter import locate_failure, tag_exception
from decoy_engine.reasons import CleanupState, Phase, ReasonCode, ReasonContext

# Strategy names a `StrategyError` may carry that have no scalar handler: the generate-column
# names the runtime raises under. Every handler name comes from the handler registry itself.
_NON_HANDLER_STRATEGIES: frozenset[str] = frozenset({"constant", "from_parent", "lookup"})


def strategy_names() -> frozenset[str]:
    """The strategy names a `StrategyError` may carry as a field: every registered handler name
    plus `_NON_HANDLER_STRATEGIES`. Read from the registry on each call (a lazy import: the
    handlers import this module), so a new handler is allowed without a second list."""
    from decoy_engine.execution._strategies import SCALAR_HANDLERS

    return frozenset(SCALAR_HANDLERS) | _NON_HANDLER_STRATEGIES


class StrategyError(ExecutionError):
    """A strategy-internal failure, attributed to a named strategy. ``.strategy`` is kept only
    when it is one of `strategy_names()`; the text is the code's summary."""

    _FIELDS = ("strategy", "table")

    def __init__(self, *, code: str, strategy: str, message: str = "", text: object = None) -> None:
        self.strategy = strategy if type(strategy) is str and strategy in strategy_names() else None
        self.table: str | None = None  # set by the route that knows it (`locate_failure`)
        super().__init__(code=code, message=message, text=text)


def sequential_fit_counts(
    lower_bound_bytes: int, budget_bytes: int, host_limit_bytes: int
) -> dict[str, int]:
    """The three byte figures of a sequential memory verdict, under their registered count keys.

    The one mapping the refusal record and the fit notice share, so the two cannot drift.
    """
    return dict(
        zip(MEMORY_FIT_COUNT_KEYS, (lower_bound_bytes, budget_bytes, host_limit_bytes), strict=True)
    )


def text_mask_unsupported_pair_error(column: str | None) -> StrategyError:
    """The value-free `StrategyError` a span whose detector cannot take its strategy maps to.

    Every route catches the tagged `PipelineValidationError` from `mask_cell`, then raises this
    AFTER its `except` block closes, so no `__cause__` or `__context__` carries the span. One
    function keeps the code and message identical on the handler, the native chunked route and the
    out-of-core route."""
    return StrategyError(
        code=reasons.runtime.UNSUPPORTED_STRATEGY,
        strategy="text_mask",
        message=f"column {name_repr(column)}: a span's detector cannot take its strategy.",
    )


def text_mask_fail_closed_error(column: str | None) -> StrategyError:
    """The value-free `StrategyError` a sub-floor fpe span with no `sub_floor_span` policy maps to.

    The handler, the native routes and the out-of-core route all raise this one error, so a
    consumer keying on the code or the text sees the same event on every route."""
    return StrategyError(
        code=reasons.runtime.FPE_UNENCRYPTABLE_DOMAIN,
        strategy="text_mask",
        message=(
            f"column {name_repr(column)}: a text span is outside the FPE domain of its charset. "
            "The engine fails closed rather than silently choose a sub_floor_span fallback."
        ),
    )


def vault_requires_resident_output() -> ExecutionError:
    """B-6 D1 boundary rule B0: a file-vault writer where the engine does not hold every output row.

    With a `sink` the engine commits output inside the run, and a chunked entry yields chunks the
    caller publishes as they arrive; either way the caller could write the vault only after
    output it reverses is already public. The text is the registered summary, nothing else.
    """
    return ExecutionError(
        code=reasons.runtime.VAULT_REQUIRES_RESIDENT_OUTPUT,
        message=reasons.get("runtime", reasons.runtime.VAULT_REQUIRES_RESIDENT_OUTPUT).summary,
    )


class DeclaredCastRouteError(ExecutionError):
    """A route or sink cannot honour a declared casting contract (F06); refused before any
    source is read. Its codes live in the ``route`` reason namespace (the adapter maps the class)."""


class DeclaredCastValueError(ExecutionError):
    """A ``fail``-policy parse or format failure (F06). ``declared_casting_counts`` is value-free
    evidence of how far the run got (`completeness: partial_before_abort`)."""

    _FIELDS = ("declared_casting_counts", "table")

    def __init__(self, *, code: str, counts: dict[str, Any] | None = None) -> None:
        self.declared_casting_counts = counts
        self.table: str | None = None
        super().__init__(code=code)


class QuarantineError(ExecutionError):
    """A protected-quarantine write, seal, access or retention failure (F06).

    ``cleanup_state`` reports how partial-artifact cleanup ended, apart from the original code. A
    value outside `CleanupState` is stored as None."""

    _FIELDS = ("cleanup_state",)

    def __init__(self, *, code: str, message: str = "", cleanup_state: str = "not_needed") -> None:
        known = isinstance(cleanup_state, str) and cleanup_state in _CLEANUP_STATES
        self.cleanup_state = cleanup_state if known else None
        super().__init__(code=code, message=message)


_CLEANUP_STATES = frozenset(state.value for state in CleanupState)


def capacity_message(
    code: ReasonCode, *, needed_bytes: int, kill_ceiling_bytes: int, remedy: str
) -> str:
    """The one text of a capacity refusal: the code's registered summary, the two figures, a remedy.

    Numbers and a fixed remedy only: no table, column, path or value can reach it. The summary is
    looked up in the code's own namespace, so a refusal cannot carry another reason's wording.
    """
    summary = reasons.get(code.namespace, code).summary
    return (
        f"{summary} The figure checked is {needed_bytes} bytes and the memory ceiling is "
        f"{kill_ceiling_bytes} bytes. {remedy}"
    )


def nonfk_full_frame_capacity_error(
    *, needed_bytes: int, kill_ceiling_bytes: int
) -> ExecutionError:
    """A job with no foreign keys would hold more than the kill ceiling on the full-frame route.

    The one place the refusal is built, for every phase and the physical compiler. Numbers and
    remedies only: no table, column, path or value reaches the text. Callers raise it outside any
    `except`, so it has no `__cause__` or `__context__`.
    """
    return ExecutionError(
        code=reasons.runtime.NONFK_FULL_FRAME_CAPACITY_EXCEEDED,
        message=capacity_message(
            reasons.runtime.NONFK_FULL_FRAME_CAPACITY_EXCEEDED,
            needed_bytes=needed_bytes,
            kill_ceiling_bytes=kill_ceiling_bytes,
            remedy="Run on a machine with more memory, or reduce the table's rows or columns.",
        ),
    )


_BOUNDED_REMEDY = (
    "Reduce the job size, make it out-of-core-eligible, or force execution_mode='full_frame' "
    "to override at your own memory risk."
)


def _count(value: int) -> int:
    """A refusal figure: a real `int` (not a `bool`) that is not negative."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("a capacity figure must be an int")
    if value < 0:
        raise ValueError("a capacity figure must not be negative")
    return value


@dataclass(frozen=True)
class PricedCapacity:
    """A refusal whose compared figure is known: the estimate, the banded figure, the budget."""

    estimate_bytes: int
    banded_bytes: int
    budget_bytes: int
    host_limit_bytes: int
    route: Literal["full_frame", "sequential"]

    def __post_init__(self) -> None:
        for figure in (
            self.estimate_bytes,
            self.banded_bytes,
            self.budget_bytes,
            self.host_limit_bytes,
        ):
            _count(figure)
        if self.route not in ("full_frame", "sequential"):
            raise TypeError("a priced capacity names the full_frame or sequential route")


@dataclass(frozen=True)
class RowThresholdCapacity:
    """A refusal on the largest mask table's row count against the full-frame reject threshold."""

    rows: int
    threshold_rows: int
    count_kind: Literal["exact", "estimated"]

    def __post_init__(self) -> None:
        _count(self.rows)
        _count(self.threshold_rows)
        if self.count_kind not in ("exact", "estimated"):
            raise TypeError("a row count is exact or estimated")


@dataclass(frozen=True)
class UnpricedCapacity:
    """A refusal with no figure to show: the table cannot be priced before it is read.

    `code` and `basis` are closed sets, so free text cannot enter the message through this case.
    """

    code: ReasonCode
    basis: Literal["lazy_transform", "byte_estimate"]

    def __post_init__(self) -> None:
        if (
            not isinstance(self.code, ReasonCode)
            or self.code != reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED
        ):
            raise TypeError("an unpriced capacity refusal takes a registered, allowed reason code")
        if self.basis not in ("lazy_transform", "byte_estimate"):
            raise TypeError("an unpriced capacity refusal names a known basis")


CapacityCase = PricedCapacity | RowThresholdCapacity | UnpricedCapacity


def _known_reason(value: object) -> str:
    """A registered reason code, or the fixed `not_admitted`.

    Registry membership is the only trust: a caller of the public physical-plan compiler can pass
    any lowercase string as a reject code, and that string must never reach the message.
    """
    return value if isinstance(value, str) and reasons.is_registered(value) else "not_admitted"


def fk_capacity_refusal(
    case: CapacityCase, *, sequential_reason: str, ooc_code: str | None
) -> ExecutionError:
    """The one builder of a linked job's capacity refusal (`fk_full_frame_oom_risk_rejected` and
    its `_estimated` form); the sentry `test_fk_capacity_raise_uses_factory` keeps every raise here.

    The case type selects the code. The text holds the code's registered summary, integers and
    registered codes only: no table, column, path or value can reach it. Callers raise the result
    outside any `except`, so it has no `__cause__` or `__context__`.
    """
    reason = _known_reason(sequential_reason)
    ooc = _known_reason(ooc_code)
    bounded = f"No bounded route applies (out-of-core: {ooc}; sequential: {reason})."
    if isinstance(case, UnpricedCapacity):
        code = case.code
        if case.basis == "lazy_transform":
            detail = (
                "A table that declares transforms is not resident when routing runs (a lazy "
                "or loader-supplied source; the isolated worker reads relationship sources "
                f"lazily), so its size cannot be priced. No bounded route applies ({reason}). "
                "Make the job sequential-eligible, or force execution_mode='full_frame' (or "
                "isolate=False when running isolated) to override at your own memory risk."
            )
        else:
            detail = (
                "The memory estimate does not confirm a full-frame fit, and no bounded route "
                f"applies (out-of-core: {ooc}; sequential: {reason}). {_BOUNDED_REMEDY}"
            )
    elif isinstance(case, RowThresholdCapacity):
        if case.count_kind == "exact":
            code = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED
            detail = (
                f"The largest reported mask-table row count is {case.rows:,} (exact count). The "
                f"full-frame reject threshold is {case.threshold_rows:,} rows. {bounded} {_BOUNDED_REMEDY}"
            )
        else:
            code = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED
            detail = (
                f"The largest reported mask-table row count is about {case.rows:,} (estimated "
                f"count). The full-frame reject threshold is {case.threshold_rows:,} rows. {bounded} "
                "Convert the source to Parquet for an exact count, or pass an explicit "
                "execution_mode."
            )
    elif isinstance(case, PricedCapacity):
        if case.route == "sequential":
            # A strict lower bound, so the text names no band and no bounded route.
            summary = reasons.get(
                "runtime", reasons.runtime.FK_SEQUENTIAL_CAPACITY_EXCEEDED
            ).summary
            refusal = ExecutionError(
                code=reasons.runtime.FK_SEQUENTIAL_CAPACITY_EXCEEDED,
                message=(
                    f"{summary} The lower bound is {case.estimate_bytes} bytes, the budget is "
                    f"{case.budget_bytes} bytes and the host limit is {case.host_limit_bytes} "
                    "bytes. Run on a machine with more memory, or reduce the job size."
                ),
                _seal=_CAPACITY_SEAL,
            )
            # The record is the value-free carrier of the same three figures; a reader never
            # parses the message. Its phase is `resolve`, as the fit notice's is.
            counts = sequential_fit_counts(
                case.estimate_bytes, case.budget_bytes, case.host_limit_bytes
            )
            tag_exception(
                refusal,
                reasons.runtime.FK_SEQUENTIAL_CAPACITY_EXCEEDED,
                phase=Phase.RESOLVE,
                context=ReasonContext.build(counts=counts),
            )
            return refusal
        code = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED
        detail = (
            f"The estimate is {case.estimate_bytes} bytes. With its 30% error band that is "
            f"{case.banded_bytes} bytes, which is not under the budget of {case.budget_bytes} "
            f"bytes. The host limit is {case.host_limit_bytes} bytes. {bounded} {_BOUNDED_REMEDY}"
        )
    else:
        raise TypeError("an unknown capacity case")
    message = f"{reasons.get(code.namespace, code).summary} {detail}"
    # One literal registry reference per code, so the producer inventory names each of them.
    if code == reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED:
        return ExecutionError(
            code=reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED,
            message=message,
            _seal=_CAPACITY_SEAL,
        )
    return ExecutionError(
        code=reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED, message=message, _seal=_CAPACITY_SEAL
    )


def seq_ineligible(message: str) -> ConfigError:
    """An explicit ``execution_mode="sequential"`` for a job that is not eligible for it.

    Exactly a ``ConfigError`` (the public type is pinned) carrying the typed, engine-authored
    ``route.sequential_ineligible`` identity, so the governor reroutes on the identity and never
    on message text: a general `ConfigError` whose text says the same thing cannot steer routing.
    """
    return _tagged(ConfigError(message), reasons.route.SEQUENTIAL_INELIGIBLE)


def ooc_ineligible(message: str) -> ConfigError:
    """An explicit ``execution_mode="out_of_core"`` for a job that is not eligible for it."""
    return _tagged(ConfigError(message), reasons.route.OUT_OF_CORE_INELIGIBLE)


def loader_table_undeclared(table: str) -> ConfigError:
    """A loader table the config masks but never declares under `sources:`; refused before a read."""
    summary = reasons.get("config", reasons.config.LOADER_TABLE_UNDECLARED).summary
    return _tagged(
        ConfigError(f"table {table!r}: {summary}"), reasons.config.LOADER_TABLE_UNDECLARED
    )


def declared_table_dropped(table: str) -> ConfigError:
    """A declared, supplied table the compiled plan holds no work for."""
    summary = reasons.get("config", reasons.config.DECLARED_TABLE_DROPPED).summary
    return _tagged(
        ConfigError(f"table {table!r}: {summary}"), reasons.config.DECLARED_TABLE_DROPPED
    )


def _tagged(exc: ConfigError, reason: ReasonCode) -> ConfigError:
    tag_exception(exc, reason, phase=Phase.RESOLVE)
    return exc


def text_splice_error(code: str) -> ExecutionError:
    """The fixed engine error for one raw `text_splice_*` code; any other code is output_invalid.

    The message is the registered summary alone, so nothing the extension said and nothing a cell
    held reaches a log or a response."""
    if code == "text_splice_unsupported_type":
        return ExecutionError(
            code=reasons.runtime.TEXT_SPLICE_UNSUPPORTED_TYPE,
            message=reasons.get("runtime", "text_splice_unsupported_type").summary,
        )
    if code == "text_splice_catalog_mismatch":
        return ExecutionError(
            code=reasons.runtime.TEXT_SPLICE_CATALOG_MISMATCH,
            message=reasons.get("runtime", "text_splice_catalog_mismatch").summary,
        )
    if code == "text_splice_contract_mismatch":
        return ExecutionError(
            code=reasons.runtime.TEXT_SPLICE_CONTRACT_MISMATCH,
            message=reasons.get("runtime", "text_splice_contract_mismatch").summary,
        )
    if code == "text_splice_unknown_detector":
        return ExecutionError(
            code=reasons.runtime.TEXT_SPLICE_UNKNOWN_DETECTOR,
            message=reasons.get("runtime", "text_splice_unknown_detector").summary,
        )
    return ExecutionError(
        code=reasons.runtime.TEXT_SPLICE_OUTPUT_INVALID,
        message=reasons.get("runtime", "text_splice_output_invalid").summary,
    )


_P = ParamSpec("_P")
_R = TypeVar("_R")


def names_the_column(run: Callable[_P, _R]) -> Callable[_P, _R]:
    """A `StrategyError` leaves `run` with the table and column it stopped on: `column` is an
    argument of `run`, the table is its `ctx.current_table`."""

    @wraps(run)
    def named(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        try:
            return run(*args, **kwargs)
        except StrategyError as exc:
            bound: dict[str, Any] = signature(run).bind(*args, **kwargs).arguments
            locate_failure(exc, getattr(bound["ctx"], "current_table", ""), bound["column"])
            raise

    return named
