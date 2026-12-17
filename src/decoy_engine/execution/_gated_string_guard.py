"""Execution guard: a `when:`-gated write keeps the retained values and never mixes kinds.

`run_with_when_gate` is the single choke point for in-core gated writes. A handler returns values
for the selected rows only; the rows the gate left keep what they held. One Arrow column cannot
hold a string beside an integer, and the failure is a late `pyarrow.ArrowInvalid` at
reconstruction that quotes a cell. What the handler produced is known only once it has run (Faker
resolves its provider at run time, and a formula or a date handler can return any kind), so the
check compares the produced values with the values left in the column, row by row.

`gated_column` builds the complete column before it is installed. The two sides must hold the same
kind (`contracts/value_kind.py`): a mismatch, or a pair of kinds that no lossless Arrow type holds
together, raises `gated_string_output_on_numeric_unsupported` with fixed kind names and no value.
A null on either side has no kind, so a gate that selects every non-null row may replace the whole
column with another kind. Integers and floats never share a column, except integers beside
retained floats when each converts to float64 exactly, so an integer is never rounded.

`require_same_rows` is the other guard at this choke point: a mask handler must hand back
the rows it was given. Every pandas handler runs through `run_with_when_gate` (plain or gated)
or the composite dispatch in `_pandas_adapter._dispatch_mask_node`, and chunked runs call that
adapter once per chunk. The gated write-back is positional, so without the check a dropped
row becomes a null and the run reports success.
"""

from __future__ import annotations

from typing import Any, NoReturn

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import is_text, scatter_text
from decoy_engine.contracts.value_kind import (
    BINARY,
    DECIMAL,
    FLOAT,
    INTEGER,
    STRING,
    TEMPORAL,
    kind_of_arrow_type,
    kind_of_values,
)
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.internal.pandas_compat import arrow_to_series, exact_int_types_mapper

# Data-conversion failures. Their text quotes a cell, so none is ever chained or shown.
_CONVERSION_ERRORS = (pa.ArrowException, ValueError, OverflowError, TypeError)


def _label(kinds: frozenset[str]) -> str:
    if not kinds:
        return "none"
    return next(iter(kinds)) if len(kinds) == 1 else "mixed"


def _refusal(
    table: str, column: str, strategy: str, retained: str, produced: str
) -> ExecutionError:
    return ExecutionError(
        code=reasons.runtime.GATED_STRING_OUTPUT_ON_NUMERIC_UNSUPPORTED,
        message=(
            f"Column {table}.{column} is masked under {strategy!r} with a `when:` row gate, and "
            f"the result would hold {produced} values beside retained {retained} values. One "
            "column cannot hold both. Mask the whole column (drop `when:`), convert the column "
            "upstream, or use a strategy that returns the column's own kind."
        ),
    )


def _arrow(series: pd.Series) -> pa.Array:
    if isinstance(series.dtype, pd.CategoricalDtype):
        series = series.astype(object)
    array = pa.Array.from_pandas(series)
    return array.combine_chunks() if isinstance(array, pa.ChunkedArray) else array


def _may_share(retained: frozenset[str], produced: frozenset[str]) -> bool:
    """Whether retained and produced values may sit in one column.

    The same kind may. So may integers beside retained floats, because a pandas read turns an
    integer column that holds a null into float64, so a float column can be an integer source.
    The integers must still convert to float64 exactly (checked at the merge). Floats beside
    retained integers never may: they would round or promote the integers."""
    return retained == produced or (retained == {FLOAT} and produced == {INTEGER})


def _wider_int(retained: pa.Array, produced: pa.Array) -> pa.DataType | None:
    a, b = retained.type, produced.type
    if pa.types.is_signed_integer(a) == pa.types.is_signed_integer(b):
        return a if a.bit_width >= b.bit_width else b
    # Mixed signedness: no type holds every value of both, so the actual values decide. The
    # retained type first (the column keeps its type), then a type that holds both sides.
    for target in (a, pa.int64(), pa.uint64()):
        try:
            _exact(produced, target)
            _exact(retained, target)
        except _CONVERSION_ERRORS:
            continue
        return target
    return None


def _common_type(retained: pa.Array, produced: pa.Array) -> pa.DataType | None:
    """The one Arrow type that holds values of both, or None when no lossless type does."""
    a, b = retained.type, produced.type
    if a == b:
        return a
    if pa.types.is_dictionary(a) or pa.types.is_dictionary(b):
        return None
    kind = kind_of_arrow_type(a)
    if kind == FLOAT and kind_of_arrow_type(b) == INTEGER:
        return a  # exact only if every integer converts; `_exact` proves it
    if kind != kind_of_arrow_type(b):
        return None
    if kind == STRING:
        return (
            pa.large_string()
            if pa.types.is_large_string(a) or pa.types.is_large_string(b)
            else pa.string()
        )
    if kind == BINARY:
        return (
            pa.large_binary()
            if pa.types.is_large_binary(a) or pa.types.is_large_binary(b)
            else pa.binary()
        )
    if kind == INTEGER:
        return _wider_int(retained, produced)
    if kind == FLOAT:
        return a if a.bit_width >= b.bit_width else b
    if kind == DECIMAL and pa.types.is_decimal128(a) and pa.types.is_decimal128(b):
        scale = max(a.scale, b.scale)
        precision = max(a.precision - a.scale, b.precision - b.scale) + scale
        return pa.decimal128(precision, scale) if precision <= 38 else None
    if kind == TEMPORAL and pa.types.is_timestamp(a) and pa.types.is_timestamp(b) and a.tz == b.tz:
        units = ["s", "ms", "us", "ns"]
        return a if units.index(a.unit) >= units.index(b.unit) else b
    return None


def _exact(array: pa.Array, target: pa.DataType) -> pa.Array:
    """`array` as `target`, proven lossless by a safe cast and a typed round trip."""
    if array.type == target:
        return array
    out = array.cast(target, safe=True)
    if not out.cast(array.type, safe=True).equals(array):
        raise ValueError("not exact")
    return out


class _NotStorableError(ValueError):
    """The merged column does not convert to pandas. Carries no text."""


def _not_storable(_column: str) -> NoReturn:
    raise _NotStorableError


def _installed(merged: pa.Array | pa.ChunkedArray, preferred: list[tuple[Any, pa.DataType]]) -> Any:
    """The merged Arrow column as a pandas array, keeping a compatible extension dtype.

    A null-bearing integer column stays integer (nullable), never float64."""
    has_null = merged.null_count > 0

    def mapper(arrow_type: pa.DataType) -> Any:
        for dtype, side_type in preferred:
            if (
                side_type == arrow_type
                and isinstance(dtype, pd.api.extensions.ExtensionDtype)
                and not isinstance(dtype, pd.CategoricalDtype)
            ):
                return dtype
        if has_null and pa.types.is_integer(arrow_type):
            return exact_int_types_mapper(arrow_type)
        return None

    return arrow_to_series(merged, on_unrepresentable=_not_storable, types_mapper=mapper).array


def _all_null(current: pd.Series, n_rows: int) -> Any:
    """A fresh all-null column of `current`'s type. Nothing of the source survives: a copy with
    nulls written in place would keep a category or dictionary entry that held a masked value."""
    if isinstance(current.dtype, pd.CategoricalDtype):
        arrow_type = pa.array(current.cat.categories).type
    else:
        arrow_type = _arrow(current).type
        if pa.types.is_dictionary(arrow_type):
            arrow_type = arrow_type.value_type
    return _installed(pa.nulls(n_rows, arrow_type), [(current.dtype, arrow_type)])


def _merge(
    current: pd.Series | None,
    produced: pd.Series,
    positions: np.ndarray[Any, Any],
    n_rows: int,
    retained_kinds: frozenset[str],
    produced_kinds: frozenset[str],
) -> Any | None:
    """The whole column after the write, or None when the two sides cannot share one type."""
    selected = np.zeros(n_rows, dtype=bool)
    selected[positions] = True
    produced_arr = _arrow(produced)
    retained_idx = np.flatnonzero(~selected)
    retained_arr = _arrow(current).take(pa.array(retained_idx)) if current is not None else None
    if retained_arr is None:
        target = produced_arr.type
    elif not produced_kinds:
        target = produced_arr.type if pa.types.is_null(retained_arr.type) else retained_arr.type
    elif not retained_kinds:
        target = produced_arr.type
    else:
        common = _common_type(retained_arr, produced_arr)
        if common is None:
            return None
        target = common
    produced_part = (
        pa.nulls(len(produced_arr), target) if not produced_kinds else _exact(produced_arr, target)
    )
    if retained_arr is None or not retained_kinds:
        retained_part = pa.nulls(len(retained_idx), target)
    else:
        retained_part = _exact(retained_arr, target)
    order = np.empty(n_rows, dtype=np.int64)
    order[retained_idx] = np.arange(len(retained_idx))
    order[positions] = len(retained_idx) + np.arange(len(positions))
    if is_text(target):
        # Width-aware: the replaced rows may push the text past 32-bit offsets.
        base = pa.concat_arrays([retained_part, pa.nulls(len(positions), target)]).take(
            pa.array(order)
        )
        merged = scatter_text(
            base,
            pa.array(selected),
            produced_part.take(pa.array(np.argsort(positions, kind="stable"))),
        )
    else:
        merged = pa.concat_arrays([retained_part, produced_part]).take(pa.array(order))
    preferred = [(produced.dtype, produced_arr.type)]
    if current is not None and retained_arr is not None:
        preferred.insert(0, (current.dtype, retained_arr.type))
    return _installed(merged, preferred)


def gated_column(
    current: pd.Series | None,
    produced: pd.Series,
    positions: np.ndarray[Any, Any],
    n_rows: int,
    *,
    table: str,
    column: str,
    strategy: str,
) -> Any:
    """The array to install as `column` after a gated write, or a coded refusal.

    `current` is the column before the write (None when the handler creates it), `produced` the
    handler's values for the selected `positions`. Retained rows keep their values and order.
    """
    produced_kinds = kind_of_values(produced)
    selected_all = len(positions) == n_rows
    retained_kinds: frozenset[str] = frozenset()
    if current is not None and not selected_all:
        keep = np.ones(n_rows, dtype=bool)
        keep[positions] = False
        retained_kinds = kind_of_values(current.iloc[np.flatnonzero(keep)])
    if len(produced_kinds) > 1 or len(retained_kinds) > 1:
        raise _refusal(table, column, strategy, _label(retained_kinds), _label(produced_kinds))
    if retained_kinds and produced_kinds and not _may_share(retained_kinds, produced_kinds):
        raise _refusal(table, column, strategy, _label(retained_kinds), _label(produced_kinds))
    if current is not None and not retained_kinds and not produced_kinds:
        return _all_null(current, n_rows)
    if selected_all:
        return produced.array
    result = None
    failed = False
    try:
        result = _merge(current, produced, positions, n_rows, retained_kinds, produced_kinds)
    except MemoryError:
        raise
    except _CONVERSION_ERRORS:
        failed = True
    # Raised outside the handler, so no chained exception quotes a cell.
    if failed or result is None:
        raise _refusal(table, column, strategy, _label(retained_kinds), _label(produced_kinds))
    return result


def require_same_rows(
    before: pd.Index, after: pd.DataFrame, *, column: str, strategy: str, table: str = ""
) -> None:
    """Raise `handler_row_count_changed` unless `after` has exactly `before`'s index, in order.

    The message carries the table, column, strategy and the two counts; never a value or label.
    """
    if after.index is before or after.index.equals(before):
        return
    where = f"table {table!r} " if table else ""
    detail = (
        f"returned {len(after)} rows for {len(before)} given"
        if len(after) != len(before)
        else f"kept {len(before)} rows but changed their index labels or order"
    )
    raise ExecutionError(
        code=reasons.runtime.HANDLER_ROW_COUNT_CHANGED,
        message=f"the {strategy!r} handler on {where}column {column!r} {detail}.",
    )
