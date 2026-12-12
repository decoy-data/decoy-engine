"""MG-3 / M3 (2026-05-31): pre-strategy `when:` predicate gate.

Two thin wrappers that evaluate `ColumnSeed.when` against the
column's frame and dispatch the underlying strategy ONLY to the rows
where the predicate is True. Rows where the predicate is False
passthrough untouched.

`run_with_when_gate` is used by the pandas execution adapter.

Security posture (reuses the Dennis C1 patch on `_transforms.py`):
the eval call pins `engine="numexpr"` AND clamps both `local_dict`
and `global_dict` to empty. That blocks `@var`-style scope walks
that would otherwise reach module-top imports (e.g.
`@pd.compat.os.system(...)`). The numexpr backend never falls back
to Python eval, so an undefined name raises
`UndefinedVariableError` instead of executing.

Composition note: `when:` runs BEFORE the strategy. If the underlying
strategy is itself wrapping behavior (e.g. `nested` in MG-3 / M2),
`when:` filters the rows FIRST and then `nested` walks the surviving
rows' JSON. The order is locked in the runner gate (here) and the
combined cell in `tests/integration/test_when_plus_nested.py` pins
that contract.
"""

from __future__ import annotations

import logging
import math
import operator
import warnings
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.errors import ValidationError
from decoy_engine.execution._errors import StrategyError
from decoy_engine.execution._exact_int_sources import (
    gated_context,
    release_written_output,
    selected_positions,
)
from decoy_engine.execution._gated_string_guard import (
    reject_gated_string_on_numeric,
    require_same_rows,
    widen_numeric_target_for_strings,
)
from decoy_engine.execution._row_errors import RowError
from decoy_engine.execution.work_order.commits import stitch_rows
from decoy_engine.execution.work_order.rows import snapshot_rows
from decoy_engine.expressions._when_parser import (
    Compare,
    InList,
    Not,
    Scalar,
    WhenExpr,
    WhenRead,
    alias_reads,
    parse_when,
    parse_when_cached,
    render_leaf,
    render_when,
    when_column_refs,
    when_literals_by_ref,
    when_refusal_codes,
)
from decoy_engine.internal.cell_identity import CellNotComparableError, identity_facts
from decoy_engine.internal.cell_text import UnreadableCellError

_log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from decoy_engine.execution._adapter import (
        StrategyContext,
        StrategyHandler,
    )
    from decoy_engine.execution.work_order.commits import Selection
    from decoy_engine.generation.pool._events import QualityWarning
    from decoy_engine.plan._types import ColumnSeed


def _book_own_rows(ctx: StrategyContext, column: str, compared: int, identical: int) -> None:
    """Add own-row counts to the context; a hand-built test double without the hook books none."""
    book = getattr(ctx, "record_own_row", None)
    if book is not None:
        book(column, compared, identical)


def _faker_source_cells(df: pd.DataFrame, column: str, ctx: StrategyContext) -> Any:
    """The column's source cells before a faker run: exact Arrow integers when the frame widened
    them, else a copy of the frame column. None when the column is not in the frame."""
    if column not in df.columns:
        return None
    exact = getattr(ctx, "exact_int_sources", {}).get((getattr(ctx, "current_table", ""), column))
    if exact is not None and len(exact) == len(df):
        return exact
    return df[column].copy()


def _record_faker_own_rows(
    ctx: StrategyContext,
    column: str,
    before: Any,
    after: pd.DataFrame,
    positions: np.ndarray[Any, Any] | None,
) -> None:
    """Book the faker rows whose masked cell equals their own source cell (counts only).

    Runs on the rows the strategy ran on (the `when:` selection), before any declared-cast
    rendering. A cell the identity rule cannot read books nothing, so the scan reports the column
    as not checked instead of passing it.
    """
    if before is None or column not in after.columns:
        return
    if positions is None:
        src, out = before, after[column]
    else:
        take = pa.array(positions) if isinstance(before, pa.ChunkedArray) else positions
        src = before.take(take) if isinstance(before, pa.ChunkedArray) else before.iloc[take]
        out = after[column].iloc[positions]
    try:
        facts = identity_facts(src, out)
    except (CellNotComparableError, UnreadableCellError, ValueError, pa.ArrowException):
        return
    _book_own_rows(ctx, column, facts.comparable, facts.identical)


def _remap_gated_row_errors(
    ctx: StrategyContext,
    err_start: int,
    full_positions: Sequence[int],
) -> None:
    """Rewrite subset-relative RowError indices to full-table positions.

    BLOCKER B1 (dennis review 2026-07-04): the `when:` gate hands the
    handler a SUBSET frame (`df.iloc[positions]` / `frame.filter(mask)`), so the
    handler records ``RowError.row_index`` positional in that subset. The
    pipeline + quarantine machinery (`_pipeline.py` D8, `quarantine.py` D9)
    consume ``row_index`` as a FULL-TABLE position. Left unremapped, a gated
    format/mask error quarantines/deletes the WRONG row and ships the raw
    source value of the real bad row -- exactly the silent leak this sprint
    exists to kill.

    Only the errors appended during THIS handler call (indices
    ``err_start..``) are remapped; ``RowError`` is frozen, so each entry is
    replaced in place with a copy carrying the full-table index. Preserving
    the sink's identity is required (the adapter drains it by reference,
    trap T6). ``full_positions[k]`` is the full-table row position of the
    k-th gated (mask-True) row, in mask order.
    """
    for j in range(err_start, len(ctx.row_errors)):
        e = ctx.row_errors[j]
        ctx.row_errors[j] = RowError(
            column=e.column,
            row_index=int(full_positions[e.row_index]),
            trigger=e.trigger,
            reason=e.reason,
        )


def _require_closed_grammar(expression: object, strategy: str, column: str | None) -> None:
    """Backstop for callers that reach the evaluator without a compiled Plan.

    `parse_when` is the one definition of an acceptable predicate. Compile and plan-level
    validation reject first; this catches a hand-built `ColumnSeed` or a direct helper call.
    """
    try:
        if isinstance(expression, str):
            parse_when_cached(expression)
        else:
            parse_when(expression)  # type: ignore[arg-type]
        return
    except ValidationError as exc:
        refusal = exc
    # Raised outside the handler so `__context__` stays empty.
    raise _closed_grammar_error(refusal, strategy, column)


def _closed_grammar_error(
    refusal: ValidationError, strategy: str, column: str | None
) -> StrategyError:
    """The runtime error for a parser refusal; the code is the refusal's row in `WHEN_REFUSALS`."""
    codes = when_refusal_codes(refusal)
    if codes.masked:
        return StrategyError(
            code=codes.runtime,
            strategy=strategy,
            message=f"when expression on column {column!r} reads a `masked.` value; V1 reads originals",
        )
    return StrategyError(
        code=codes.runtime,
        strategy=strategy,
        message=f"when expression on column {column!r} is outside the closed grammar",
    )


# The integers a float64 holds exactly. A value or integer literal outside it is compared as a
# Python int, so no route rounds it.
_EXACT_FLOAT_INT = 2**53


def _exact_column(col: pd.Series, literals: Sequence[Scalar]) -> pd.Series:
    """One referenced column as the evaluator reads it.

    An integer column (a NumPy integer or a pandas nullable `Int`/`UInt`) is compared as Python
    integers when a value or an integer literal could not be handled exactly as float64; a blank is `NaN`, never `pd.NA`. Otherwise a nullable integer column becomes
    float64 with `NaN`, which is exact in range. Every other column is returned as is.
    """
    if not pd.api.types.is_integer_dtype(col.dtype):
        return col
    wide = any(
        isinstance(x, int) and abs(x) > _EXACT_FLOAT_INT
        for x in literals
        if not isinstance(x, bool)
    )
    if not wide and len(col):
        low, high = col.min(), col.max()  # blanks are skipped; all blank gives `pd.NA`
        # Python ints: NumPy would compare a uint64 with a negative bound through float64.
        wide = low is not pd.NA and (int(low) < -_EXACT_FLOAT_INT or int(high) > _EXACT_FLOAT_INT)
    if wide:
        values = col.to_numpy(dtype=object, na_value=np.nan)
        return pd.Series(values, index=col.index, name=col.name, dtype=object)
    if isinstance(col.dtype, np.dtype):
        return col
    return pd.Series(col.to_numpy(dtype=np.float64, na_value=np.nan), index=col.index)


def when_eval_frame(
    frame: pd.DataFrame, refs: Sequence[str], literals: Mapping[str, Sequence[Scalar]]
) -> pd.DataFrame:
    """The frame a predicate is evaluated on, built after ingestion on every route.

    One rule for every ingestion dtype: a blank is `NaN` (so `!=`, `not in` and a `not` around a
    comparison select it, and nothing else does), and integers compare exactly. Only the columns
    the predicate reads are copied.
    """
    data: dict[str, pd.Series] = {}
    for name in refs:
        if name not in frame.columns:
            continue
        col = frame[name]
        if not isinstance(col, pd.Series):
            # Duplicate column labels give a DataFrame. The whole frame goes back unchanged, so
            # pandas evaluates (or refuses) it exactly as it did before the exact-integer frame;
            # the config gate already rejects duplicate names, so this is a defensive path.
            return frame
        data[name] = _exact_column(col, literals.get(name, ()))
    return pd.DataFrame(data, index=frame.index)


_FLIP = {"<": ">", ">": "<", "<=": ">=", ">=": "<=", "==": "==", "!=": "!="}
_CMP = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


def _is_number(x: object) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _is_wide(col: pd.Series) -> bool:
    if not len(col):
        return False
    low, high = col.min(), col.max()  # blanks are skipped; all blank gives `pd.NA`
    return low is not pd.NA and (int(low) < -_EXACT_FLOAT_INT or int(high) > _EXACT_FLOAT_INT)


def _normalized_bound(op: str, x: int | float) -> tuple[str, int] | bool:
    """`v <op> x` for an integer `v` as `v <op2> B` on integers, or a constant for a non-blank `v`.

    A float bound is rounded toward the side that keeps the same integers (`v > 18.5` is
    `v >= 19`, `v <= 18.5` is `v <= 18`); a non-integral `==` is never true and `!=` always is. A
    bound beyond what a narrow column can hold decides every row the same way.
    """
    if isinstance(x, float) and not x.is_integer():
        floor = math.floor(x)
        if op == "==":
            return False
        if op == "!=":
            return True
        return (">=", floor + 1) if op in (">", ">=") else ("<=", floor)
    bound = int(x)
    if bound > _EXACT_FLOAT_INT:  # above every narrow value
        return op in ("<", "<=", "!=")
    if bound < -_EXACT_FLOAT_INT:
        return op in (">", ">=", "!=")
    return op, bound


def _numeric_literals_only(node: WhenExpr, ints: set[str]) -> bool:
    """False when an integer column meets a string or bool literal: pandas reads that predicate."""
    if isinstance(node, (Compare, InList)):
        values = node.values if isinstance(node, InList) else (node.value,)
        return node.ref not in ints or all(_is_number(x) for x in values)
    if isinstance(node, Not):
        return _numeric_literals_only(node.operand, ints)
    return all(_numeric_literals_only(o, ints) for o in node.operands)


def _pandas_eval(pdf: pd.DataFrame, expression: str, engine: str) -> Any:
    """The one pandas evaluation: the engine is pinned and both scopes are empty."""
    return pdf.eval(expression, engine=engine, local_dict={}, global_dict={})


def _int_leaf(col: pd.Series, node: Compare | InList, wide_col: bool) -> np.ndarray:
    """One comparison or membership test on an integer column, exact, as a plain bool array.

    A blank is `NaN`-style: only `!=` and `not in` select it. In-range columns are compared as
    integers where they are (nullable arrays through their own mask, no float64 copy); a column
    or an integer literal beyond 2**53 is compared as Python integers.
    """
    values = node.values if isinstance(node, InList) else (node.value,)
    nums = [x for x in values if isinstance(x, (int, float))]
    if isinstance(node, InList):
        op, null_out = ("in", node.negated)
    else:
        op = _FLIP[node.op] if node.literal_first else node.op
        null_out = op == "!="
    wide = wide_col or any(isinstance(x, int) and abs(x) > _EXACT_FLOAT_INT for x in nums)
    if wide:
        obj = pd.Series(col.to_numpy(dtype=object, na_value=np.nan), index=col.index, dtype=object)
        if isinstance(node, InList):
            hit = obj.isin(list(values)).to_numpy(dtype=bool)
            return ~hit if node.negated else hit
        return np.asarray(_CMP[op](obj, node.value), dtype=bool)
    nullable = not isinstance(col.dtype, np.dtype)
    blank = col.isna().to_numpy() if nullable else None
    if isinstance(node, InList):
        wanted = [int(x) for x in nums if float(x).is_integer() and abs(x) <= _EXACT_FLOAT_INT]
        if nullable:
            hit = col.isin(wanted).to_numpy(dtype=bool)
        else:
            hit = np.isin(col.to_numpy(), np.asarray(wanted, dtype=np.int64))
        return ~hit if node.negated else hit
    bound = _normalized_bound(op, nums[0])
    if isinstance(bound, bool):
        out = np.full(len(col), bound, dtype=bool)
        if blank is not None:
            out[blank] = null_out
        return out
    op2, number = bound
    if nullable:
        return np.asarray(_CMP[op2](col, number).to_numpy(dtype=bool, na_value=null_out))
    data = col.to_numpy()
    if data.dtype == np.uint64:
        data = data.astype(np.int64)
    return np.asarray(_CMP[op2](data, number), dtype=bool)


def _exact_int_mask(pdf: pd.DataFrame, ast: WhenExpr, strategy_leaf: Any) -> pd.Series | None:
    """The predicate's mask with every integer-column comparison done exactly, or None.

    None means "use the pandas evaluator on the whole predicate": no integer column is read, a
    column label repeats, or an integer column meets a string or bool literal.
    """
    refs = [r.column for r in when_column_refs(ast)]
    ints = {
        c
        for c in refs
        if c in pdf.columns
        and isinstance(pdf[c], pd.Series)
        and pd.api.types.is_integer_dtype(pdf[c].dtype)
    }
    if not ints or any(c in pdf.columns and not isinstance(pdf[c], pd.Series) for c in refs):
        return None
    if not _numeric_literals_only(ast, ints):
        return None
    wide = {c: _is_wide(pdf[c]) for c in ints}

    def walk(node: WhenExpr) -> pd.Series:
        if isinstance(node, (Compare, InList)):
            if node.ref in ints:
                return pd.Series(_int_leaf(pdf[node.ref], node, wide[node.ref]), index=pdf.index)
            return strategy_leaf(node)
        if isinstance(node, Not):
            return ~walk(node.operand)
        parts = [walk(o) for o in node.operands]
        out = parts[0]
        for nxt in parts[1:]:
            out = (out & nxt) if node.op == "and" else (out | nxt)
        return out

    return walk(ast)


def _aliased_frame(pdf: pd.DataFrame, aliases: Mapping[str, WhenRead]) -> pd.DataFrame:
    """`pdf`'s read columns, relabelled to the positional aliases of `alias_reads`.

    Only the read columns are kept. A label the frame does not hold stays absent, so pandas
    raises its own undefined-name error for it, exactly as it did on the unaliased frame.
    """
    alias_of = {read.column: alias for alias, read in aliases.items()}
    sub = pdf.iloc[:, pdf.columns.isin(list(alias_of))]
    return sub.set_axis([alias_of[c] for c in sub.columns], axis=1)


def _eval_predicate(
    pdf: pd.DataFrame,
    expression: str,
    strategy: str,
    *,
    column: str | None = None,
) -> pd.Series[bool]:
    """Shared numexpr-pinned, scope-clamped predicate eval.

    Returns the boolean mask Series. Raises `StrategyError` with one
    of four typed codes on failure:
      - `when_outside_closed_grammar` if the expression is not in the
        closed `when` grammar (checked before pandas sees it, so the
        scope clamps below are a second line of defense, not the first)
      - `numexpr_required` if numexpr is not installed
      - `when_expression_error` if the expression raises
      - `when_expression_not_boolean` if the result is not a bool
        Series.

    The strategy name is threaded through so the runner can attribute
    the failure when it bubbles up. No message or exception chain carries
    the expression: a predicate can embed literal data values.
    """
    _require_closed_grammar(expression, strategy, column)
    failed = False
    try:
        # Audit L1: surface pandas' silent python-engine fallback on extension dtypes, as
        # execution/_transforms._eval_clamped does.
        with warnings.catch_warnings(record=True) as _caught:
            warnings.simplefilter("always", RuntimeWarning)
            # pandas eval cannot read `source.x` or a quoted name, so it runs on the aliased
            # predicate over a frame built under the aliases (`alias_reads`).
            ast, aliases = alias_reads(parse_when_cached(expression))
            source = _aliased_frame(pdf, aliases)
            # A column that is not an integer is read by the pandas evaluator, one comparison at
            # a time, under the same empty scopes and the same closed grammar.
            mask = _exact_int_mask(
                source,
                ast,
                lambda leaf: _pandas_eval(source, render_leaf(leaf), "numexpr"),
            )
            if mask is None:
                pdf = when_eval_frame(source, list(aliases), when_literals_by_ref(ast))
                # numexpr has no object arithmetic: exact integers use pandas' own Python engine.
                exact = any(
                    pdf[c].dtype == object and pd.api.types.is_integer_dtype(source[c].dtype)
                    for c in pdf.columns
                    if c in source.columns and isinstance(pdf[c], pd.Series)
                )
                mask = _pandas_eval(pdf, render_when(ast), "python" if exact else "numexpr")
        for _w in _caught:
            if issubclass(_w.category, RuntimeWarning):
                _log.warning(
                    # Never the expression: a predicate can embed literal data values.
                    "when predicate on column %r (strategy %s): numexpr fell back to the "
                    "python engine (%s)",
                    column,
                    strategy,
                    _w.message,
                )
    except ImportError as exc:
        raise StrategyError(
            code=reasons.runtime.NUMEXPR_REQUIRED,
            strategy=strategy,
            message=("when: requires numexpr; install with: pip install numexpr"),
        ) from exc
    except Exception as exc:
        # pandas' own errors quote the predicate (a bad datetime literal, an undefined name).
        # Only the class name is kept, at debug level, to tell failures apart; the error itself
        # is raised below, outside the handler, so it carries no cause and no context.
        _log.debug(
            "when predicate on column %r (strategy %s): evaluation failed (%s)",
            column,
            strategy,
            type(exc).__name__,
        )
        failed = True
    if failed:
        raise StrategyError(
            code=reasons.runtime.WHEN_EXPRESSION_ERROR,
            strategy=strategy,
            message=(
                f"when expression on column {column!r} failed to evaluate; "
                "check column names + comparison syntax"
            ),
        )

    # QA-3 F4: accept pandas nullable BooleanDtype too (Arrow-backed columns, NaN in a column);
    # `is_bool_dtype` covers numpy bool and the nullable dtype.
    if not isinstance(mask, pd.Series) or not pd.api.types.is_bool_dtype(mask.dtype):
        raise StrategyError(
            code=reasons.runtime.WHEN_EXPRESSION_NOT_BOOLEAN,
            strategy=strategy,
            message=(
                f"when expression on column {column!r} did not produce a "
                f"boolean Series (got {type(mask).__name__}"
                + (f", dtype={mask.dtype}" if isinstance(mask, pd.Series) else "")
                + ")"
            ),
        )
    return mask


def when_source_frame(
    df: pd.DataFrame, ctx: StrategyContext, table: str, expression: str, strategy: str
) -> pd.DataFrame:
    """`df` with every `when:`-read column that some node writes replaced by its pre-mask value.

    A `when:` selects rows by the ORIGINAL values it names, whatever earlier nodes masked. The
    pre-mask copies live in `ctx.group_anchor_snapshots` (built from
    `sequential._when_reads.source_snapshot_columns`). A read no node writes still holds its original value in
    `df`. No snapshot set, a missing copy or an unalignable copy fails closed.
    """
    snapshot_set = ctx.source_snapshot_columns
    try:
        reads = when_column_refs(parse_when_cached(expression))
    except ValidationError:
        return df  # `_eval_predicate` raises the coded grammar error
    if snapshot_set is None or (snapshot_set and not table):
        raise _snapshot_missing(strategy, table)  # no set, or no table to look the set up by
    snapped = [r.column for r in reads if r.column in snapshot_set.get(table, ())]
    snapped = [c for c in snapped if c in df.columns]
    if not snapped:
        return df
    src = df.copy(deep=False)
    for col in snapped:
        # By position: `snapshot_rows` fails closed on a length mismatch and never aligns by label.
        # `ctx.gate_positions` is None here (the predicate sees the whole frame).
        snapshot = snapshot_rows(
            ctx, table, col, len(df), lambda _msg: _snapshot_missing(strategy, table)
        )
        if snapshot is None:
            raise _snapshot_missing(strategy, table)
        src[col] = snapshot.array
    return src


def _snapshot_missing(strategy: str, table: str) -> StrategyError:
    # Table only: a column name or a predicate can carry user data.
    return StrategyError(
        code=reasons.runtime.WHEN_SOURCE_SNAPSHOT_MISSING,
        strategy=strategy,
        message=f"when: on table {table!r} has no pre-mask snapshot for a column it reads",
    )


def run_with_when_gate(
    handler: StrategyHandler,
    df: pd.DataFrame,
    column: str,
    plan: ColumnSeed,
    ctx: StrategyContext,
    outputs: tuple[str, ...] = (),
    selection: Selection | None = None,
) -> tuple[pd.DataFrame, list[QualityWarning]]:
    """Invoke `handler.run(...)` directly when `plan.when` is None.

    When `plan.when` is set, evaluate the predicate on the pre-mask frame from
    `when_source_frame`, run the
    handler on the matching subset, and stitch the result back into
    `df` at those row positions. Rows that do not match are left
    untouched.

    Raises `StrategyError` (code one of: ``numexpr_required``,
    ``when_expression_error``, ``when_expression_not_boolean``) when
    the predicate cannot be evaluated or does not return a boolean
    Series. Bad-expression failure is fatal: the operator should see
    the typed error and fix the plan rather than silently
    passing-through a misconfigured gate.
    """
    table = getattr(ctx, "current_table", "")  # test doubles may omit it
    # (0, 0) is booked only where the strategy truly ran on no row: a frame with no rows here, an
    # empty selection below, an all-sentinel date column in the handler. Any other exit leaves the
    # column without counts, and the leakage scan fails it as not checked.
    if len(df) == 0:
        _book_own_rows(ctx, column, 0, 0)
    own_rows = plan.strategy == "faker"
    before = _faker_source_cells(df, column, ctx) if own_rows else None
    if plan.when is None:
        rows = df.index
        out, warnings = handler.run(df, column, plan, ctx)
        require_same_rows(rows, out, column=column, strategy=plan.strategy, table=table)
        if own_rows:
            _record_faker_own_rows(ctx, column, before, out, None)
        return out, warnings

    # A handler's fail-closed preflight (e.g. CodeSetHandler validating its corpus) would be
    # skipped by the zero-match short-circuit below, so a missing corpus passed silently when the
    # predicate matched no row. Call the optional `preflight(plan, ctx)` first, always.
    preflight = getattr(handler, "preflight", None)
    if preflight is not None:
        preflight(plan, ctx)

    source = when_source_frame(df, ctx, table, plan.when, plan.strategy)
    mask = _eval_predicate(source, plan.when, plan.strategy, column=column)

    positions = selected_positions(mask)
    if selection is not None:
        selection.positions = positions
    if not positions.size:
        _book_own_rows(ctx, column, 0, 0)
        return df, []

    # Rows travel by position from here on: the handler sees `df.iloc[positions]` (labels kept
    # for the row-count check), snapshots are read at the same positions (`snapshot_rows`) and the
    # results are written back at them. A label lookup mis-selects rows on a repeated label.
    sub_df = df.iloc[positions].copy()
    sub_rows = sub_df.index
    err_start = len(ctx.row_errors)
    sub_df, warnings = handler.run(
        sub_df, column, plan, gated_context(ctx, column, positions, len(df))
    )
    # Before the write-back below, which would turn a dropped row into a null.
    require_same_rows(sub_rows, sub_df, column=column, strategy=plan.strategy, table=table)
    # B1: remap subset-relative row-error indices to full-table positions before they leave the
    # gate: the k-th mask-True row sits at positions[k] and row errors keep row order.
    if len(ctx.row_errors) > err_start:
        # `.tolist()` (only on the rare error path) gives a plain Sequence.
        _remap_gated_row_errors(ctx, err_start, positions.tolist())
    # Stitch every column the handler WROTE back for the selected rows, not just the dispatch
    # `column`: `outputs` is the node's resolved write set (a multi-column joint_mask writes its
    # whole `columns` config). An output the handler did not return is skipped. A returned column
    # the frame lacks (a creator such as group_key) is created, with a missing value on every
    # row the gate did not select, as `df.loc[mask, col] = ...` always did.
    for out_col in dict.fromkeys((column, *outputs)):
        if out_col not in sub_df.columns:
            continue
        produced = sub_df[out_col]
        if out_col in df.columns:
            reject_gated_string_on_numeric(
                df[out_col], produced, mask, table=table, column=out_col, strategy=plan.strategy
            )
            widen_numeric_target_for_strings(df, out_col, produced)
        stitch_rows(df, out_col, produced, positions)
        if out_col != column:
            release_written_output(ctx, out_col)
    if own_rows:
        _record_faker_own_rows(ctx, column, before, df, positions)
    return df, warnings
