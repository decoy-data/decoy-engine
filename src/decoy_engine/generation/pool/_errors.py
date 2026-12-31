"""Exception hierarchy for the pool package.

`GenerationError` covers value-generation failures at sample time
(canonicalization, dtype mismatches, uniqueness impossibility).
`PoolCapacityError` covers pool-construction + cache-budget failures.
Both are runtime errors; peers, not subclasses of `PlanCompileError`.
"""

from __future__ import annotations

from typing import NoReturn

from decoy_engine import reasons
from decoy_engine._execution_error import name_text
from decoy_engine.errors import DecoyError


class GenerationError(DecoyError):
    """Runtime failure inside the pool sampler or canonicalizer.

    Codes used in S5:

    - `deterministic_requires_source_and_namespace`: PoolSampler.sample called
      with `deterministic=True` but `source` or `namespace` missing.
    - `uniqueness_impossible`: UNIQUE-mode sample request larger than pool.
    - `dtype_unsafe`: output dtype is not safely convertible to source dtype.
    - `float_canonicalization_unsupported`: float source value at canonicalize
      time (the encoding would lock into the determinism envelope per R3).
    - `timezone_naive_datetime`: datetime source value without an explicit tz.
    - `null_canonicalization_unreachable`: null reached `_canonicalize_source`
      (nulls should be filtered at the mask layer before canonicalize).
    """

    def __init__(self, *, code: str, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}" if message else f"[{code}]")


class PoolCapacityError(DecoyError):
    """Pool-construction or cache-budget failure.

    Codes used in S5:

    - `provider_not_poolable`: PoolBuilder.build called for a provider whose
      CapabilityMatrix declares `poolable: False`.
    - `pool_exceeds_cache_budget`: PoolCache.put called with a pool larger
      than the entire cache budget (eviction cannot make room).
    - `pool_too_small_for_source`: pool_capacity_pre_flight detected a UNIQUE
      mode column whose source distinct count exceeds the configured pool size
      AND on_pool_exhaustion=fail.
    """

    def __init__(
        self,
        *,
        code: str,
        message: str = "",
        pool_bytes: int | None = None,
        max_bytes: int | None = None,
    ) -> None:
        self.code = code
        self.message = message
        # Structured only: never part of str(exc), so the text stays value-free.
        self.pool_bytes = pool_bytes
        self.max_bytes = max_bytes
        super().__init__(f"[{code}] {message}" if message else f"[{code}]")


# Fixed remedy sentence per refusal kind; never built from a value.
_DEFAULT_REMEDY = "Lower row_count, drop unique, or use a source with more values."
_KEYED_REMEDY = "Raise pool_size, or use fpe or hash for a column that must stay unique."
_REMEDY = {
    "unique": _KEYED_REMEDY,
    "match_source_cardinality": _KEYED_REMEDY,
    "scale_source_cardinality": _KEYED_REMEDY,
    "pool sample": "Lower the output row count, or use a pool with more distinct values.",
    "bundle sample": "Lower the output row count, or use a bundle pool with more distinct tuples.",
    "faker value": "Use a provider that returns plain values (text, numbers, dates, lists or dicts of those), or drop unique.",
}


def _count(name: str, value: int) -> int:
    # A bool or a str is refused without echoing it: the builder must never format a value
    # that came from generated or parent data.
    if type(value) is not int:
        raise TypeError(f"{name} must be an int")
    return value


def raise_uniqueness_impossible(
    *,
    needed: int,
    available: int,
    table: str | None = None,
    column: str | None = None,
    kind: str | None = None,
    row: int | None = None,
) -> NoReturn:
    """Raise the one `uniqueness_impossible` refusal, naming only places and counts.

    The single place that builds `GenerationError(code=UNIQUENESS_IMPOSSIBLE)`, for the
    masking sampler and for generate-side unique draws, so no caller can put a generated or
    parent value into the message. `table`, `column` and `kind` are config names; `needed`,
    `available` and `row` are counts. `row` is the zero-based row index reached when the
    domain ran out, shown one-based.
    """
    needed = _count("needed", needed)
    available = _count("available", available)
    named = table is not None and column is not None
    where = f"{name_text(table)}.{name_text(column)}" if named else "unique draw"
    what = f"unique {kind}" if kind is not None else "unique values"
    message = f"{where}: {what} needs {needed:,} distinct value(s) but only {available:,} exist"
    if row is not None:
        verb = (
            "a value that cannot be compared came at"
            if kind == "faker value"
            else "the domain ran out at"
        )
        message += f"; {verb} row {_count('row', row) + 1:,}"
    message += f". {_REMEDY.get(kind or '', _DEFAULT_REMEDY)}"
    raise GenerationError(code=reasons.runtime.UNIQUENESS_IMPOSSIBLE, message=message)


def native_type_not_admitted_error() -> GenerationError:
    """The one public error for an input column type the compiled kernels do not admit.

    The native detail formats the Arrow type, which carries field names and metadata values
    from the caller's data, so the message is fixed. Every compiled-kernel translator builds
    this error here, so the policy has a single definition."""
    return GenerationError(
        code=reasons.runtime.NATIVE_TYPE_NOT_ADMITTED,
        message="the native kernel does not admit the input column type",
    )


# Fixed remedy per own-value refusal (NO-OWN-VALUE section 4.3 and 4.7). Never built from a value.
# The description of each refusal is its registry summary, so the text exists in one place.
_OWN_VALUE_REMEDY: dict[str, str] = {
    reasons.runtime.OWN_VALUE_NO_ALTERNATIVE: (
        "Add more replacement values, or use redact for a constant."
    ),
    reasons.runtime.OWN_VALUE_FORCED_SWAP: (
        "For a sex column, put it in the same composite_person group as the first name so sex "
        "follows the masked name. Set sex_values if the column uses other labels."
    ),
    reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN: "Write the labels in the column's own type.",
}


def raise_own_value_refusal(
    code: str, *, table: str | None = None, column: str | None = None
) -> NoReturn:
    """Raise one of the three `own_value_*` run refusals, naming only the table and column.

    The single place that builds them, so no caller can put a label, key or count of the data
    into the message. `code` must be one of the three `reasons.runtime.OWN_VALUE_*` symbols.
    The error is raised with no cause and a suppressed context. Each branch names its own
    registry symbol, so the reason-code sentry sees every producer.
    """
    if code not in _OWN_VALUE_REMEDY:
        raise ValueError("code is not an own-value refusal")
    summary = reasons.REASONS[("runtime", code)].summary
    where = f"{table}.{column}" if table is not None and column is not None else "masking draw"
    message = f"{where}: {summary} {_OWN_VALUE_REMEDY[code]}"
    if code == reasons.runtime.OWN_VALUE_NO_ALTERNATIVE:
        raise GenerationError(
            code=reasons.runtime.OWN_VALUE_NO_ALTERNATIVE, message=message
        ) from None
    if code == reasons.runtime.OWN_VALUE_FORCED_SWAP:
        raise GenerationError(code=reasons.runtime.OWN_VALUE_FORCED_SWAP, message=message) from None
    raise GenerationError(
        code=reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN, message=message
    ) from None
