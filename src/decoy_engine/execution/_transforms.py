"""Per-op execution for the V2 narrow transform surface.

Each TransformOp variant maps to a single pure ``apply_transform(df, op) -> df``
function that operates on a pandas DataFrame. The dispatch lives in
``apply_transforms(df, ops)`` which iterates in declared order.

Nothing in the masking adapters calls these. ``run_pipeline`` applies a mask
table's transforms once, over the whole table, before any route reads it, through
``_transforms_table.apply_table_transforms`` (full-frame source resolution and
the sequential loader). That wrapper carries the row ordinals in the frame index,
so the ops here keep the index they are given: filter, sort, limit and dedupe
must not reset it, or the source-row lineage is lost.

Pandas semantics for expression evaluation: pandas ``DataFrame.eval``
resolves ``@var``-style references BEFORE engine dispatch by walking the
caller's locals + globals (`_replace_locals` in pandas internals). The
numexpr engine pin does NOT prevent that scope-walk; a malicious
expression like ``a + @pd.compat.os.system('touch /tmp/pwned')`` will
execute the side-effecting call even with ``engine='numexpr'`` because
``@pd`` resolves to the module-top ``pd`` import in this file's globals.

We therefore (1) pin ``engine='numexpr'`` to keep perf characteristics
predictable and to raise ``ImportError`` (mapped to ``numexpr_required``)
when the dep is missing, and (2) pass ``local_dict={}`` + ``global_dict={}``
explicitly to clamp the eval scope to the DataFrame's columns. Column
references resolve through pandas's column-scope path, NOT through
locals/globals, so legitimate expressions like ``age >= 18`` still work.
This closes C1 (2026-05-30).

References:
- pandas DataFrame.eval docs (local_dict / global_dict parameters)
- Q16 (2026-05-30) flagged the Python-engine fallback as a
  code-execution vector; C1 found that the numexpr pin alone does
  not address it because @var resolution is engine-independent.

Compile-time validators in ``apply_transforms`` reject:
- ``derive.column`` already present (would silently overwrite)
- ``drop_column.columns`` not present (typo would silently no-op)
- ``sort.by`` not present (typo would raise mid-sort)
- ``sort.ascending`` list length mismatched against ``by`` length

These pre-checks fire before the dataframe is touched so the error
surface is "your config is wrong" not "your data is wrong."
"""

from __future__ import annotations

import logging
import warnings
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, NoReturn, TypeVar

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._pandas_meta import stored_index_fields
from decoy_engine.config import (
    DedupeOp,
    DeriveOp,
    DropColumnOp,
    FilterOp,
    LimitOp,
    SortOp,
    TransformOp,
)
from decoy_engine.expressions import families_after
from decoy_engine.expressions._expression_types import (
    ExpressionBinder,
    Families,
    expression_type_mismatch,
    first_column_read,
    parse_expression,
)
from decoy_engine.expressions._when_types import WhenTypeMismatch
from decoy_engine.reasons import CodedRefusal

_log = logging.getLogger(__name__)
_F = TypeVar("_F", bound=Callable[..., Any])


def _eval_clamped(df: pd.DataFrame, expression: str, *, label: str) -> object:
    """df.eval pinned to numexpr with a clamped scope, fallback surfaced.

    Audit L1 (2026-06-12): on extension-array dtypes pandas silently
    falls back from numexpr to the python engine and emits an
    unmonitored RuntimeWarning -- the Q16 sandbox posture (numexpr
    pinned) degrades without anyone seeing it. Transforms have no
    QualityWarning return channel, so the fallback is captured and
    re-emitted through the engine logger where job logs pick it up.
    """
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", RuntimeWarning)
        result = df.eval(expression, engine="numexpr", local_dict={}, global_dict={})
    for w in caught:
        if issubclass(w.category, RuntimeWarning):
            _log.warning(
                # Never the expression or the pandas text: either can embed data values.
                "transform %s: numexpr fell back to the python engine",
                label,
            )
    return result


# Returned by `_eval_guarded` when the expression failed. A value, not an exception, so the
# caller raises its coded refusal outside any handler and nothing from the evaluator follows it.
_EVAL_FAILED = object()


# The classes a bad expression makes pandas or numexpr raise: an undefined name (`NameError`),
# bad syntax, a wrong operand type or value, a missing attribute or key, an unsupported operator,
# and arithmetic faults. A missing numexpr (`ImportError`) and any other class are not here, so
# they reach the entry boundary.
_EXPRESSION_FAILURES = (
    ArithmeticError,
    AttributeError,
    LookupError,
    NameError,
    NotImplementedError,
    SyntaxError,
    TypeError,
    ValueError,
)


@dataclass(frozen=True)
class SourceColumns:
    """What the source says about the columns of a table: the type and the family of each, and a
    typed view of those that the config declares a type for.

    A view reads the rows that are there at this step, for one expression or one sort. It is never
    written back: the declared cast reads the same text later."""

    types: Mapping[str, pa.DataType] = field(default_factory=dict)
    families: Families = field(default_factory=dict)
    views: Mapping[str, Callable[[pd.Index[Any]], pd.Series[Any]]] = field(default_factory=dict)


NO_SOURCE = SourceColumns()


def _typed(source: SourceColumns, df: pd.DataFrame, names: Iterable[str]) -> pd.DataFrame:
    """`df`, or a frame of the columns `names` with the typed view of each that has one."""
    wanted = set(names)
    if not wanted & source.views.keys():
        return df
    read = {
        n: source.views[n](df.index) if n in source.views else df[n]
        for n in df.columns
        if n in wanted
    }
    return pd.DataFrame(read, index=df.index, copy=False)


def _refuse_types(found: WhenTypeMismatch) -> NoReturn:
    raise TransformError(
        reasons.runtime.EXPRESSION_LITERAL_TYPE_MISMATCH,
        column=found.reference,
        problem=found.problem,
    )


def _eval_guarded(
    df: pd.DataFrame, expression: str, *, label: str, source: SourceColumns = NO_SOURCE
) -> object:
    """`_eval_clamped`, with an expression failure turned into `_EVAL_FAILED`. The evaluator's
    exception quotes the expression, so it is dropped here.

    The type rule is applied to the values first, for what the compile check could not know. The
    evaluator then reads a frame of its own (`ExpressionBinder`), so no label of `df` can meet a
    name of the evaluation."""
    parsed = parse_expression(expression)
    if parsed is not None:
        # Outside the handler below: a cell that does not parse has a refusal of its own.
        df = _typed(source, df, parsed.names())
    try:
        if parsed is not None:
            index = df.index

            def evaluate(part: str, read: dict[str, Any]) -> object:
                frame = pd.DataFrame(read, index=index, copy=False)
                answer = _eval_clamped(frame, part, label=label)
                if not isinstance(answer, pd.Series) or answer.index.equals(index):
                    return answer
                if not bool(index.isin(answer.index).all()):
                    raise ValueError("a part of the expression has no answer for some rows")
                return answer.reindex(index)

            binder = ExpressionBinder(parsed, df, evaluate, source.families, _refuse_types)
            held = binder.families.get
            found = expression_type_mismatch(parsed, held)
            if found is not None:
                _refuse_types(found)
            expression, made = binder.expression(test=label == "filter")
            df = pd.DataFrame(binder.bound, index=df.index, copy=False)
            if made:
                return df[expression]
        return _eval_clamped(df, expression, label=label)
    except _EXPRESSION_FAILURES:
        return _EVAL_FAILED


def _arrow_capacity_refusal(exc: BaseException) -> BaseException | None:
    """The transform-only resource case: a fresh Arrow capacity error. Memory and storage failures
    are handled by the shared rule in `refusal_boundary`."""
    if isinstance(exc, pa.ArrowCapacityError):
        return pa.ArrowCapacityError("transform exceeded an Arrow capacity limit")
    return None


class TransformError(CodedRefusal):
    """Raised by apply_transforms when an op references missing columns or
    would overwrite an existing one. Carries ``code`` so the platform's
    failed-path classifier can route it to the right manifest section.

    The text is fixed by the code (`CodedRefusal`) plus the configured column when one is
    named. An expression, a column list or a pandas message never reaches it.
    """

    HINTS = {
        "config_references_stored_index": (
            "The config references a field the source stores as a pandas index field. "
            "Transforms discard the stored index, so the reference would not resolve; "
            "reference a data column instead."
        ),
        "numexpr_required": "Transforms require numexpr; install it with: pip install numexpr",
        "sort_column_missing": "A sort.by column is not in the table.",
        "sort_ascending_length_mismatch": "sort.ascending must have one entry per sort.by column.",
        "sort_unsupported_type": (
            "A sort.by column cannot be ordered, or holds nested (list/struct/map) values."
        ),
        "dedupe_column_missing": "A dedupe.columns entry is not in the table.",
        "dedupe_unsupported_type": (
            "A dedupe column cannot be compared, or holds nested (list/struct/map) values."
        ),
        "derive_column_already_exists": (
            "The derive.column already exists on the table; rename it or drop the existing "
            "column first."
        ),
        "derive_result_length_mismatch": "A derive result must have one value per table row.",
        "drop_column_missing": "A drop_column entry is not in the table.",
        "unknown_transform_op": "The transform op type is not supported.",
        "duplicate_source_field_names": "The source repeats a field name; rename the duplicates.",
        "transform_lineage_mismatch": "The transform output columns did not match the tracked bindings.",
        "derive_result_not_convertible": "The derived column could not be converted to Arrow.",
        "transform_failed": "A transform could not be applied to this table.",
    }


def transform_failed() -> TransformError:
    return TransformError(reasons.runtime.TRANSFORM_FAILED)


def transform_boundary(entry: str) -> Callable[[_F], _F]:
    """The boundary of a public transform entry: a foreign failure becomes `transform_failed`."""
    return reasons.refusal_boundary(transform_failed, entry=entry, resource=_arrow_capacity_refusal)


def _structured_references(table_config: Mapping[str, Any], config: Mapping[str, Any]) -> set[str]:
    """Names a structured config reference resolves to a SOURCE binding.

    Walks the ops in order: a `derive` target is a definition (it introduces a
    derived binding), and a later structured reference to that name resolves to
    the binding, not to a source field. Names still bound to `derived` after the
    last op are excluded from the post-transform references (mask columns,
    relationship keys, group_by anchors).
    """
    refs: set[str] = set()
    derived: set[str] = set()
    for op in table_config.get("transforms") or []:
        kind = op.get("op")
        if kind == "sort":
            refs |= {c for c in op.get("by") or [] if c not in derived}
        elif kind == "dedupe":
            refs |= {c for c in op.get("columns") or [] if c not in derived}
        elif kind == "drop_column":
            for col in op.get("columns") or []:
                if col in derived:
                    derived.discard(col)
                else:
                    refs.add(col)
        elif kind == "derive":
            derived.add(op["column"])
    final: set[str] = set()
    for col in table_config.get("columns") or []:
        final.add(col["name"])
        if col.get("strategy") in ("date_shift", "group_key"):
            group_by = (col.get("provider_config") or {}).get("group_by")
            if isinstance(group_by, str) and group_by:
                final.add(group_by)
    name = table_config.get("name")
    for rel in config.get("relationships") or []:
        ends = [rel.get("parent") or {}, *(rel.get("children") or [])]
        for end in ends:
            if end.get("table") == name:
                final.update(end.get("columns") or [])
    return refs | (final - derived)


@transform_boundary("check_transform_source_schema")
def check_transform_source_schema(
    config: Mapping[str, Any], table_name: str, schema: pa.Schema
) -> None:
    """Schema-only guard for a transform-bearing table; reads no values.

    Rejects duplicate physical field names and any STRUCTURED config reference to
    a stored pandas index field. Free-text filter and derive expressions are not
    parsed: the stored index never reaches the frame, so an expression naming it
    fails during evaluation with the existing expression error codes.
    """
    # Function-local: `_guards` imports `TransformError` from this module.
    from decoy_engine.execution import _guards

    _guards.refuse_duplicate_field_names(table_name, schema.names)
    stored = stored_index_fields(schema)
    if not stored:
        return
    table_config = next(
        (t for t in config.get("tables") or [] if t.get("name") == table_name), {"name": table_name}
    )
    hit = sorted(stored & _structured_references(table_config, config))
    if hit:
        raise TransformError(reasons.runtime.CONFIG_REFERENCES_STORED_INDEX, column=table_name)


@transform_boundary("reject_config_references_stored_index")
def reject_config_references_stored_index(
    config: Mapping[str, Any], table: str, schema: pa.Schema, registry: Any
) -> None:
    """Refuse a masked table whose config names a stored pandas index field.

    The chunked oracle consumes the stored index as the frame index, so a configured
    column of that name, or a sibling or `when:` reference to it, would not resolve.
    A configured entry named like the field, or any registry-bound `column_access`
    read or write of it (NFKC-normalized like `read_set`), raises
    `config_references_stored_index`. Only a positive reference refuses: a `reads_unknown`
    declaration (an unparsable predicate) runs on the oracle route as it always did, and a
    `writes_unknown` one (an undeclared strategy or a malformed bundle) is refused earlier by
    `check_chunked_compatibility` with `strategy_not_chunk_safe`. Schema only, no
    values are read.
    """
    stored = stored_index_fields(schema)
    if not stored:
        return
    import unicodedata

    from decoy_engine.plan.column_access import column_access

    table_config: Mapping[str, Any] = next(
        (t for t in config.get("tables") or [] if t.get("name") == table), {}
    )
    entries = [c for c in table_config.get("columns") or [] if isinstance(c, dict)]
    referenced = {c["name"] for c in entries if isinstance(c.get("name"), str)}
    for entry in entries:
        access = column_access(entry, registry)
        referenced |= access.reads | access.writes
    normalized = {unicodedata.normalize("NFKC", n) for n in referenced}
    hit = sorted(
        f for f in stored if f in referenced or unicodedata.normalize("NFKC", f) in normalized
    )
    if hit:
        raise TransformError(reasons.runtime.CONFIG_REFERENCES_STORED_INDEX, column=table)


def _apply_filter(df: pd.DataFrame, op: FilterOp, source: SourceColumns) -> pd.DataFrame:
    numexpr_missing = False
    mask: object = _EVAL_FAILED
    try:
        # Q16 + C1 fix: pin engine to numexpr AND clamp the eval
        # scope to the DataFrame's columns. The local_dict/global_dict
        # empties block @var-style scope walks that would otherwise reach
        # module-top imports (e.g. `@pd.compat.os.system(...)`).
        mask = _eval_guarded(df, op.expression, label="filter", source=source)
    except ImportError:
        numexpr_missing = True
    # Raised outside the handler: nothing from the evaluator follows the refusal.
    if numexpr_missing:
        raise TransformError(reasons.runtime.NUMEXPR_REQUIRED)
    if mask is _EVAL_FAILED:
        raise TransformError(reasons.runtime.FILTER_EXPRESSION_ERROR)
    # QA-10 F8 (2026-06-01): accept pandas nullable BooleanDtype too.
    # The pre-fix equality check `mask.dtype != bool` rejected
    # `pd.BooleanDtype()` which arises naturally from numexpr eval over
    # nullable-integer or nullable-boolean columns (the default Arrow ->
    # pandas conversion). `pd.api.types.is_bool_dtype` accepts both
    # numpy bool and pandas nullable BooleanDtype. Same fix shape as
    # QA-3 F4 closure on the masking-side `when_gate`.
    if not isinstance(mask, pd.Series) or not pd.api.types.is_bool_dtype(mask.dtype):
        raise TransformError(reasons.runtime.FILTER_EXPRESSION_NOT_BOOLEAN)
    # A method such as `sort_values` gives the answers in another order than that of the rows.
    kept = mask if mask.index.equals(df.index) else mask.reindex(df.index)
    if bool(kept.isna().any()):
        # Every test settles its blanks, so this is a fault of the engine. A row with no answer is
        # never dropped or kept in silence.
        read = first_column_read(op.expression, df)
        raise TransformError(reasons.runtime.FILTER_EXPRESSION_NOT_BOOLEAN, column=read)
    return df[kept.to_numpy(dtype=bool)]


_NESTED = (list, tuple, dict, set, np.ndarray)


def _reject_nested_keys(
    df: pd.DataFrame, columns: Any, *, code: reasons.ReasonCode, op: str
) -> None:
    """Nested values (Arrow list/struct/map columns) have no pandas sort order or hash,
    and pandas does not always fail on them: it can compare them by identity. Refuse
    them as keys up front."""
    for col in columns:
        series = df[col]
        if series.dtype != object:
            continue
        first = series.dropna().head(1)
        if len(first) and isinstance(first.iloc[0], _NESTED):
            raise TransformError(code)


def _apply_sort(df: pd.DataFrame, op: SortOp, source: SourceColumns) -> pd.DataFrame:
    missing = [c for c in op.by if c not in df.columns]
    if missing:
        raise TransformError(reasons.runtime.SORT_COLUMN_MISSING)
    ascending = op.ascending
    if isinstance(ascending, list) and len(ascending) != len(op.by):
        raise TransformError(reasons.runtime.SORT_ASCENDING_LENGTH_MISMATCH)
    _reject_nested_keys(df, op.by, code=reasons.plan.SORT_UNSUPPORTED_TYPE, op="sort")
    result: pd.DataFrame | None = None
    try:
        # The keys are sorted in a frame of their own, by position: the table keeps its text.
        keys = _typed(source, df, op.by).loc[:, list(dict.fromkeys(op.by))]
        keys = keys.reset_index(drop=True)
        order = keys.sort_values(by=op.by, ascending=ascending, kind="stable").index
        result = df.iloc[order.to_numpy()]
    except (TypeError, ValueError):
        result = None
    if result is None:
        raise TransformError(reasons.runtime.SORT_UNSUPPORTED_TYPE)
    return result


def _apply_limit(df: pd.DataFrame, op: LimitOp) -> pd.DataFrame:
    return df.head(op.n)


def _apply_dedupe(df: pd.DataFrame, op: DedupeOp) -> pd.DataFrame:
    if op.columns is not None:
        missing = [c for c in op.columns if c not in df.columns]
        if missing:
            raise TransformError(reasons.runtime.DEDUPE_COLUMN_MISSING)
    keys = op.columns if op.columns is not None else list(df.columns)
    _reject_nested_keys(df, keys, code=reasons.plan.DEDUPE_UNSUPPORTED_TYPE, op="dedupe")
    result: pd.DataFrame | None = None
    try:
        result = df.drop_duplicates(subset=op.columns)
    except (TypeError, ValueError):
        result = None
    if result is None:
        raise TransformError(reasons.runtime.DEDUPE_UNSUPPORTED_TYPE)
    return result


def _apply_derive(df: pd.DataFrame, op: DeriveOp, source: SourceColumns) -> pd.DataFrame:
    if op.column in df.columns:
        raise TransformError(reasons.runtime.DERIVE_COLUMN_ALREADY_EXISTS)
    numexpr_missing = False
    result: object = _EVAL_FAILED
    try:
        # Q16 + C1 fix: see _apply_filter for the full rationale.
        result = _eval_guarded(df, op.expression, label="derive", source=source)
    except ImportError:
        numexpr_missing = True
    if numexpr_missing:
        raise TransformError(reasons.runtime.NUMEXPR_REQUIRED)
    if result is _EVAL_FAILED:
        raise TransformError(reasons.runtime.DERIVE_EXPRESSION_ERROR, column=op.column)
    # Q21 fix: df.assign() avoids the df.copy() full materialization; pandas
    # internally shares column references for unmodified columns. At 1M rows
    # x 50 columns this is ~200-400 MB savings per derive op.
    assigned: pd.DataFrame | None = None
    try:
        assigned = df.assign(**{op.column: result})
    except ValueError:
        # Only a positional array whose leading length differs from the frame is a length
        # mismatch; any other failure goes to the entry boundary.
        if not (isinstance(result, (np.ndarray, list, tuple)) and len(result) != len(df)):
            raise
    if assigned is None:
        raise TransformError(reasons.runtime.DERIVE_RESULT_LENGTH_MISMATCH, column=op.column)
    return assigned


def _apply_drop_column(df: pd.DataFrame, op: DropColumnOp) -> pd.DataFrame:
    missing = [c for c in op.columns if c not in df.columns]
    if missing:
        raise TransformError(reasons.runtime.DROP_COLUMN_MISSING)
    return df.drop(columns=op.columns)


@transform_boundary("apply_transform")
def apply_transform(
    df: pd.DataFrame, op: TransformOp, *, source: SourceColumns = NO_SOURCE
) -> pd.DataFrame:
    """Apply a single transform op. Pure: returns a new DataFrame; never mutates. `source` gives
    what the source says about a column."""
    if isinstance(op, FilterOp):
        return _apply_filter(df, op, source)
    if isinstance(op, SortOp):
        return _apply_sort(df, op, source)
    if isinstance(op, LimitOp):
        return _apply_limit(df, op)
    if isinstance(op, DedupeOp):
        return _apply_dedupe(df, op)
    if isinstance(op, DeriveOp):
        return _apply_derive(df, op, source)
    if isinstance(op, DropColumnOp):
        return _apply_drop_column(df, op)
    raise TransformError(reasons.runtime.UNKNOWN_TRANSFORM_OP)


@transform_boundary("apply_transforms")
def apply_transforms(
    df: pd.DataFrame, ops: list[TransformOp], *, source: SourceColumns = NO_SOURCE
) -> pd.DataFrame:
    """Apply transforms in declared order; each op sees the prior op's output. `source` gives what
    the source says about a column."""
    for op in ops:
        df = apply_transform(df, op, source=source)
        source = replace(source, families=families_after(op, source.families))
    return df
