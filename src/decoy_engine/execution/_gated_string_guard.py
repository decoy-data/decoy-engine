"""Execution guard: a `when:`-gated write keeps the retained values and never mixes kinds.

`run_with_when_gate` is the single choke point for in-core gated writes. A handler returns values
for the selected rows only; the rows the gate left keep what they held. One Arrow column cannot
hold a string beside an integer, and the failure is a late `pyarrow.ArrowInvalid` at
reconstruction that quotes a cell. What the handler produced is known only once it has run (Faker
resolves its provider at run time, and a formula or a date handler can return any kind), so the
check compares the produced values with the values left in the column, row by row.

`gated_column` builds the complete column before it is installed. The two sides must hold the same
kind (`contracts/value_kind.py`): a mismatch, or a pair of types whose common type Arrow's own promotion rule
does not name, raises `gated_string_output_on_numeric_unsupported` with fixed kind names and no value.
A null on either side has no kind, so a gate that selects every non-null row may replace the whole
column with another kind. Integers and floats never share a column, except integers beside
retained floats when each converts to float64 exactly, and whole floats beside retained integers
when each converts to the integer type exactly, so a value is never rounded.

`require_same_rows` is the other guard at this choke point: a mask handler must hand back
the rows it was given. Every pandas handler runs through `run_with_when_gate` (plain or gated)
or the composite dispatch in `_pandas_adapter._dispatch_mask_node`, and chunked runs call that
adapter once per chunk. The gated write-back is positional, so without the check a dropped
row becomes a null and the run reports success.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import islice
from typing import Any, NamedTuple, NoReturn

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import (
    array_chunks,
    is_text,
    scatter_text,
    type_kind,
    type_nodes,
)
from decoy_engine._execution_error import name_repr, name_text
from decoy_engine.contracts.value_kind import (
    FLOAT,
    INTEGER,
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
            f"Column {name_text(table)}.{name_text(column)} is masked under {strategy!r} with a `when:` row gate, and "
            f"the result would hold {produced} values beside retained {retained} values. One "
            "column cannot hold both. Mask the whole column (drop `when:`), convert the column "
            "upstream, or use a strategy that returns the column's own kind."
        ),
    )


def _decoded_type(arrow_type: pa.DataType) -> pa.DataType:
    """The plain type a dictionary type decodes to. 32-bit text and binary go to the large type,
    so a decode cannot pass 2 GiB."""
    if not pa.types.is_dictionary(arrow_type):
        return arrow_type
    values = arrow_type.value_type
    if pa.types.is_string(values):
        return pa.large_string()
    if pa.types.is_binary(values):
        return pa.large_binary()
    return values


def _decode(chunk: pa.Array) -> pa.Array:
    if not pa.types.is_dictionary(chunk.type):
        return chunk
    values = chunk.dictionary
    plain = _decoded_type(chunk.type)
    if values.type != plain:
        values = values.cast(plain)
    return values.take(chunk.indices)


def _plain(series: pd.Series) -> tuple[pa.ChunkedArray, pa.DataType]:
    """The one intake: a column as chunks holding plain values, with the type it had before.

    No dictionary comes out, so no dictionary entry of a masked value can reach the output, and
    the chunks are never combined, so wide text stays within 32-bit offsets."""
    if isinstance(series.dtype, pd.CategoricalDtype):
        series = series.astype(object)
    arrow = pa.Array.from_pandas(series)
    plain = _decoded_type(arrow.type)
    chunks = [_decode(chunk) for chunk in array_chunks(arrow)]
    return pa.chunked_array(chunks, type=plain), arrow.type


def _may_share(retained: frozenset[str], produced: frozenset[str]) -> bool:
    """Whether retained and produced values may sit in one column.

    The same kind may. So may integers beside retained floats, because a pandas read turns an
    integer column that holds a null into float64, so a float column can be an integer source.
    The integers must still convert to float64 exactly (checked at the merge). Floats beside
    retained integers may only when each converts to the retained integer type exactly (checked at
    the merge): a handler that sees a null reads its input as float64, so whole numbers come back
    as floats. A fractional float is refused, so no value is rounded."""
    return retained == produced or (
        (retained == {FLOAT} and produced == {INTEGER})
        or (retained == {INTEGER} and produced == {FLOAT})
    )


def _shape(arrow_type: pa.DataType) -> tuple[Any, ...]:
    """The type tree with each node named by its kind, and each struct by its field names."""
    return tuple(
        tuple(node.field(i).name for i in range(node.num_fields))
        if pa.types.is_struct(node)
        else kind_of_arrow_type(node)
        for node in type_nodes(arrow_type)
    )


def _common(a: pa.DataType, b: pa.DataType) -> tuple[pa.DataType, ...]:
    """Arrow's own common type for the two, or nothing when Arrow names none."""
    try:
        merged = pa.unify_schemas(
            [pa.schema([("c", a)]), pa.schema([("c", b)])], promote_options="permissive"
        )
    except pa.ArrowException:
        return ()
    return (merged.field("c").type,)


def _targets(retained: pa.DataType, produced: pa.DataType) -> tuple[pa.DataType, ...]:
    """The types to try for holding both sides, in order. `_exact` proves each one.

    Two types may share a column only when they have the same shape, so no cast changes a
    kind inside a list or struct. Integers beside floats are the one exception: an integer column
    takes whole floats and stays integer, and a float column takes integers and stays float (a
    float32 column may widen to float64). An empty result is
    the refusal."""
    a, b = _shape(retained), _shape(produced)
    if a == b:
        own: tuple[pa.DataType, ...] = (retained, produced)
    elif a == (INTEGER,) and b == (FLOAT,):
        # Whole floats may enter an integer column. Arrow's common type is float64, and that
        # would round the retained integers, so only the retained type is offered.
        return (retained,)
    elif a == (FLOAT,) and b == (INTEGER,):
        own = (retained,)
    else:
        return ()
    return tuple(dict.fromkeys((*own, *_common(retained, produced))))


def _exact(array: pa.Array, target: pa.DataType) -> pa.Array:
    """`array` as `target`, proven lossless by a safe cast and a typed round trip."""
    if array.type == target:
        return array
    if pa.types.is_floating(array.type) and pa.types.is_integer(target):
        # Integer zero has no sign, so a negative zero would change on the way in.
        values = np.asarray(array.drop_null().to_numpy(zero_copy_only=False))
        if bool(np.any(np.signbit(values) & (values == 0))):
            raise ValueError("not exact")
    out = array.cast(target, safe=True)
    if not out.cast(array.type, safe=True).equals(array):
        raise ValueError("not exact")
    return out


def _not_storable(_column: str) -> NoReturn:
    # A bare ValueError: `gated_column` turns it into the coded refusal, with no value text.
    raise ValueError()


class GatedWrite(NamedTuple):
    """The column a gated write built, in the two forms its two consumers read.

    `frame` goes into the pandas frame, where a later node reads it. `proof` is set only for a
    nested merge: the complete Arrow column the merge proved, which the output publishes as it is
    (a pandas cell cannot keep an integer child exact beside a null one)."""

    frame: Any
    proof: pa.ChunkedArray | None


class _Side(NamedTuple):
    """One input of the merge as the installer sees it."""

    dtype: Any  # the pandas dtype the side held
    arrow_type: pa.DataType  # the type it had before intake
    live: bool  # whether any value of it survives the write


def _is_nested(arrow_type: pa.DataType) -> bool:
    """Whether the type is not flat: a root the shared classification calls nested (an empty struct
    has no child), or any node below it, such as an extension's storage or a run-end encoding's
    values."""
    return type_kind(arrow_type) != "other" or any(
        True for _ in islice(type_nodes(arrow_type), 1, 2)
    )


def _claimed(sides: list[_Side], arrow_type: pa.DataType) -> Any:
    """The extension dtype a side holds for exactly `arrow_type`, else None."""
    for side in sides:
        if (
            side.arrow_type == arrow_type
            and isinstance(side.dtype, pd.api.extensions.ExtensionDtype)
            and not isinstance(side.dtype, pd.CategoricalDtype)
        ):
            return side.dtype
    return None


def _flat_frame(merged: pa.Array | pa.ChunkedArray, sides: list[_Side]) -> Any:
    """A flat merge as a pandas array, keeping a compatible extension dtype.

    A null-bearing integer column stays integer (nullable), never float64."""
    has_null = merged.null_count > 0

    def mapper(arrow_type: pa.DataType) -> Any:
        claimed = _claimed(sides, arrow_type)
        if claimed is not None:
            return claimed
        if has_null and pa.types.is_integer(arrow_type):
            return exact_int_types_mapper(arrow_type)
        return None

    return arrow_to_series(merged, on_unrepresentable=_not_storable, types_mapper=mapper).array


def _object_cells(
    n_rows: int,
    current: pd.Series | None,
    produced: pd.Series,
    selected: np.ndarray[Any, Any],
    positions: np.ndarray[Any, Any],
    *,
    retained_live: bool,
    produced_live: bool,
) -> np.ndarray[Any, Any]:
    """One object cell per row: the retained cells where the gate left a row, the produced cells
    (in their supplied order) at `positions`. Cells are copied by reference, never converted, so
    no cell passes through a pandas or Arrow inference. A side with no surviving value adds none."""
    cells = np.full(n_rows, None, dtype=object)
    if current is not None and retained_live:
        cells[~selected] = current.to_numpy(dtype=object)[~selected]
    if produced_live:
        cells[positions] = produced.to_numpy(dtype=object)
    return cells


def _installed(
    merged: pa.Array | pa.ChunkedArray,
    sides: list[_Side],
    cells: Callable[[], np.ndarray[Any, Any]],
) -> GatedWrite:
    """The one exit: the merged Arrow column as the pandas array and, when nested, the proof.

    A dictionary type anywhere in the column is refused, so no dictionary can carry a masked
    value out. A flat column converts as it always did. A nested column keeps the whole proven
    array and chooses its frame form without converting it through pandas, which would send every
    child of a list through nullable integer to float: a live exact extension claim for this very
    type is honored; a live Arrow-backed side that the merge widened takes the merge as an Arrow
    array; any other column holds the `cells()` as they are."""
    if any(pa.types.is_dictionary(node) for node in type_nodes(merged.type)):
        raise ValueError()
    if not _is_nested(merged.type):
        return GatedWrite(_flat_frame(merged, sides), None)
    proof = merged if isinstance(merged, pa.ChunkedArray) else pa.chunked_array([merged])
    live = [side for side in sides if side.live]
    if _claimed(live, merged.type) is not None:
        frame = _flat_frame(merged, live)
    elif any(isinstance(side.dtype, pd.ArrowDtype) for side in live):
        frame = pd.arrays.ArrowExtensionArray(proof)
    else:
        frame = cells()
    return GatedWrite(frame, proof)


def _is_bytes_like(arrow_type: pa.DataType) -> bool:
    return (
        is_text(arrow_type)
        or pa.types.is_binary(arrow_type)
        or pa.types.is_large_binary(arrow_type)
    )


def _scatter(
    source: pa.ChunkedArray,
    selected: np.ndarray[Any, Any],
    positions: np.ndarray[Any, Any],
    new: pa.Array | pa.ChunkedArray,
    target: pa.DataType,
) -> pa.Array | pa.ChunkedArray:
    """`source` with the `selected` rows replaced by `new` (in `positions` order), as `target`.

    `source` is the whole current column, or all nulls where the retained side holds no value.
    Two source chunks are never joined."""
    if _is_bytes_like(target):
        # Width-aware: the replaced rows may push the text past 32-bit offsets.
        in_row_order = (
            new
            if bool(np.all(np.diff(positions) > 0))
            else new.take(pa.array(np.argsort(positions, kind="stable")))
        )
        return scatter_text(source.cast(target), pa.array(selected), in_row_order)
    pieces = array_chunks(new)
    new_one = pa.concat_arrays(pieces) if pieces else pa.array([], target)
    rank = np.empty(len(selected), dtype=np.int64)
    rank[positions] = np.arange(len(positions))
    parts: list[pa.Array] = []
    first = 0
    for chunk in array_chunks(source):
        mask = selected[first : first + len(chunk)]
        # Filter before the cast: an old value in a selected row is never cast.
        kept = _exact(chunk.filter(pa.array(~mask)), target)
        hit = np.flatnonzero(mask)
        added = new_one.take(pa.array(rank[first + hit]))
        order = np.empty(len(chunk), dtype=np.int64)
        order[~mask] = np.arange(len(kept))
        order[mask] = len(kept) + np.arange(len(hit))
        parts.append(pa.concat_arrays([kept, added]).take(pa.array(order)))
        first += len(chunk)
    return pa.chunked_array(parts, type=target)


def _candidates(
    current: tuple[pa.ChunkedArray, pa.DataType] | None,
    produced: pa.DataType,
    retained_kinds: frozenset[str],
    produced_kinds: frozenset[str],
) -> tuple[pa.DataType, ...]:
    if current is None or (produced_kinds and not retained_kinds):
        return (produced,)
    kept = current[0].type
    if not produced_kinds:
        return (produced,) if pa.types.is_null(kept) else (kept,)
    return _targets(kept, produced)


def gated_write(
    current: pd.Series | None,
    produced: pd.Series,
    positions: np.ndarray[Any, Any],
    n_rows: int,
    *,
    table: str,
    column: str,
    strategy: str,
) -> GatedWrite:
    """The column to install after a gated write (and its proof, when nested), or a coded refusal.

    `current` is the column before the write (None when the handler creates it), `produced` the
    handler's values for the selected `positions`. Retained rows keep their values and order.
    """
    produced_kinds = kind_of_values(produced)
    selected = np.zeros(n_rows, dtype=bool)
    selected[positions] = True
    retained_kinds: frozenset[str] = frozenset()
    if current is not None:
        retained_kinds = kind_of_values(current, rows=~selected)
    if len(produced_kinds) > 1 or len(retained_kinds) > 1:
        raise _refusal(table, column, strategy, _label(retained_kinds), _label(produced_kinds))
    if retained_kinds and produced_kinds and not _may_share(retained_kinds, produced_kinds):
        raise _refusal(table, column, strategy, _label(retained_kinds), _label(produced_kinds))
    result = None
    try:
        side = _plain(current) if current is not None else None
        new, produced_before = _plain(produced)
        source = side[0] if side is not None and retained_kinds else None
        for target in _candidates(side, new.type, retained_kinds, produced_kinds):
            try:
                result = _scatter(
                    source
                    if source is not None
                    else pa.chunked_array([pa.nulls(n_rows, target)], type=target),
                    selected,
                    positions,
                    pa.nulls(len(positions), target) if not produced_kinds else _exact(new, target),
                    target,
                )
            except MemoryError:
                raise
            except _CONVERSION_ERRORS:
                continue
            sides = [_Side(produced.dtype, produced_before, bool(produced_kinds))]
            if current is not None and side is not None:
                sides.insert(0, _Side(current.dtype, side[1], bool(retained_kinds)))
            result = _installed(
                result,
                sides,
                lambda: _object_cells(
                    n_rows,
                    current,
                    produced,
                    selected,
                    positions,
                    retained_live=bool(retained_kinds),
                    produced_live=bool(produced_kinds),
                ),
            )
            break
    except MemoryError:
        raise
    except _CONVERSION_ERRORS:
        result = None
    # Raised outside the handler, so no chained exception quotes a cell.
    if result is None:
        raise _refusal(table, column, strategy, _label(retained_kinds), _label(produced_kinds))
    return result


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

    The same build as `gated_write`, for a caller that wants only the frame array."""
    return gated_write(
        current,
        produced,
        positions,
        n_rows,
        table=table,
        column=column,
        strategy=strategy,
    ).frame


def require_same_rows(
    before: pd.Index, after: pd.DataFrame, *, column: str, strategy: str, table: str = ""
) -> None:
    """Raise `handler_row_count_changed` unless `after` has exactly `before`'s index, in order.

    The message carries the table, column, strategy and the two counts; never a value or label.
    """
    if after.index is before or after.index.equals(before):
        return
    where = f"table {name_repr(table)} " if table else ""
    detail = (
        f"returned {len(after)} rows for {len(before)} given"
        if len(after) != len(before)
        else f"kept {len(before)} rows but changed their index labels or order"
    )
    raise ExecutionError(
        code=reasons.runtime.HANDLER_ROW_COUNT_CHANGED,
        message=f"the {strategy!r} handler on {where}column {name_repr(column)} {detail}.",
    )
