"""top_code strategy (HC-3b): numeric top-coding / bottom-coding generalization.

Established SDC (statistical disclosure control) methodology: top-coding and
bottom-coding a rare distribution tail into a single aggregate category, per
the U.S. Census Bureau's disclosure-avoidance handbooks and the Eurostat SDC
guidelines. The motivating requirement is HIPAA Safe Harbor
Sec. 164.514(b)(2)(i)(C): every age over 89 must be aggregated into a single
"90 or older" category -- shipped here as the "hipaa_age" preset
(cap=89, over_label="90+").

Mirrors bucketize's (`_bucketize.py`) coercion + fail-closed pattern exactly:
a config with no resolvable bound must never let the column pass through
unmasked (`_resolve_top_bound` returning `None` raises `StrategyError`, backed
by `plan/_checks_top_code.py` at compile time), and a non-null cell that fails
numeric coercion is a recorded `RowError`, never a silent keep-original.

Every coercible cell -- in-range or tail -- renders to a string, so the column
never carries two Python types at once: a column that kept in-range cells as
native numerics while tail cells became string labels would hold both an int
and a str in one pandas object column, and the engine's single Arrow<->pandas
conversion site (`_pandas_adapter.py` S9 spec Sec 3/7) infers ONE Arrow type
per column -- `pa.Table.from_pandas` raises `ArrowInvalid` the instant a column
holds both a kept int and a generalized str, which is the HIPAA age>89 column's
ordinary shape (most ages are in-range, a few are 90+).

CRITICAL -- the in-range string is CANONICAL, not `raw_column.astype(str)`: an
integral value renders WITHOUT a trailing ".0" (67, not 67.0), derived from the
coerced numeric rather than the raw column's inferred dtype. This is load-
bearing for the `CHUNK_SAFE_STRATEGIES` membership. On the chunked self-masking
route a non-FK numeric column ingests as pandas `int64` in a null-free chunk but
widens to `float64` in a null-bearing one (the Arrow int64+null widening; see
`_chunked_fk.py`), so `raw.astype(str)` would emit "67" in one chunk and "67.0"
in another for the SAME value -- output depending on the chunk boundary, which
breaks the byte-identical-to-full-frame guarantee `run_mask_pipeline_chunked`
makes and splits GROUP BY/JOIN groups. Rendering from the coerced numeric with
integral values normalized (mirroring bucketize's `.astype("Int64")`
normalization, not its raw whole-column `.astype(str)`) makes `str(value)` a
pure function of the value -- identical across chunk boundaries. The in-range
cell's numeric CONTENT is preserved
exactly; only its Python type changes, so utility on the untouched majority
survives.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, TypeGuard

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import name_repr
from decoy_engine.contracts.bucketize_width import EXACT_INT_BOUND
from decoy_engine.contracts.label_text import is_utf8_text
from decoy_engine.execution._adapter import (
    StrategyContext,
    StrategyOption,
    option,
    provider_config_to_dict,
    require_shape_declared,
)
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._row_errors import RowError
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.internal.pandas_compat import parse_source_numbers
from decoy_engine.plan._types import ColumnSeed

# Single source of truth for known presets, reused by the compile-time check
# (plan/_checks_top_code.py) so the two can never drift out of sync.
_PRESETS: dict[str, dict[str, Any]] = {
    "hipaa_age": {"cap": 89, "over_label": "90+"},
}

# A cap/floor at or past 2**53 cannot be compared exactly against a null-bearing column
# (Arrow int64+null widens to float64 on ingest), so a true tail value could round DOWN to the
# cap and escape generalization -- a silent leak that reproduces. Bounds must stay strictly
# inside [-2**53, 2**53]; the check module rejects the rest at compile, this is the handler
# backstop. The limit itself is `contracts.bucketize_width.EXACT_INT_BOUND`; the old private
# name stays as an alias for callers inside this module.
_MAX_EXACT_INT: int = EXACT_INT_BOUND


def _is_usable_bound(value: Any) -> TypeGuard[int | float]:
    """A cap/floor is usable only if it is a real, finite number strictly inside
    the exactly-representable integer range. Rejects bool, non-numeric, NaN/inf,
    and |value| >= 2**53. `math.isfinite` is only called on floats so a huge
    Python int (e.g. 10**400) is classified by magnitude, never an OverflowError.

    A `TypeGuard` (not a plain `bool`) so mypy narrows a validated `cap`/`floor`
    from `Any` to `int | float` at the call site -- the resolver return types
    stay honest without a cast."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return abs(value) < _MAX_EXACT_INT


# Outcome tags for _parse_exact (see _classify_object). "int" carries the exact
# whole number; "bad" is a non-numeric cell (per-row RowError, keep original);
# "frac" is a coercible but non-integral value (a decimal / fractional float),
# which fails the whole object column closed rather than routing it through
# float64 where a sub-ULP tail value would collapse into range (D1 = A').
def _parse_exact(value: Any) -> tuple[str, int | Decimal]:
    """Interpret one object-column cell WITHOUT float64 coercion.

    Returns ("int", v) for a value whose exact mathematical content is an integer
    (native int, integral float, integral Decimal, or an integer-valued numeric
    string), ("frac", 0) for a finite non-integral numeric value, or ("bad", 0)
    for a non-numeric / non-finite / bool cell (the second element is unused for
    those tags). `Decimal(str(value))` gives an EXACT decimal reading of a string
    or Decimal so "89.0000000000000001" is seen as fractional (it never becomes
    89.0), a distinction float64 cannot make. A text or Decimal cell keeps its Decimal, which
    compares exactly with a bound: `int` of `1e2147483648` would write out two billion digits.
    """
    if isinstance(value, bool):
        # A bool in a numeric top_code column is not a meaningful age/score;
        # treat it as a format error rather than silently coercing True -> 1.
        return ("bad", 0)
    if isinstance(value, int):
        return ("int", value)  # arbitrary precision, always exact
    if isinstance(value, float):
        if not math.isfinite(value):
            return ("bad", 0)
        return ("int", int(value)) if value.is_integer() else ("frac", 0)
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return ("bad", 0)
    if not dec.is_finite():
        return ("bad", 0)
    return ("int", dec) if dec == dec.to_integral_value() else ("frac", 0)


def _whole_text(exact: int | Decimal) -> str | None:
    """The digits of a whole number, or None when it is longer than Python writes out."""
    if exact == 0:
        return "0"
    limit = sys.get_int_max_str_digits() if hasattr(sys, "get_int_max_str_digits") else 0
    if isinstance(exact, Decimal) and limit and exact.adjusted() >= limit:
        return None  # before `int`, which would build the number first
    try:
        return str(int(exact))
    except ValueError:
        return None


@dataclass(frozen=True)
class TopCodeSettings:
    """The resolved top_code config: cap and over label, plus the optional floor and under label.

    Built once from the column's config by ``resolve_top_code_settings``; the handler, the array
    operator and the physical route all read these fields and never the raw config.
    """

    cap: int | float
    over_label: str
    floor: int | float | None
    under_label: str | None


def resolve_top_code_settings(cfg: Mapping[str, Any], column: str) -> TopCodeSettings:
    """Resolve cap, labels and the optional floor from ``cfg``, failing closed.

    An unresolvable bound, or a floor without its label, raises ``StrategyError`` rather than
    leave a tail unmasked.
    """
    bound = TopCodeStrategyHandler._resolve_top_bound(dict(cfg))
    if bound is None:
        raise StrategyError(
            code=reasons.runtime.TOP_CODE_BOUNDS_UNRESOLVABLE,
            strategy="top_code",
            message=(
                f"column {name_repr(column)} uses top_code but neither a known preset nor a "
                "resolvable numeric cap with a non-empty UTF-8 over_label is configured."
            ),
        )
    floor, under_label = TopCodeStrategyHandler._resolve_bottom_bound(dict(cfg))
    return TopCodeSettings(bound[0], bound[1], floor, under_label)


def _classify_numeric(
    nums: pd.Series, settings: TopCodeSettings
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    """Over, under and in-range masks of a numeric series, and the in-range text.

    The in-range string is canonical, not ``astype(str)`` of the raw column (see the module
    docstring): an integral value prints without ``.0`` whatever dtype the column ingested as.
    """
    over_mask = nums.notna() & (nums > settings.cap)
    if settings.floor is not None and settings.under_label is not None:
        under_mask = nums.notna() & (nums < settings.floor)
    else:
        under_mask = pd.Series(False, index=nums.index)
    in_range_mask = nums.notna() & ~over_mask & ~under_mask

    if pd.api.types.is_integer_dtype(nums.dtype):
        # NumPy and nullable integer dtypes print ".0"-free and exact. A pyarrow-backed integer
        # column prints through float64 when it holds a null ("-1.0", and digits lost past 2**53),
        # so it renders each present cell as a Python int, the text the kernel prints.
        in_range_str = nums.astype(str)
        if isinstance(nums.dtype, pd.ArrowDtype):
            in_range_str = nums.astype(object).map(lambda v: None if pd.isna(v) else str(int(v)))
    else:
        # Float dtype (nulls widened it, or genuine floats): an integral
        # value renders "67.0", so strip the ".0" via Python's
        # arbitrary-precision int -- NOT a fixed-width `.astype("int64")`,
        # which SILENTLY overflows/wraps negative above 2^63.
        n_float = nums.astype("float64")
        integral = nums.notna() & np.isfinite(n_float) & (n_float == np.floor(n_float))
        in_range_str = nums.astype(str)  # fractional / non-finite fallback
        in_range_str[integral] = n_float[integral].map(lambda v: str(int(v)))
    return over_mask, under_mask, in_range_mask, in_range_str


def render_exceptional_top_code(nums: pd.Series, settings: TopCodeSettings) -> pd.Series:
    """Labels for a few positions, rendered by the handler's own code with the dtype kept.

    For the valid-NaN rows of a pandas extension column: an extension NaN is a present value that
    prints ``nan``, while an ordinary float NaN is missing and comes back null.
    """
    over, under, in_range, in_range_str = _classify_numeric(nums, settings)
    out = pd.Series(np.full(len(nums), None, dtype=object), index=nums.index)
    out = out.where(~in_range, in_range_str)
    out = out.where(~over, settings.over_label)
    return out.where(~under, settings.under_label)


def top_code_warning(column: str, over_count: int, under_count: int) -> QualityWarning | None:
    """The audit warning for one column, or None when nothing was generalized.

    The detail holds counts only. The counts are local to the frame or chunk they were taken on.
    """
    if not (over_count or under_count):
        return None
    return QualityWarning(
        code=reasons.warning.TOP_CODE_GENERALIZED,
        provider="top_code",
        column=column,
        detail={"over_count": over_count, "under_count": under_count},
    )


class TopCodeStrategyHandler:
    """Generalize the rare tail(s) of a numeric column into an aggregate label."""

    name: str = "top_code"
    namespace_required: bool = False
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = (
        option("cap", "int", 89, required=True),
        option("over_label", "str", "90+", required=True),
        option("floor", "int", 40),
        option("under_label", "str", "under 40"),
    )
    offer_in_wizard: bool = True

    def output_arrow_type(self, provider_config: Any, source_type: Any) -> pa.DataType | None:
        """The Arrow type of every cell `run` writes: a label or the value's text, over any source."""
        return pa.string()

    def run(
        self,
        df: pd.DataFrame,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[pd.DataFrame, list[QualityWarning]]:
        cfg = provider_config_to_dict(plan.provider_config)
        require_shape_declared("top_code", column, ctx)
        settings = resolve_top_code_settings(cfg, column)
        cap, over_label = settings.cap, settings.over_label
        floor, under_label = settings.floor, settings.under_label

        col = df[column]

        if pd.api.types.is_object_dtype(col.dtype):
            # Object/string/Decimal source (D1 = A'): a `pd.to_numeric`
            # here would route exact source values through float64, collapsing a
            # sub-ULP tail value into range (the leak) and distinct large ints
            # onto one double. Parse each cell EXACTLY instead, quarantine the
            # non-numeric ones per-row, and fail the whole column closed if any
            # value is fractional. Native int/float columns skip this (int is
            # exact; a genuine float lives in its inherent float domain).
            over_mask, under_mask, in_range_mask, in_range_str = self._classify_object_column(
                col, column, cap, floor, under_label, ctx
            )
        else:
            nums = parse_source_numbers(col)

            # A non-null cell that fails numeric coercion is a per-row format
            # error, NOT a silent keep-original (trap T4): the original value is
            # left in place in the frame, but the failure is recorded so it never
            # reaches the main output unflagged (`_pipeline.py`'s quarantine gate).
            non_null_and_uncoercible = col.notna() & nums.isna()
            for i in np.flatnonzero(non_null_and_uncoercible.to_numpy()):
                ctx.row_errors.append(
                    RowError(
                        column=column,
                        row_index=int(i),
                        trigger="format_error",
                        reason="value is not numeric under top_code",
                    )
                )

            over_mask, under_mask, in_range_mask, in_range_str = _classify_numeric(nums, settings)

        # A null or non-null-uncoercible cell is carried through byte-for-byte
        # unchanged (null passthrough is not a leak; the uncoercible cell is the
        # trap-T4 case handled by the RowError above, never silently rewritten).
        result = col.astype(object).copy()
        result = result.where(~in_range_mask, in_range_str)
        result = result.where(~over_mask, over_label)
        result = result.where(~under_mask, under_label)
        df[column] = result

        over_positions = np.flatnonzero(over_mask.to_numpy())
        under_positions = np.flatnonzero(under_mask.to_numpy())

        # The audit warning's counts are LOCAL to this handler invocation
        # (this frame). On the chunked route each chunk is a separate invocation,
        # so the counts are chunk-local and the per-(code,column) warning
        # dedup in _chunked.py collapses them -- the concatenated audit log
        # then under-reports generalized rows. The MASKED OUTPUT is unaffected
        # and correct (every tail cell is generalized); only this evidence
        # sidecar is chunk-boundary-dependent. The detail holds counts only: a
        # per-row map is not a scalar and carries row positions. Tracked as a known limitation
        # shared with any warning-emitting chunk-safe strategy; see the roadmap
        # item CHUNKED-AUDIT-ROW-INDICES (CLI repository, docs/roadmap/corrective/engine-native.md).
        warning = top_code_warning(column, len(over_positions), len(under_positions))
        warnings: list[QualityWarning] = [] if warning is None else [warning]

        return df, warnings

    def _classify_object_column(
        self,
        col: pd.Series,
        column: str,
        cap: int | float,
        floor: int | float | None,
        under_label: str | None,
        ctx: StrategyContext,
    ) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
        """Classify an object-dtype column by EXACT per-cell parse (D1 = A').

        Returns ``(over_mask, under_mask, in_range_mask, in_range_str)`` aligned to
        ``col.index``. Each non-null cell is parsed without float64 coercion:
        a non-numeric cell (including a non-scalar/array-like cell) is a per-row
        ``format_error`` (kept original, like the numeric path), and an in-range
        integral value renders from its exact Python int (identical on every
        route, no ".0", no large-int collapse). A coercible-but-FRACTIONAL cell
        fails closed with ``top_code_non_integral_object_column`` before that
        value is ever rendered in-range: routing it through float64 is the only
        way top_code could misread a sub-ULP tail value as in-range, so we refuse
        it rather than take that path. On the full-frame route the raise precedes
        any df mutation (whole column refused); on the chunked route it is
        per-chunk (an earlier all-integral chunk may already be written before a
        later chunk's fractional cell fails the job) -- the fractional value still
        never renders in-range on any chunk, so this is fail-closed with a partial
        output file, not a leak. A genuine decimal column belongs in a float dtype
        (handled inherently) or should be pre-rounded.
        """
        do_under = floor is not None and under_label is not None
        # An exact Decimal: comparing one with a float can be trapped by the caller's context.
        top = Decimal.from_float(cap) if isinstance(cap, float) else cap
        low = Decimal.from_float(floor) if isinstance(floor, float) else floor
        n = len(col)
        over = np.zeros(n, dtype=bool)
        under = np.zeros(n, dtype=bool)
        in_range = np.zeros(n, dtype=bool)
        render: list[str | None] = [None] * n
        values = col.to_numpy()
        for pos in range(n):
            value = values[pos]
            # A non-scalar cell (list/ndarray) would make `pd.isna` raise the
            # ambiguous-truth-value ValueError; treat it as a format error (the
            # same contract as any other non-numeric cell) rather than crash
            # uncoded. `is_scalar` is True for None/NaN/int/str/
            # Decimal, so the null and parse paths below are unaffected.
            if not pd.api.types.is_scalar(value):
                ctx.row_errors.append(
                    RowError(
                        column=column,
                        row_index=pos,
                        trigger="format_error",
                        reason="value is not numeric under top_code",
                    )
                )
                continue
            if pd.isna(value):
                continue  # null passthrough, never a leak
            parsed = _parse_exact(value)
            exact = parsed[1]
            is_over = parsed[0] == "int" and exact > top
            is_under = parsed[0] == "int" and do_under and low is not None and exact < low
            # Digits are written out only for a value that stays.
            text = _whole_text(exact) if parsed[0] == "int" and not (is_over or is_under) else ""
            if parsed[0] == "bad" or text is None:
                ctx.row_errors.append(
                    RowError(
                        column=column,
                        row_index=pos,
                        trigger="format_error",
                        reason="value is not numeric under top_code",
                    )
                )
                continue
            if parsed[0] == "frac":
                raise StrategyError(
                    code=reasons.runtime.TOP_CODE_NON_INTEGRAL_OBJECT_COLUMN,
                    strategy="top_code",
                    message=(
                        f"column {name_repr(column)} is an object/string column holding a "
                        "non-integer numeric value (a decimal). top_code will not "
                        "coerce such a column through float64 -- a tail value one "
                        "ULP above the cap would collapse into range and escape "
                        "generalization. Store the column as a numeric dtype, or "
                        "pre-round its values, before top_code."
                    ),
                )
            over[pos], under[pos] = is_over, is_under
            if not (is_over or is_under):
                in_range[pos] = True
                render[pos] = text
        index = col.index
        return (
            pd.Series(over, index=index),
            pd.Series(under, index=index),
            pd.Series(in_range, index=index),
            pd.Series(render, index=index, dtype=object),
        )

    def preflight(self, plan: ColumnSeed, ctx: StrategyContext) -> None:
        """Fail closed: top_code is never valid under a `when` gate.

        `run_with_when_gate` calls this optional hook UNCONDITIONALLY and
        ONLY when `plan.when is not None`, before its zero-match short-circuit.
        Its mere invocation therefore means "top_code was combined with `when`".

        The compile check (`plan/_checks_top_code.py`) rejects that shape too, but
        a `Plan` that bypasses compile -- built directly, or deserialized from
        YAML (`plan/_serialize.py` preserves `when`) -- reaches the handler with a
        live `when`. There, conditional top-coding is unsound: a zero-match gate
        skips `run()` so a malformed bound is never validated (unmasked
        passthrough), and a matching gate makes the handler emit an aggregate
        string label that the gate's `df.loc[mask, column] = ...` writeback cannot
        put back into the column's lossless integer dtype (`ValueError: invalid
        literal for int()`). This preflight makes both fail closed with a coded
        error on every route, independent of the compile check.
        top-coding generalizes the whole column; a partial one is not supported.
        """
        raise StrategyError(
            code=reasons.runtime.TOP_CODE_WITH_WHEN_UNSUPPORTED,
            strategy="top_code",
            message=(
                "a top_code column combines `when` with top_code. Conditional "
                "top-coding is not supported: a zero-match gate skips bound "
                "validation (unmasked passthrough) and the aggregate label cannot "
                "be written back into the column's integer dtype. top-coding "
                "generalizes the whole column; remove `when` from this column."
            ),
        )

    @staticmethod
    def _resolve_top_bound(cfg: dict[str, Any]) -> tuple[int | float, str] | None:
        """Resolve (cap, over_label), or None when unresolvable.

        `preset` takes precedence over manual `cap`/`over_label` (same
        precedence rule as bucketize's `preset` vs `width`).
        """
        preset = cfg.get("preset")
        if preset is not None:
            # `preset` must be a hashable str before the `in`/`.get` lookup: a
            # list/dict preset would raise `TypeError: unhashable type`.
            if not isinstance(preset, str):
                return None
            resolved = _PRESETS.get(preset)
            if resolved is None:
                return None
            return resolved["cap"], resolved["over_label"]
        cap = cfg.get("cap")
        # Rejects bool/non-numeric, NaN/inf, and |cap| >= 2**53 (past which the
        # tail comparison cannot be exact on a null-widened column -- a silent
        # leak). All three are unresolvable bounds; the compile check mirrors it.
        if not _is_usable_bound(cap):
            return None
        over_label = cfg.get("over_label")
        # A label with no UTF-8 form (a lone surrogate) cannot become an Arrow string.
        if not is_utf8_text(over_label) or not over_label:
            return None
        return cap, over_label

    @staticmethod
    def _resolve_bottom_bound(cfg: dict[str, Any]) -> tuple[int | float | None, str | None]:
        """Resolve (floor, under_label). (None, None) ONLY when `floor` is
        absent (no bottom tail -- a legitimate, common shape).

        When `floor` IS present the operator intends bottom-coding, so a
        malformed floor or a missing/invalid `under_label` FAILS CLOSED here
        (raises), rather than silently degrading to "no floor". Silent degrade
        was a leak: the compile check (`_checks_top_code.py`)
        rejects those shapes, but a `Plan` that bypasses it -- e.g. one
        deserialized from YAML straight into execution -- would otherwise drop
        the bottom tail and let a value that should be `under_label` pass through.

        Absence is keyed on `"floor" not in cfg`, NOT on `floor is None`: an
        explicit `floor: None` is a PRESENT-but-malformed bound (operator typo /
        templating miss), so it fails closed via `_is_usable_bound(None)` rather
        than being read as "no bottom tail" and silently disabling bottom-coding
        (`.get` can't tell absent from explicit-None).
        """
        if "floor" not in cfg:
            return None, None
        floor = cfg.get("floor")
        if not _is_usable_bound(floor):
            raise StrategyError(
                code=reasons.runtime.TOP_CODE_BOUNDS_UNRESOLVABLE,
                strategy="top_code",
                message=(
                    "top_code floor is not a usable bound (must be a finite number "
                    "with magnitude below 2**53). Refusing to run rather than "
                    "silently disable bottom-coding."
                ),
            )
        under_label = cfg.get("under_label")
        if not is_utf8_text(under_label) or not under_label:
            raise StrategyError(
                code=reasons.runtime.TOP_CODE_BOUNDS_UNRESOLVABLE,
                strategy="top_code",
                message=(
                    "top_code sets a floor but no non-empty under_label that encodes as "
                    "UTF-8. Refusing to run rather than silently drop the bottom tail."
                ),
            )
        return floor, under_label
