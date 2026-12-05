"""Class-A admission for the windowed `generate_rows` primitive (GEN-API Slice 0).

A windowed read computes row `i` directly from `(column seed, i)`, which is only sound for
columns whose value at row `i` has no prefix state. That is Class A: statistical
(numeric / categorical / datetime / freetext), sequence, per-row built-in Faker, and
windowed_date over a Class A anchor. A Faker column the full run pools is Class A below the
pool threshold (the window draws the whole small column once) and Class B from it up, where the
column is too large to draw whole. Everything else is Class B (large pooled Faker, the ordinary
`categorical` pool, null injection, reference, derived, grouped) and is not served here.

The classifier is fail-closed and runs BEFORE any value is drawn. Two outcomes besides Class A:

- Refused (`GenerationAdmissionError`, coded): the column cannot be generated safely at all,
  or would crash or blow memory mid-window (`formula`, an overflowing numeric span, an
  unrepresentable year, an oversized cell, the degenerate stats `sample_column` raises on).
- Class B (`WindowAdmission.klass == "B"`): well-formed, just not seekable.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import pairwise
from typing import TYPE_CHECKING, Any, NoReturn

import pandas as pd

from decoy_engine import reasons as reason_codes
from decoy_engine.config import generate_columns_of
from decoy_engine.contracts.distribution_snapshot import (
    MAX_SAMPLED_YEAR,
    WINDOW_YEARS_RULE,
    names_year_beyond,
)
from decoy_engine.errors import DecoyError
from decoy_engine.generation import stream as gen_stream
from decoy_engine.internal.faker_locale import requested_locale

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from faker import Faker

    from decoy_engine.generation.statistical import StatisticalSpec

# Longest single cell, in characters, a windowed read will materialize. An operator lowers or
# raises it per call; the default is large enough for real freetext yet far below a memory risk.
DEFAULT_MAX_CELL_CHARS = 65_536

CODE_UNBOUNDED = reason_codes.plan.GENERATION_UNBOUNDED_COLUMN
CODE_DEGENERATE = reason_codes.plan.STATISTICAL_STATS_DEGENERATE
CODE_NOT_REPRODUCIBLE = reason_codes.runtime.GENERATION_NOT_REPRODUCIBLE
CODE_CONDITION_UNAVAILABLE = reason_codes.plan.STATISTICAL_CONDITION_COLUMN_UNAVAILABLE
CODE_FLAG_TOKEN = reason_codes.plan.STATISTICAL_FLAG_TOKEN_INVALID
CODE_NOT_CLASS_A = reason_codes.plan.GENERATION_NOT_CLASS_A
CODE_TABLE_UNKNOWN = reason_codes.runtime.GENERATION_TABLE_UNKNOWN
CODE_WINDOW_INVALID = reason_codes.runtime.GENERATION_WINDOW_INVALID
CODE_TIMEOUT = reason_codes.runtime.GENERATION_WINDOW_TIMEOUT

# Highest addressable row position; the default window end when a caller names none.
_MAX_POSITION = 2**63


class GenerationWindowError(DecoyError):
    """Base for the coded errors the windowed primitive raises."""

    def __init__(self, *, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"[{code}] {message}")


class GenerationAdmissionError(GenerationWindowError):
    """A column was refused (or a Class B table was asked for). Names the column and property."""

    def __init__(
        self, *, code: str, message: str, table: str, column: str | None, prop: str | None
    ) -> None:
        self.table = table
        self.column = column
        self.prop = prop
        where = f"{table}.{column}" if column else table
        super().__init__(code=code, message=f"{where}: {message}")


class GenerationWindowTimeoutError(GenerationWindowError):
    """The per-request wall-clock deadline passed before the window finished."""


@dataclass(frozen=True)
class WindowAdmission:
    """Verdict for one table. `klass == "A"` is servable; "B" lists why not."""

    table: str
    klass: str
    class_b_reasons: tuple[tuple[str, str], ...] = ()

    @property
    def is_class_a(self) -> bool:
        return self.klass == "A"


def _refuse(table: str, col: dict[str, Any], code: str, prop: str, message: str) -> NoReturn:
    raise GenerationAdmissionError(
        code=code, message=message, table=table, column=str(col.get("name")), prop=prop
    )


def _floats(raw: Any) -> list[float]:
    return [float(x) for x in raw or []]


def _check_histogram(
    table: str,
    col: dict[str, Any],
    edges_key: str,
    stats: Mapping[str, Any],
    *,
    strictly_ordered: bool,
) -> list[float]:
    """The degenerate-stats and bounded-span checks shared by numeric and freetext. Returns edges."""
    edges = _floats(stats.get(edges_key))  # `_refuse_degenerate` already proved them numeric
    if not all(math.isfinite(e) for e in edges):
        _refuse(table, col, CODE_UNBOUNDED, edges_key, "edges are not all finite")
    if strictly_ordered and any(b <= a for a, b in pairwise(edges)):
        _refuse(table, col, CODE_UNBOUNDED, edges_key, "edges are not strictly increasing")
    # lo + u * (hi - lo): an adjacent span that overflows to inf poisons the draw.
    if any(not math.isfinite(b - a) for a, b in pairwise(edges)):
        _refuse(table, col, CODE_UNBOUNDED, edges_key, "an adjacent edge span overflows")
    return edges


def _check_datetime(table: str, col: dict[str, Any], spec: StatisticalSpec) -> None:
    from decoy_engine.generation.statistical._datetime_bounds import (
        bound_problem,
        has_closed_bucket,
        parse_bound,
    )
    from decoy_engine.generation.statistical._degenerate import has_only_sentinels

    buckets = spec.datetime_buckets
    # `_refuse_degenerate` passed, so a missing decode means the stats name a year outside the range.
    # A windowed column keeps the narrower rule it always had: a live bin in 9999 is refused here
    # although plan compile and `sample_column` now hold it.
    if buckets is None or names_year_beyond(buckets, MAX_SAMPLED_YEAR):
        _refuse(
            table,
            col,
            CODE_UNBOUNDED,
            "year_bins",
            WINDOW_YEARS_RULE,
        )
    if spec.stats.get("past_sampled_years") is True:
        _refuse(table, col, CODE_UNBOUNDED, "year_bins", WINDOW_YEARS_RULE)
    weights = [float(b.count) for b in buckets]
    if has_only_sentinels(spec):
        return  # no ordinary rows: the declared days need no range, bins or bounds
    parsed_bounds: dict[str, datetime] = {}
    for bound in ("min", "max"):
        problem = bound_problem(spec.stats, bound)
        if problem is not None:
            _refuse(table, col, CODE_UNBOUNDED, bound, problem.text(bound))
        parsed_bounds[bound] = parse_bound(spec.stats, bound)
    # A folded range has no per-year weights to check its edge against, so a bound may not fall
    # inside the outer range (the draw would pile up at the clamp). A bound outside it, as a
    # flagged column's year-around bound is, never moves a draw.
    live = [b for b, w in zip(buckets, weights, strict=True) if w > 0]
    first, last = live[0], live[-1]
    if first.start_year != first.end_year and parsed_bounds["min"] > datetime(
        first.start_year, 1, 1
    ):
        _refuse(table, col, CODE_DEGENERATE, "min", "datetime min is inside its range")
    last_instant = datetime(last.end_year, 12, 31, 23, 59, 59, 999999)
    if last.start_year != last.end_year and parsed_bounds["max"] < last_instant:
        _refuse(table, col, CODE_DEGENERATE, "max", "datetime max is inside its range")
    declared_days = frozenset(e.day for e in spec.sentinels or ())
    if has_closed_bucket(buckets, parsed_bounds["min"], parsed_bounds["max"], declared_days):
        _refuse(
            table,
            col,
            CODE_UNBOUNDED,
            "preserve_values",
            "a weighted year range has no drawable instant",
        )


def _check_categorical(
    table: str, col: dict[str, Any], spec: StatisticalSpec, max_cell_chars: int
) -> None:
    from decoy_engine.generation.statistical._sample import (
        _categorical_tables,
        _conditional_tables,
    )

    values, _ = _categorical_tables(spec)  # proved by `_refuse_degenerate`
    # BR-2: a category token is materialized per cell before any byte meter sees it.
    tokens = [str(v) for v in values]
    conditional = _conditional_tables(spec) if spec.condition_on else {}
    for kids, _ in conditional.values():
        tokens.extend(kids)
    if any(len(t) > max_cell_chars for t in tokens):
        _refuse(
            table,
            col,
            CODE_UNBOUNDED,
            "top_values",
            f"a category token is longer than max_cell_chars={max_cell_chars}",
        )


def _refuse_degenerate(table: str, col: dict[str, Any], spec: StatisticalSpec) -> None:
    """Refuse a snapshot the shared degenerate rule rejects, with that rule's property name."""
    from decoy_engine.generation.statistical import StatisticalSpecError, degenerate_finding

    try:
        finding = degenerate_finding(spec)
    except StatisticalSpecError as exc:  # a non-canonical flag token, not a degenerate snapshot
        _refuse(table, col, CODE_FLAG_TOKEN, "top_values", exc.message)
    if finding is not None:
        _refuse(table, col, CODE_DEGENERATE, finding[0], finding[1])


def _check_statistical(
    table: str, col: dict[str, Any], spec: StatisticalSpec, max_cell_chars: int
) -> None:
    _refuse_degenerate(table, col, spec)
    if spec.kind == "numeric":
        edges = _check_histogram(table, col, "bin_edges", spec.stats, strictly_ordered=True)
        from decoy_engine.generation.statistical._sample import _is_integer_dtype

        # Integer outputs are clamped to [edges[0], edges[-1]] then materialized as Arrow int64;
        # edges beyond int64 (e.g. a uint64 histogram near 1e19) overflow pa.table AFTER the draw.
        if _is_integer_dtype(spec.dtype) and not (edges[0] >= -(2**63) and edges[-1] < 2**63):
            _refuse(
                table,
                col,
                CODE_UNBOUNDED,
                "bin_edges",
                f"integer numeric edges [{edges[0]}, {edges[-1]}] exceed the int64 range",
            )
    elif spec.kind == "freetext":
        edges = _check_histogram(table, col, "length_bin_edges", spec.stats, strictly_ordered=False)
        if int(edges[-1]) > max_cell_chars:
            _refuse(
                table,
                col,
                CODE_UNBOUNDED,
                "length_bin_edges",
                f"longest length {int(edges[-1])} exceeds max_cell_chars={max_cell_chars}",
            )
    elif spec.kind == "datetime":
        _check_datetime(table, col, spec)
    elif spec.kind == "categorical":
        _check_categorical(table, col, spec, max_cell_chars)
    elif spec.kind == "empty":  # all-null source: every cell is None, nothing unbounded
        return
    else:
        _refuse(
            table, col, CODE_UNBOUNDED, "kind", f"statistical kind {spec.kind!r} has no sampler"
        )


def _check_sequence(table: str, col: dict[str, Any], max_cell_chars: int, window_end: int) -> None:
    """Cell width at the highest index the window reaches, so a huge offset cannot slip past."""
    from decoy_engine.generation._bounds import sequence_payload_bound

    width = sequence_payload_bound(col, window_end)
    if width > max_cell_chars:
        _refuse(
            table,
            col,
            CODE_UNBOUNDED,
            "pad_length",
            f"cell width {width} at row {window_end} exceeds max_cell_chars={max_cell_chars}",
        )


def _check_faker(
    table: str,
    col: dict[str, Any],
    max_cell_chars: int,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
) -> None:
    from decoy_engine.generation._bounds import faker_payload_bound

    bound = faker_payload_bound(col, provider_snapshot)
    if bound is None or bound > max_cell_chars:
        _refuse(
            table,
            col,
            CODE_UNBOUNDED,
            "faker_type",
            "no defensible value-width bound within max_cell_chars",
        )


def _windowed_anchor_ok(
    table: str,
    col: dict[str, Any],
    anchor: dict[str, Any],
    specs: Mapping[tuple[str, str], StatisticalSpec],
) -> bool:
    """True when the anchor is a statically range-safe date source.

    An invalid anchor raises mid-window (`WindowedDateError`), so only anchors whose whole output
    range provably lies inside the supported window (shifted by the largest offset) are admitted.
    """
    from decoy_engine.transforms.windowed_date import SUPPORTED_MAX, SUPPORTED_MIN

    if anchor.get("type") == "faker":
        return anchor.get("faker_type") == "date_of_birth"
    spec = specs.get((table, str(anchor.get("name"))))
    if anchor.get("type") != "statistical" or spec is None or spec.kind != "datetime":
        return False
    lo_pad = timedelta(days=max(0, -int(col.get("min_days", 0))))
    hi_pad = timedelta(days=max(0, int(col.get("max_days", 0))))
    # The anchor's ordinary range excludes its declared sentinels. A live one the derived column
    # does not declare is shifted like any date, so its shifted day must stay inside the supported
    # dates; a declared one is kept as written, and a zero-count one is never drawn.
    declared = set(col.get("preserve_values") or ())
    uncovered = any(
        entry.count > 0
        and entry.day.isoformat() not in declared
        and not (
            SUPPORTED_MIN + lo_pad <= pd.Timestamp(entry.day)
            and pd.Timestamp(entry.day) <= SUPPORTED_MAX - hi_pad
        )
        for entry in spec.sentinels or ()
    )
    out_of_range = False
    if spec.stats.get("min") is not None:
        lo = pd.Timestamp(str(spec.stats["min"]))
        hi = pd.Timestamp(str(spec.stats["max"]))
        out_of_range = not (SUPPORTED_MIN + lo_pad <= lo and hi <= SUPPORTED_MAX - hi_pad)
    if uncovered or out_of_range:
        _refuse(
            table,
            col,
            CODE_UNBOUNDED,
            "anchor",
            "windowed_date anchor range plus offset leaves the supported date range",
        )
    return True


def classify_window_table(
    config: dict[str, Any],
    table: str,
    *,
    statistical_specs: Mapping[tuple[str, str], StatisticalSpec],
    max_cell_chars: int = DEFAULT_MAX_CELL_CHARS,
    window_end: int = _MAX_POSITION,
    instance_default_locale: str | None = None,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None = None,
) -> WindowAdmission:
    """Classify one generate table for a windowed read. Raises on any refusal, else A or B."""
    from decoy_engine.generation._faker_pool import (
        DEFAULT_FAKER_TYPE,
        N_THRESHOLD,
        pool_eligible,
        pool_opted_out,
    )
    from decoy_engine.generation._reproducibility import reproducibility_exclusions
    from decoy_engine.generation.pool import key_column_set
    from decoy_engine.plan.checks import check_faker_default_locale

    spec_table = next(
        (
            t
            for t in config.get("tables") or []
            if t.get("name") == table and generate_columns_of(t)
        ),
        None,
    )
    if spec_table is None:
        raise GenerationWindowError(
            code=CODE_TABLE_UNKNOWN, message=f"{table!r} is not a generate table of this plan"
        )
    check_faker_default_locale(
        config, instance_default_locale, provider_snapshot=provider_snapshot, table=table
    )
    cols: list[dict[str, Any]] = spec_table["generate_columns"]
    key_columns = key_column_set(config.get("tables") or []).opt_out
    rows = int(spec_table.get("row_count") or 0)
    exclusions = reproducibility_exclusions(config, provider_snapshot=provider_snapshot)
    names = [c["name"] for c in cols]
    if len(set(names)) != len(names):
        raise GenerationAdmissionError(
            code=CODE_UNBOUNDED,
            message="duplicate column names",
            table=table,
            column=None,
            prop="name",
        )
    # Refusals are checked on every column before any Class B verdict, so a table that is both
    # refusable and Class B reports the refusal.
    for col in cols:
        if col.get("type") == "formula":
            _refuse(table, col, CODE_UNBOUNDED, "type", "formula columns cannot be bounded")
        reason = exclusions.get((table, col["name"]))
        if reason is not None:
            _refuse(table, col, CODE_NOT_REPRODUCIBLE, "determinism", reason)
        kind = col.get("type")
        if kind == "statistical":
            spec = statistical_specs.get((table, col["name"]))
            if spec is None:
                _refuse(table, col, "statistical_spec_not_pinned", "snapshot", "no pinned spec")
            else:
                _check_statistical(table, col, spec, max_cell_chars)
        elif kind == "faker":
            locale = requested_locale(col.get("locale"), instance_default_locale)
            opted_out = pool_opted_out(col, table=table, key_columns=key_columns)
            pooled = pool_eligible(
                col.get("faker_type", DEFAULT_FAKER_TYPE), locale, rows, opted_out=opted_out
            )
            # A pooled column at the threshold or above is Class B and never drawn here, so only
            # a column that will be drawn (per row, or whole under the threshold) is bounded.
            if not (pooled and rows >= N_THRESHOLD):
                _check_faker(table, col, max_cell_chars, provider_snapshot)
        elif kind == "sequence":
            _check_sequence(table, col, max_cell_chars, window_end)

    pair_members = frozenset(
        member for pair in spec_table.get("unique_together") or [] for member in pair
    )
    verdicts: dict[str, str | None] = {}  # column -> Class B reason, None for Class A
    for idx, col in enumerate(cols):
        verdicts[col["name"]] = _class_b_reason(
            table,
            col,
            cols[:idx],
            verdicts,
            statistical_specs,
            rows,
            instance_default_locale,
            pool_eligible,
            pair_members,
            key_columns,
        )
    reasons = tuple((n, r) for n, r in verdicts.items() if r is not None)
    return WindowAdmission(table, "B" if reasons else "A", reasons)


def _class_b_reason(
    table: str,
    col: dict[str, Any],
    earlier: list[dict[str, Any]],
    verdicts: Mapping[str, str | None],
    specs: Mapping[tuple[str, str], StatisticalSpec],
    rows: int,
    instance_default_locale: str | None,
    pool_eligible: Callable[..., bool],
    pair_members: frozenset[str] = frozenset(),
    key_columns: frozenset[tuple[str, str]] = frozenset(),
) -> str | None:
    from decoy_engine.generation._faker_pool import (
        DEFAULT_FAKER_TYPE,
        N_THRESHOLD,
        pool_opted_out,
    )

    kind = col.get("type")
    # Unique draws read the whole column's history, so they cannot be seeked to a window. Checked
    # before `null_injection` so the reason names the real cause. A sequence stays Class A.
    if col.get("unique") is True and kind != "sequence":
        return "unique"
    if col["name"] in pair_members:
        return "unique_pair"
    if float(col.get("null_probability") or 0.0) > 0:
        return "null_injection"
    if kind == "sequence":
        return None
    if kind == "faker":
        locale = requested_locale(col.get("locale"), instance_default_locale)
        opted_out = pool_opted_out(col, table=table, key_columns=key_columns)
        if rows >= N_THRESHOLD and pool_eligible(
            col.get("faker_type", DEFAULT_FAKER_TYPE), locale, rows, opted_out=opted_out
        ):
            return "pooled_faker"
        return None
    if kind == "statistical":
        spec = specs[(table, col["name"])]
        if spec.condition_on is None:
            return None
        if spec.condition_on not in {c["name"] for c in earlier}:
            _refuse(
                table,
                col,
                CODE_CONDITION_UNAVAILABLE,
                "condition_on",
                f"{spec.condition_on!r} is not declared before this column",
            )
        return "condition_parent_class_b" if verdicts.get(spec.condition_on) else None
    if kind == "windowed_date":
        anchor_name = gen_stream.sibling_input(col)
        anchor = next((c for c in earlier if c["name"] == anchor_name), None)
        if anchor is None:
            return "windowed_date_anchor_not_earlier"
        if verdicts.get(anchor["name"]):
            return "windowed_date_anchor_class_b"
        return (
            None if _windowed_anchor_ok(table, col, anchor, specs) else "windowed_date_anchor_type"
        )
    return f"family_class_b:{kind}"


__all__ = [
    "DEFAULT_MAX_CELL_CHARS",
    "GenerationAdmissionError",
    "GenerationWindowError",
    "GenerationWindowTimeoutError",
    "WindowAdmission",
    "classify_window_table",
]
