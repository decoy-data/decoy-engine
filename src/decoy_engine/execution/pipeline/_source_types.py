"""The one output assembler: a masked pandas frame becomes an output table here and nowhere else.

Columns no strategy changed are written from the source Arrow column as stored, so pandas never
changes their type on any route (UF-DOMAIN S1, plan 2026-11-22-uf-domain.md).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any

import pandas as pd
import pyarrow as pa
from pandas.api.types import is_object_dtype

from decoy_engine import reasons
from decoy_engine._arrow_types import TextWidthState, is_text
from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._exact_int_sources import project_legacy
from decoy_engine.execution._row_errors import StrategyOf, repair_all_missing_types
from decoy_engine.execution.work_order.exact_outputs import ExactColumn, ProvenType
from decoy_engine.fileaccess import classified_failure
from decoy_engine.internal.exact_values import inexact_object_cells, typed_cells
from decoy_engine.internal.pandas_compat import arrow_to_frame, raise_if_resource
from decoy_engine.safe_output import attach_output_metadata, output_schema


def _with_source_types(
    table: pa.Table,
    schema: pa.Schema | None,
    names: Collection[str],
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


def _vacated_strategies(
    vacated: Collection[str], nodes: Iterable[Any], restored: Collection[str]
) -> dict[str, StrategyOf]:
    """The strategy and config of each vacated column the source-type restore leaves alone: the
    pandas route's selection for `repair_all_missing_types`."""
    return {
        column: (node.strategy, getattr(node.plan_slice, "provider_config", ()))
        for node in nodes
        for column in node.columns
        if column in vacated and column not in restored
    }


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


_UNCONVERTIBLE = (pa.ArrowException, ValueError, OverflowError)


def _masked_output_not_convertible(column: str | None) -> ExecutionError:
    """Refusal: the masked frame cannot become one Arrow type per column. Names at most the
    column, never a value."""
    return ExecutionError(
        code=reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE,
        message=reasons.get("runtime", reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE).summary,
        column=column,
    )


def _first_unconvertible_column(frame: pd.DataFrame) -> str | None:
    """The first column of `frame` that does not become an Arrow array alone, or None. A
    recognized conversion failure counts as that column failing and its text is dropped."""
    for position, name in enumerate(frame.columns):
        try:
            pa.Array.from_pandas(frame.iloc[:, position])
        except _UNCONVERTIBLE as exc:
            caught = exc
        else:
            continue
        raise_if_resource(caught)
        return str(name)
    return None


def _first_inexact_object_column(frame: pd.DataFrame) -> str | None:
    """The first object column whose numbers no one Arrow type keeps exactly, or None.

    The decision is the exact-values leaf's, made on the original cells before Arrow infers a type,
    so a refusal never depends on which release of Arrow rejects the mixture."""
    for position, name in enumerate(frame.columns):
        column = frame.iloc[:, position]
        if is_object_dtype(column.dtype) and inexact_object_cells(column.to_numpy(dtype=object)):
            return str(name)
    return None


def _converted(frame: pd.DataFrame, convert: Callable[[], pa.Table]) -> pa.Table:
    """The result of `convert`, the assembler's one pandas-to-Arrow conversion of `frame`.

    The call itself stays in the assembler, where the one-path sentry allows it. An object column
    that holds integers no single Arrow type keeps exactly (an integer a float cannot hold beside
    a float, or integers outside both int64 and uint64 together) is refused before `convert`.

    A column Arrow cannot hold (a string beside an integer) raises the coded refusal after the
    handler has closed, so the error carries no Arrow text, which quotes the value. A memory or
    resource failure is raised value-free, as `arrow_to_frame` does."""
    inexact = _first_inexact_object_column(frame)
    if inexact is not None:
        raise _masked_output_not_convertible(inexact)
    try:
        return convert()
    except _UNCONVERTIBLE as exc:
        caught = exc
    raise_if_resource(caught)
    raise _masked_output_not_convertible(_first_unconvertible_column(frame))


def _proven_column(frame: pd.DataFrame, name: str, proven: ProvenType) -> ExactColumn:
    """The final frame's cells of `name`, built at the type a gated write proved.

    The frame holds the values (a later node may have changed any cell); the proof holds only the
    type, under the assembler's own `output_schema` policy so no child field metadata rides along.
    A current Arrow column of exactly that type is taken as it is, with no scan. Any other Arrow
    column is read from its Arrow scalars and an object column from its own cells, and every cell
    is checked against the type before Arrow builds it. A cell the type cannot hold raises the
    coded refusal after the handler has closed, so it carries no cell, cause or context."""
    field = output_schema(pa.schema([proven.field])).field(0)
    column = frame[name]
    if not isinstance(column, pd.Series):
        raise _masked_output_not_convertible(name)
    try:
        if isinstance(column.dtype, pd.ArrowDtype):
            current = column.array.__arrow_array__()
            if current.type.equals(field.type, check_metadata=True):
                return ExactColumn(field, current)
            cells = current.to_pylist()
        else:
            cells = column.to_numpy(dtype=object)
        return ExactColumn(field, typed_cells(cells, field.type, nullable=field.nullable))
    except _UNCONVERTIBLE as exc:
        caught = exc
    raise_if_resource(caught)
    raise _masked_output_not_convertible(name)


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


def _half_rows(half: str, got: int, want: int) -> ExecutionError:
    """Refusal: one half of a mixed table came back with another row count. Names the half and
    the counts, never a value."""
    return ExecutionError(
        code=reasons.runtime.HANDLER_ROW_COUNT_CHANGED,
        message=f"the {half} half returned {got} rows for {want} given.",
    )


def empty_frame_for(source: pa.Table) -> pd.DataFrame:
    """A zero-column frame on the index `source.to_pandas()` would give, so the assembler's own
    row and index checks run unchanged when no pandas frame exists (a mixed table)."""
    return pd.DataFrame(index=_expected_index(source, _stored_index_names(source)))


def table_from_pandas_keeping_source_types(
    frame: pd.DataFrame,
    source: pa.Table | None,
    untouched: Collection[str],
    keep_types: Collection[str] = (),
    arrow_columns: Mapping[str, ExactColumn | ProvenType] | None = None,
    kept_index: pd.Index | None = None,
    python_half: pa.Table | None = None,
    legacy_columns: Collection[str] = (),
    vacated_columns: Collection[str] = (),
    vacated_nodes: Iterable[Any] = (),
    plan: Any = None,
    table: str | None = None,
) -> pa.Table:
    """The one place a masked pandas frame becomes an output table.

    The output has the source's row count and column order. Each `untouched` column (the columns
    no strategy changed, `_chunked_carry.untouched_columns`) is the source column as stored, so
    pandas never gets to change its type (decimal precision, nullable ints, `large_string`,
    nested types). Each `arrow_columns` entry (`ExactOutputs.take_arrow_columns`) is that exact
    array under the source field's type, with no field metadata; an entry whose type carries
    child field metadata falls back to the frame. A proved column a node created (a gated nested
    write with no source field) is taken the same way, at the position the frame holds it. A
    `ProvenType` entry (a later node read the proven column) holds the type alone: the column is
    rebuilt from the final frame's cells under that type (`_proven_column`). Every
    other column comes from the frame through `from_pandas`, as a masked column always did;
    `keep_types` names the date columns whose source type is restored after that conversion.

    The frame must still be the source's rows: same count and an index still in source order (no row
    dropped or reordered since the source was read), and its remaining columns in source order. A
    mismatch raises `ExecutionError` before any output exists; the message carries counts only.
    With `kept_index` (the stored index `positional_frame` set aside), the frame is a masking frame:
    its index must still be `RangeIndex(len(kept_index))`, so a dropped or reordered row takes the
    same error path, and it then takes the kept labels as they are, with no sort or alignment.
    With `source=None` there is nothing to keep, and the whole frame converts.

    `python_half` is the Python half of a mixed table (PER-COLUMN-ROUTING): its columns are taken
    as they are, like `arrow_columns`. A source column is then taken from `arrow_columns`, else
    from the source when it is in `untouched`, else from `python_half`, and a source column no
    one supplies raises `OUTPUT_ASSEMBLY_COLUMNS_MISMATCH`. A column in both `arrow_columns` and
    `python_half` raises the same code. A `python_half` column the source does not hold (a created
    column) goes after every source column, in `python_half` order, where the oracle puts it.

    `vacated_columns` are the columns whose failed cells the drain made missing
    (`drain_row_errors`). None is reloaded from the source as an untouched column, and an Arrow
    null a vacated column converts to keeps its type where `keep_types` restores it (a date
    column) or where its node's handler declares an output type (`vacated_nodes`, repaired only
    when every cell is missing, by `repair_all_missing_types`); every other all-missing column
    stays null, as it always did.

    `plan` and `table` name the table whose address groups keep a role (`kept_columns_of`). Each
    kept role is delivered as the source stored it, with its exact Arrow type: the text-width narrowing below is for ordinary
    carried text and never touches them."""
    if source is None:
        return _converted(frame, lambda: pa.Table.from_pandas(frame, preserve_index=False))
    kept_columns = kept_columns_of(plan, table) if plan is not None and table is not None else ()
    if vacated_columns:
        untouched = [c for c in untouched if c not in vacated_columns]
    # A kept type for a column the frame no longer holds is dropped, as a proof for one is.
    live: dict[str, ExactColumn | ProvenType] = {
        name: entry
        for name, entry in (arrow_columns or {}).items()
        if isinstance(entry, ExactColumn) or name in frame.columns
    }
    n_rows = source.num_rows
    for entry in live.values():
        rows = len(entry.array) if isinstance(entry, ExactColumn) else frame.shape[0]
        if rows != n_rows:
            if python_half is not None:
                raise _half_rows("native", rows, n_rows)
            raise _rows_changed(f"An exact column has {rows} rows and the source has {n_rows}.")
    # `from_arrays` keeps child field metadata of an array whose type equals the schema type, and
    # a cast to the scrubbed type corrupts some nested types, so such a column takes the frame path.
    # A kept type has no array: it is built under the scrubbed field below.
    live = {
        name: entry
        for name, entry in live.items()
        if isinstance(entry, ProvenType)
        or output_schema(pa.schema([entry.field]))
        .field(0)
        .type.equals(entry.array.type, check_metadata=True)
    }
    created: list[str] = []
    python_names = set(python_half.column_names) if python_half is not None else set()
    if python_half is not None:
        both = [c for c in python_half.column_names if c in live]
        if both:
            raise _columns_mismatch(f"{len(both)} column(s) came from both halves.")
        if python_half.num_rows != n_rows:
            raise _half_rows("python", python_half.num_rows, n_rows)
        for name in python_half.column_names:
            # The oracle's result type, not the source type: a hash of a binary column is a string.
            live[name] = ExactColumn(
                pa.field(name, python_half.schema.field(name).type), python_half.column(name)
            )
            if name not in source.schema.names:
                created.append(name)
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
    frame = project_legacy(frame, legacy_columns)
    dropped = {c for c in stored_index if c not in untouched and c not in live}
    names = [c for c in source.schema.names if c not in dropped]
    source_names = set(names)
    # A proved column a node created has no source field. It stays where the frame holds it, so
    # the one the frame lost is dropped, and no other column is taken from outside the source.
    proved_created = {
        c for c in live if c not in source_names and c in frame.columns and c not in python_names
    }
    given = {
        c: _proven_column(frame, c, entry) if isinstance(entry, ProvenType) else entry
        for c, entry in live.items()
        if c in source_names or c in proved_created or c in python_names
    }
    exact = {c for c in names if c in given and c not in python_names} | proved_created
    carried = {c for c in names if c in untouched or c in given} | proved_created
    # Source columns keep the source's order. A column the frame holds and the source does not
    # (a created target) sits where the frame put it.
    in_frame = [c for c in names if c in frame.columns]
    if [c for c in frame.columns if c in source_names] != in_frame or any(
        c not in frame.columns and c not in carried for c in names
    ):
        raise _columns_mismatch(
            f"The frame has {frame.shape[1]} columns and the source has {len(names)}.",
        )
    order = [*frame.columns, *created]
    previous: str | None = None
    for name in names:
        if name in frame.columns:
            previous = name
            continue
        order.insert(0 if previous is None else order.index(previous) + 1, name)
        previous = name
    from_frame = [c for c in frame.columns if c not in carried]
    part = frame[from_frame]
    built = _converted(part, lambda: pa.Table.from_pandas(part, preserve_index=False))
    built = _with_source_types(built, source.schema, keep_types)
    built = repair_all_missing_types(
        built, _vacated_strategies(vacated_columns, vacated_nodes, keep_types), source.schema
    )
    fields: list[pa.Field] = []
    columns: list[pa.Array | pa.ChunkedArray] = []
    for name in order:
        if name in python_names:
            columns.append(given[name].array)
            fields.append(given[name].field)
        elif name in carried:
            if name in given:
                column, field = given[name].array, given[name].field
            else:
                column, field = source.column(name), source.schema.field(name)
            if is_text(field.type) and name not in kept_columns:
                # O3: text leaves as `string` while it fits 32-bit offsets.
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
        carried=carried - exact,
        carried_meta=hints,
        hinted=exact,
    )
    return pa.Table.from_arrays(columns, schema=schema)


def kept_columns_of(plan: Any, table: str) -> frozenset[str]:
    """The columns of `table` that an admitted address group keeps, from the compiled seeds."""
    from decoy_engine.generation.composite import admitted_kept_roles

    kept: set[str] = set()
    for name, seeds in plan.seed_envelope.per_table:
        if name != table:
            continue
        strategies = {column: seed.strategy for column, seed in seeds.per_column}
        for _column, seed in seeds.per_column:
            kept |= set(admitted_kept_roles(seed.provider, seed.provider_config, strategies))
    return frozenset(kept)


__all__ = ["empty_frame_for", "kept_columns_of", "table_from_pandas_keeping_source_types"]
