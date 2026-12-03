"""The one output assembler: a masked pandas frame becomes an output table here and nowhere else.

Columns no strategy changed are written from the source Arrow column as stored, so pandas never
changes their type on any route (UF-DOMAIN S1, plan 2026-11-22-uf-domain.md).
"""

from __future__ import annotations

from collections.abc import Collection, Hashable, Mapping
from typing import Any

import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import TextWidthState, is_text
from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine._field_names import repeated_names
from decoy_engine._pandas_meta._columns import arrow_columns
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.fileaccess import classified_failure
from decoy_engine.internal.pandas_compat import arrow_to_frame
from decoy_engine.safe_output import attach_output_metadata


def _with_source_types(
    table: pa.Table, schema: pa.Schema | None, names: Collection[str]
) -> pa.Table:
    """Give each named column its source Arrow type back where pandas lost it.

    A date strategy hands pandas ``datetime.date`` cells, which Arrow reads as ``date32`` (so a
    ``date64`` source changes type) and, for an all-null chunk, as ``null`` (so chunk schemas
    differ). Only those two losses are repaired; any other type difference is left as it is.
    """
    if schema is None:
        return table
    for name in names:
        if name not in table.column_names or name not in schema.names:
            continue
        want = schema.field(name).type
        have = table.schema.field(name).type
        if have != want and (
            pa.types.is_null(have) or (pa.types.is_date64(want) and have == pa.date32())
        ):
            position = table.schema.get_field_index(name)
            table = table.set_column(position, name, table.column(position).cast(want))
    return table


def _stored_index_names(source: pa.Table) -> list[str]:
    """The source columns its pandas metadata stores as the frame index. A name the schema does
    not hold (stale metadata) is not one."""
    listed = (source.schema.pandas_metadata or {}).get("index_columns", [])
    return [
        c
        for c in dict.fromkeys(x for x in listed if isinstance(x, str))
        if c in source.schema.names
    ]


def _expected_index(source: pa.Table, stored: list[str]) -> pd.Index:
    """The index `to_pandas()` gives this source: the values of its stored index columns, else
    the range its own pandas metadata describes (any start and step, so `df.iloc[::2]` and
    `df.iloc[::-1]` sources hold), else `0..n`."""
    if stored:
        values = arrow_to_frame(
            source.select(stored).replace_schema_metadata(None),
            on_unrepresentable=source_column_unrepresentable(),
        )
        return pd.MultiIndex.from_frame(values) if len(stored) > 1 else pd.Index(values[stored[0]])
    for entry in (source.schema.pandas_metadata or {}).get("index_columns", []):
        if isinstance(entry, dict) and entry.get("kind") == "range":
            try:
                found = pd.RangeIndex(int(entry["start"]), int(entry["stop"]), int(entry["step"]))
            except (KeyError, TypeError, ValueError):
                break
            if len(found) == source.num_rows:
                return found
            break
    return pd.RangeIndex(source.num_rows)


def _hint_part(empty: pa.Table) -> pd.DataFrame | None:
    """The zero-row pandas frame for `empty`, or None when pandas cannot hold it (no hint)."""
    try:
        return arrow_to_frame(empty, on_unrepresentable=source_column_unrepresentable())
    except ExecutionError as exc:
        # A column pandas cannot hold only costs the hint; any other coded failure propagates.
        if exc.code != reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE:
            raise
        return None
    except (TypeError, ValueError, NotImplementedError, pa.ArrowException) as exc:
        # Pandas raises these raw for shapes it does not classify (list-valued dictionary
        # labels). `pa.ArrowMemoryError` is also an `ArrowException`, and a scrubbed memory
        # failure can arrive as a bare one, so the one memory classifier decides first.
        failure = classified_failure(exc)
        if failure is None:
            return None
        original = exc
    # Raised outside the handler so the value-free twin carries no context from the original; a
    # type that cannot be rebuilt keeps the original object, as `arrow_to_frame` does.
    if failure.fresh is not None:
        raise failure.fresh from None
    raise original


def _carried_hint_frame(
    frame: pd.DataFrame, source: pa.Table, held: list[str], unread: list[str]
) -> pd.DataFrame:
    """A zero-row frame holding every carried column, for the assembler to convert the way the
    oracle does. A column the frame holds gives its own dtype; a carried column nothing reads is
    converted at zero rows only (never a cell), under the source's own pandas metadata, so
    `string[pyarrow]` and `Int64` read as the oracle's do. A column pandas cannot hold at zero
    rows loses only its own hint, never another column's."""
    shown = frame[held].iloc[:0].reset_index(drop=True)
    if not unread:
        return shown
    empty = source.select(unread).slice(0, 0)
    grouped = _hint_part(empty)
    idle: list[pd.DataFrame] = []
    if grouped is not None:
        idle.append(grouped)
    else:
        # Retried here, outside the failed attempt's handler, so no error carries it as context.
        for name in unread:
            single = _hint_part(empty.select([name]))
            if single is not None:
                idle.append(single)
    return pd.concat([shown, *(part.reset_index(drop=True) for part in idle)], axis=1)


def _rows_changed(detail: str) -> ExecutionError:
    """Refusal: the frame is no longer the source's rows. Counts only, never a name or value."""
    summary = reasons.get("runtime", reasons.runtime.OUTPUT_ASSEMBLY_ROWS_CHANGED).summary
    return ExecutionError(
        code=reasons.runtime.OUTPUT_ASSEMBLY_ROWS_CHANGED, message=f"{summary} {detail}"
    )


def _columns_mismatch(detail: str) -> ExecutionError:
    """Refusal: the frame's columns are not the source's, in order. Counts only."""
    summary = reasons.get("runtime", reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH).summary
    return ExecutionError(
        code=reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH, message=f"{summary} {detail}"
    )


def _display_labels(source: pa.Table) -> list[Any] | None:
    """The pandas labels `to_pandas()` gives the source's columns, one per physical field in
    source order (a stored index field is not a column). None when the source has no pandas
    metadata (the labels are the field names) or pandas cannot hold the zero-row frame."""
    if source.schema.pandas_metadata is None:
        return None
    shown = _hint_part(source.slice(0, 0))
    if shown is None or shown.shape[1] != len(arrow_columns(source.schema)):
        return None
    return list(shown.columns)


def _field_of_label(source: pa.Table) -> dict[Any, str]:
    """`{pandas label: physical field name}` for the source's columns, by position. Empty when
    the source gives no labels (they are the field names)."""
    shown = _display_labels(source)
    return {} if shown is None else dict(zip(shown, arrow_columns(source.schema), strict=True))


def source_labels(source: pa.Table) -> list[Any]:
    """The source's columns as pandas names them (the namespace a plan, a profile and every
    strategy use), in source order. A caller that asks for a table's untouched columns passes
    these, never the field names."""
    shown = _display_labels(source)
    return list(arrow_columns(source.schema)) if shown is None else shown


def frame_field_names(frame: pd.DataFrame, source: pa.Table) -> list[Any]:
    """Each frame column's physical Arrow field name, by position in the source.

    A pandas label need not be the field name: an integer or tuple label, or a metadata name that
    differs from the field, comes back from `to_pandas()` as that label. The source's own
    conversion gives the label at each field position, so a label maps to the field at its
    position and never to another field that shares its text. A frame column that is no source
    label (a created target) keeps its label."""
    by_label = _field_of_label(source)
    return [by_label.get(c, c) for c in frame.columns]


def table_from_pandas_keeping_source_types(
    frame: pd.DataFrame,
    source: pa.Table | None,
    untouched: Collection[Hashable],
    keep_types: Collection[str] = (),
    arrow_columns: Mapping[str, pa.Array | pa.ChunkedArray] | None = None,
    kept_index: pd.Index | None = None,
) -> pa.Table:
    """The one place a masked pandas frame becomes an output table.

    The output has the source's row count and column order. Each `untouched` column (the columns
    no strategy changed, `_chunked_carry.untouched_columns`) is the source column as stored, so
    pandas never gets to change its type (decimal precision, nullable ints, `large_string`,
    nested types). Each `arrow_columns` entry is that array as given. Every other column comes
    from the frame through `from_pandas`, as a masked column always did; `keep_types` names the
    date columns whose source type is restored after that conversion.

    `untouched` names frame columns by their pandas label, as the plan does; each is matched to its
    source field by position (`frame_field_names`). `keep_types` and `arrow_columns` name fields.

    The frame must still be the source's rows: same count and an index still in source order (no row
    dropped or reordered since the source was read), and its remaining columns in source order. A
    mismatch raises `ExecutionError` before any output exists; the message carries counts only.
    With `kept_index` (the stored index `positional_frame` set aside), the frame is a masking frame:
    its index must still be `RangeIndex(len(kept_index))`, so a dropped or reordered row takes the
    same error path, and it then takes the kept labels as they are, with no sort or alignment.
    With `source=None` there is nothing to keep, and the whole frame converts."""
    if source is None:
        return pa.Table.from_pandas(frame, preserve_index=False)
    given = dict(arrow_columns or {})
    n_rows = source.num_rows
    # A source that stores its pandas index as a column reads back with that column as the frame
    # index, so the frame no longer holds it. The output drops it, unless a rule left it untouched
    # (a configured passthrough column is never dropped).
    stored_index = _stored_index_names(source)
    if kept_index is not None:
        if frame.shape[0] != len(kept_index) or not frame.index.equals(
            pd.RangeIndex(len(kept_index))
        ):
            raise _rows_changed(
                f"The frame no longer holds the source rows in order ({n_rows} rows).",
            )
        frame = frame.copy(deep=False)
        frame.index = kept_index
    if frame.shape[0] != n_rows:
        raise _rows_changed(
            f"The frame has {frame.shape[0]} rows and the source has {n_rows}.",
        )
    if not frame.index.equals(_expected_index(source, stored_index)):
        raise _rows_changed(
            f"The frame index no longer matches the source row order ({n_rows} rows).",
        )
    # `untouched` and the plan name columns in the frame's label namespace (what the profiler and
    # every strategy read), so the set is mapped to fields here, once, by position. A name is
    # never compared across the two namespaces.
    by_label = _field_of_label(source)
    # A name that is no label but is the field of a differently-labelled column is a field-space
    # name from a caller that skipped the label space: refuse, or it would carry the source column
    # over a rule that changed it. A stored-index field is neither a label nor such a field.
    as_fields = set(by_label.values())
    stray = [c for c in untouched if c not in by_label and c in as_fields]
    if stray:
        raise _columns_mismatch(
            f"{len(stray)} untouched names are source fields, not frame labels "
            f"({frame.shape[1]} columns).",
        )
    untouched = {by_label.get(c, c) for c in untouched}
    fields_of_frame = [by_label.get(c, c) for c in frame.columns]
    frame = frame.copy(deep=False)
    frame.columns = pd.Index(fields_of_frame, dtype=object, tupleize_cols=False)
    if repeated_names(source.schema.names):
        # A field named twice cannot be told apart by name; counts only, never a name.
        raise _columns_mismatch(
            f"The source repeats a column name ({len(source.schema.names)} columns).",
        )
    dropped = {c for c in stored_index if c not in untouched and c not in given}
    names = [c for c in source.schema.names if c not in dropped]
    source_names = set(names)
    carried = {c for c in names if c in untouched or c in given}
    # Source columns keep the source's order. A column the frame holds and the source does not
    # (a created target) sits where the frame put it.
    in_frame = [c for c in names if c in frame.columns]
    if [c for c in frame.columns if c in source_names] != in_frame or any(
        c not in frame.columns and c not in carried for c in names
    ):
        raise _columns_mismatch(
            f"The frame has {frame.shape[1]} columns and the source has {len(names)}.",
        )
    order = list(frame.columns)
    previous: str | None = None
    for name in names:
        if name in frame.columns:
            previous = name
            continue
        order.insert(0 if previous is None else order.index(previous) + 1, name)
        previous = name
    from_frame = [c for c in frame.columns if c not in carried]
    built = pa.Table.from_pandas(frame[from_frame], preserve_index=False)
    built = _with_source_types(built, source.schema, keep_types)
    fields: list[pa.Field] = []
    columns: list[pa.Array | pa.ChunkedArray] = []
    for name in order:
        if name in given:
            columns.append(given[name])
            fields.append(pa.field(name, given[name].type))
        elif name in carried:
            column = source.column(name)
            field = source.schema.field(name)
            if is_text(field.type):
                # O3: carried text leaves as `string` while it fits 32-bit offsets.
                column = TextWidthState().observe_column(column)
                field = field.with_type(column.type)
            columns.append(column)
            fields.append(field)
        else:
            columns.append(built.column(name))
            fields.append(built.schema.field(name))
    # Row count comes from the source: from_pandas of a zero-column frame has zero rows.
    # A carried column's pandas dtype hint (`Int64`, `string`) is the one its frame column has;
    # a zero-row conversion reads it without copying any cell.
    held = [c for c in names if c in carried and c in frame.columns]
    unread = [c for c in names if c in carried and c not in frame.columns]
    hints = pa.Table.from_pandas(
        _carried_hint_frame(frame, source, held, unread), preserve_index=False
    ).schema.metadata
    schema = attach_output_metadata(
        pa.schema(fields),
        built.schema.metadata,
        carried=carried,
        carried_meta=hints,
    )
    return pa.Table.from_arrays(columns, schema=schema)


__all__ = ["table_from_pandas_keeping_source_types"]
