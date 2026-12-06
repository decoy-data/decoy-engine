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

from typing import Any

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError as ExecutionError
from decoy_engine._execution_error import lazy_source_changed as lazy_source_changed
from decoy_engine.errors import ConfigError
from decoy_engine.reason_adapter import tag_exception
from decoy_engine.reasons import Phase, ReasonCode


class StrategyError(ExecutionError):
    """A strategy-internal failure, attributed to a named strategy."""

    def __init__(self, *, code: str, strategy: str, message: str = "") -> None:
        self.strategy = strategy
        super().__init__(code=code, message=f"strategy={strategy!r}: {message}")


def text_mask_unsupported_pair_error(column: str | None) -> StrategyError:
    """The value-free `StrategyError` a span whose detector cannot take its strategy maps to.

    Every route catches the tagged `PipelineValidationError` from `mask_cell`, then raises this
    AFTER its `except` block closes, so no `__cause__` or `__context__` carries the span. One
    function keeps the code and message identical on the handler, the native chunked route and the
    out-of-core route."""
    return StrategyError(
        code=reasons.runtime.UNSUPPORTED_STRATEGY,
        strategy="text_mask",
        message=f"column {column!r}: a span's detector cannot take its strategy.",
    )


def text_mask_fail_closed_error(column: str | None) -> StrategyError:
    """The value-free `StrategyError` a sub-floor fpe span with no `sub_floor_span` policy maps to.

    The handler, the native routes and the out-of-core route all raise this one error, so a
    consumer keying on the code or the text sees the same event on every route."""
    return StrategyError(
        code=reasons.runtime.FPE_UNENCRYPTABLE_DOMAIN,
        strategy="text_mask",
        message=(
            f"column {column!r}: a text span is outside the FPE domain of its charset. "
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

    def __init__(self, *, code: str, counts: dict[str, Any] | None = None) -> None:
        self.declared_casting_counts = counts
        super().__init__(code=code, message="A declared casting contract rejected a value.")


class QuarantineError(ExecutionError):
    """A protected-quarantine write, seal, access or retention failure (F06).

    ``cleanup_state`` reports how partial-artifact cleanup ended, apart from the original code."""

    def __init__(self, *, code: str, message: str = "", cleanup_state: str = "not_needed") -> None:
        self.cleanup_state = cleanup_state
        super().__init__(code=code, message=message)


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
