"""PyArrow adapter: Parquet and Arrow IPC reads and writes over policy capabilities."""

from __future__ import annotations

import functools
import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, NamedTuple, TypeVar

import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.dataset as pads
import pyarrow.ipc
import pyarrow.parquet as pq

from decoy_engine._field_names import repeated_names
from decoy_engine._pandas_meta import stored_attrs
from decoy_engine.errors import ParquetFixedListNullError
from decoy_engine.fileaccess._errors import guarded, guarded_iter, guarded_with_parser_errors
from decoy_engine.fileaccess._types import FileHandle, StageDir, WritableDir
from decoy_engine.safe_output import output_schema, output_table

_T = TypeVar("_T")


def _strict(handle: FileHandle) -> bool:
    return bool(getattr(handle, "strict", True))


# Custom metadata on the empty batch `ipc_write_exact` puts between chunks; no staged chunk has any.
_SEPARATOR = {b"decoy.isolated.separator": b"1"}


def ipc_write_exact(writer: _FileBacked, table: pa.Table) -> None:
    """Write `table` to an IPC stream so every chunk's dictionaries reach it bit for bit."""
    # The writer skips a dictionary equal to the last one sent, and Arrow equality takes -0.0
    # for +0.0; an empty-dictionary separator makes every chunk send its own.
    empty = [pa.nulls(0, field.type) for field in table.schema]
    separator = pa.RecordBatch.from_arrays(empty, schema=table.schema)
    for index, batch in enumerate(table.to_batches()):
        if index:
            writer.write_batch(separator, custom_metadata=_SEPARATOR)
        writer.write_batch(batch)


def _stream_chunks(reader: pa.ipc.RecordBatchStreamReader) -> list[pa.RecordBatch]:
    chunks: list[pa.RecordBatch] = []
    while True:
        try:
            item = reader.read_next_batch_with_custom_metadata()
        except StopIteration:
            return chunks
        meta = item.custom_metadata
        if meta is None or dict(meta) != _SEPARATOR:
            chunks.append(item.batch)


def ipc_read_path(handle: FileHandle) -> pa.Table:
    """Read a staged IPC stream; the returned Arrow buffers retain the mapped private file."""
    with guarded("isolated.sources", True, pa.memory_map, handle.library_path(), "r") as source:
        reader = guarded("isolated.sources", True, pa.ipc.open_stream, source)
        chunks = guarded("isolated.sources", True, _stream_chunks, reader)
        return pa.Table.from_batches(chunks, schema=reader.schema)


class CsvTextColumns(NamedTuple):
    """What every piece of one CSV read is parsed with."""

    names: list[str]
    convert_options: Any


def csv_text_columns(
    names: list[str], null_values: tuple[str, ...], include: list[str] | None
) -> CsvTextColumns:
    """Every column of `names` is read as text; `include` projects and sets the order."""
    options = pacsv.ConvertOptions(
        column_types={name: pa.string() for name in names},
        null_values=list(null_values),
        strings_can_be_null=True,
        include_columns=include,
    )
    return CsvTextColumns(names, options)


def read_csv_text_piece(
    handle: FileHandle,
    *,
    delimiter: str,
    columns: CsvTextColumns,
    on_invalid_row: Callable[[Any], str],
    memory_pool: pa.MemoryPool | None,
) -> pa.Table:
    """Parse the CSV bytes a handle holds in memory, in one block on the calling thread. The
    two parser errors pass a strict policy, because the caller replaces them."""
    source = handle.library_path()
    # One block larger than the input: the library never meets a boundary inside a record.
    block_size = handle.stat().st_size + 1
    return guarded_with_parser_errors(
        handle.display,
        _strict(handle),
        (pa.ArrowInvalid, pa.ArrowKeyError),
        pacsv.read_csv,
        source,
        read_options=pacsv.ReadOptions(
            use_threads=False, block_size=block_size, column_names=columns.names
        ),
        parse_options=pacsv.ParseOptions(
            delimiter=delimiter, newlines_in_values=True, invalid_row_handler=on_invalid_row
        ),
        convert_options=columns.convert_options,
        memory_pool=memory_pool,
    )


def read_table(handle: FileHandle, **kwargs: Any) -> pa.Table:
    # A source is one file, and its columns are the footer's. `pq.read_table` defaults to Hive
    # partitioning (pyarrow.parquet.read_table), which makes a column of a `key=value` folder.
    return guarded(
        handle.display,
        _strict(handle),
        pq.read_table,
        handle.library_path(),
        partitioning=None,
        **kwargs,
    )


_REPEATED_NAMES_REFUSAL = "the file has duplicate field names and cannot be read as a table"


def _footer_repeats_a_name(handle: FileHandle) -> bool:
    """True when the file's footer lists one top-level field name twice. False for any file that
    cannot be read at all, so the caller's own outcome is the one that surfaces.

    The names come from the dataset layer's physical schema, which never decodes the nested
    column paths a ParquetFile would, so a malformed nested name cannot raise here."""
    try:
        (fragment,) = pads.dataset(
            handle.library_path(), format="parquet", schema=pa.schema([])
        ).get_fragments()
        return bool(repeated_names(fragment.physical_schema.names))
    except (OSError, ValueError, pa.ArrowException):
        return False


def _read_unique_table(handle: FileHandle, columns: list[str] | None) -> pa.Table:
    """`pq.read_table`, except a file with a repeated field name is refused with a fixed text.

    `pq.read_table` runs first, so a missing or malformed file raises exactly what it raises on
    the installed Arrow. Arrow's own refusal of a repeated name differs between versions and can
    name the field, and Arrow 26 reads a projection that leaves the repeated name out. The
    footer is therefore asked after a failed read and after any projected read; an unreadable
    footer or a unique one leaves the original outcome as it is."""
    try:
        table = pq.read_table(
            handle.library_path(),
            partitioning=None,
            **({} if columns is None else {"columns": columns}),
        )
    except pa.ArrowException as exc:
        failure = exc
    else:
        if columns is not None and _footer_repeats_a_name(handle):
            raise pa.ArrowInvalid(_REPEATED_NAMES_REFUSAL)
        return table
    if _footer_repeats_a_name(handle):
        raise pa.ArrowInvalid(_REPEATED_NAMES_REFUSAL)
    raise failure


def read_unique_table(handle: FileHandle, columns: list[str] | None = None) -> pa.Table:
    """`read_table` that refuses a repeated field name; under a strict policy the refusal
    becomes the typed `FileAccessReadError` like any other library failure."""
    return guarded(handle.display, _strict(handle), _read_unique_table, handle, columns)


def read_memory_parquet(handle: FileHandle) -> pa.Table:
    """Read the Parquet bytes a handle holds in memory, on the calling thread (apache/arrow#54536).

    Not `read_table(handle)`: that gives Arrow a `BytesIO`, whose Python buffer a pool thread can
    still hold at interpreter exit. `read_parquet_bytes` copies into Arrow-owned memory first."""
    # Imported here: the `decoy_engine.io` package init imports this adapter back.
    from decoy_engine.io.parquet_memory import read_parquet_bytes

    return guarded(handle.display, _strict(handle), read_parquet_bytes, handle.read_all())


def _read_single_file(handle: FileHandle, read: Callable[[pa.NativeFile], _T]) -> _T:
    """Close the input even when Arrow retains its scanner or rejects a corrupt footer."""
    with guarded(
        handle.display, _strict(handle), pa.input_stream, handle.library_path(), compression=None
    ) as source:
        return guarded(handle.display, _strict(handle), read, source)


def read_staged_table(handle: FileHandle) -> pa.Table:
    try:
        return _read_single_file(handle, functools.partial(pq.read_table, partitioning=None))
    except FileNotFoundError:
        # The path-based dataset reader reported a missing staged table by path alone.
        pass
    raise FileNotFoundError(handle.library_path())


def parquet_file(handle: FileHandle, **kwargs: Any) -> pq.ParquetFile:
    return guarded(handle.display, _strict(handle), pq.ParquetFile, handle.library_path(), **kwargs)


def iter_batches(
    handle: FileHandle, parquet_file: pq.ParquetFile, **kwargs: Any
) -> Iterator[pa.RecordBatch]:
    """`ParquetFile.iter_batches`, each step guarded under a strict handle."""
    source = guarded(handle.display, _strict(handle), parquet_file.iter_batches, **kwargs)
    return guarded_iter(handle.display, _strict(handle), source)


def collect_batches(
    handle: FileHandle,
    parquet_file: pq.ParquetFile,
    collect: Callable[[Iterator[pa.RecordBatch]], _T],
    **kwargs: Any,
) -> _T:
    """`collect(parquet_file.iter_batches(**kwargs))` as one guarded call under a strict handle.

    The conversion `collect` does (Arrow to pandas) fails on a bad cell with the cell in its
    text, after every batch read cleanly, so the guard must span it as well as the reads."""

    def read() -> _T:
        return collect(parquet_file.iter_batches(**kwargs))

    return guarded(handle.display, _strict(handle), read)


def table_from_pandas(display: str, frame: pd.DataFrame) -> pa.Table:
    """`pa.Table.from_pandas(frame, preserve_index=False)`, guarded under a strict policy.

    Arrow's error for a cell it cannot convert names the cell, so a caller that profiles an
    object it does not own converts through here and never sees the library text."""
    return guarded(display, True, pa.Table.from_pandas, frame, preserve_index=False)


def parquet_table_to_pandas(
    table: pa.Table, convert: Callable[[pa.Table], pd.DataFrame]
) -> pd.DataFrame:
    """The frame `pd.read_parquet` returns for `table`: `convert(table)` (the caller's
    `Table.to_pandas()`, what pandas calls for the default dtype backend), then `attrs` from the
    `PANDAS_ATTRS` schema metadata.

    Pattern: pandas `io/parquet.py` `PyArrowImpl.read`. pyarrow 14 to 20 leave `attrs` to the
    caller, and the step is harmless where pyarrow already restores them. The caller passes the
    conversion so a column pandas cannot hold fails with the caller's own coded error."""
    frame = convert(table)
    metadata = table.schema.metadata
    if metadata and b"PANDAS_ATTRS" in metadata:
        # A widened record in the file is not a widening this read did; the conversion's own wins.
        stored = stored_attrs(json.loads(metadata[b"PANDAS_ATTRS"]))
        frame.attrs = {**frame.attrs, **stored}
    return frame


@contextmanager
def staged_parquet(fd: int) -> Iterator[pq.ParquetFile]:
    """A staged output file, opened from a descriptor the stage issued; closes it on exit."""
    fh = os.fdopen(fd, "rb")
    try:
        yield guarded("output", True, pq.ParquetFile, fh)
    finally:
        fh.close()


def iter_staged_batches(parquet_file: pq.ParquetFile, **kwargs: Any) -> Iterator[pa.RecordBatch]:
    """`ParquetFile.iter_batches` over a staged file: one row group at a time, each step guarded."""
    source = guarded("output", True, parquet_file.iter_batches, **kwargs)
    return guarded_iter("output", True, source)


def read_metadata(handle: FileHandle) -> pq.FileMetaData:
    return _read_single_file(handle, pq.read_metadata)


class _FileBacked:
    """A writer plus the file object it writes to; closing the writer closes both."""

    def __init__(self, writer: Any, fh: Any, display: str, strict: bool) -> None:
        self._writer = writer
        self._fh = fh
        self._display = display
        self._strict = strict

    def write_batch(self, batch: pa.RecordBatch, *args: Any, **kwargs: Any) -> None:
        guarded(self._display, self._strict, self._writer.write_batch, batch, *args, **kwargs)

    def write_table(self, table: pa.Table, *args: Any, **kwargs: Any) -> None:
        guarded(self._display, self._strict, self._writer.write_table, table, *args, **kwargs)

    def write(self, data: Any) -> None:
        guarded(self._display, self._strict, self._writer.write, data)

    def close(self) -> None:
        try:
            guarded(self._display, self._strict, self._writer.close)
        finally:
            self._fh.close()

    def __enter__(self) -> _FileBacked:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _writable(txn: WritableDir, component: str) -> Any:
    return os.fdopen(txn.create_file(component), "wb")


def _readable(txn: StageDir, component: str) -> Any:
    return os.fdopen(txn.open_file(component), "rb")


def write_table(table: pa.Table, txn: WritableDir, component: str, **kwargs: Any) -> None:
    """`pq.write_table` into a new file of the stage; bytes match a path write."""
    with _writable(txn, component) as fh:
        guarded(txn.display, txn.strict, pq.write_table, table, fh, **kwargs)


def parquet_writer(
    txn: WritableDir, component: str, schema: pa.Schema, **kwargs: Any
) -> _FileBacked:
    fh = _writable(txn, component)
    try:
        writer = guarded(txn.display, txn.strict, pq.ParquetWriter, fh, schema, **kwargs)
    except BaseException:
        fh.close()
        raise
    return _FileBacked(writer, fh, txn.display, txn.strict)


def _type_children(t: pa.DataType) -> list[pa.DataType]:
    """The types directly inside `t`: the one place the type checks learn Arrow's nesting rules."""
    if isinstance(t, pa.BaseExtensionType):
        return [t.storage_type]
    if pa.types.is_dictionary(t):
        return [t.value_type]
    if pa.types.is_map(t):
        return [t.field(0).type]  # the entries struct, whose fields are key and item
    if pa.types.is_struct(t) or pa.types.is_union(t):
        return [t.field(i).type for i in range(t.num_fields)]
    if hasattr(t, "value_type"):  # list, large list, fixed-size list and the list views
        return [t.value_type]
    return []


def _type_nodes(t: pa.DataType) -> Iterator[pa.DataType]:
    yield t
    for child in _type_children(t):
        yield from _type_nodes(child)


def _array_children(t: pa.DataType, array: pa.Array) -> list[pa.Array]:
    """The slice's children in `_type_children` order, struct validity pushed down; none where
    child positions do not follow the parent's (dictionary values, union members, list views)."""
    if isinstance(t, pa.BaseExtensionType):
        return [array.storage]
    if pa.types.is_struct(t):
        return list(array.flatten())
    if pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_fixed_size_list(t):
        return [array.flatten()]
    if pa.types.is_map(t):
        return [array.cast(pa.list_(t.field(0))).flatten()]
    return []


def _walk(t: pa.DataType, array: pa.Array) -> Iterator[tuple[pa.DataType, pa.Array]]:
    """Visit the slice's logical children with arrays that line up with its rows."""
    yield t, array
    for child_type, child in zip(_type_children(t), _array_children(t, array), strict=False):
        yield from _walk(child_type, child)


_EXACT_SCALARS = frozenset(
    (
        pa.null(),
        pa.bool_(),
        pa.float32(),
        pa.float64(),
        pa.string(),
        pa.large_string(),
        pa.binary(),
        pa.large_binary(),
        pa.date32(),
        pa.time32("ms"),
        pa.int8(),
        pa.int16(),
        pa.int32(),
        pa.int64(),
        pa.uint8(),
        pa.uint16(),
        pa.uint32(),
        pa.uint64(),
    )
)


def _parquet_exact(t: pa.DataType) -> bool:
    if isinstance(t, pa.BaseExtensionType):
        return False
    if pa.types.is_dictionary(t):
        # Parquet refuses a null dictionary entry, which no type check can see.
        return False
    if pa.types.is_timestamp(t):
        return t.unit in ("ms", "us", "ns")
    return (
        t in _EXACT_SCALARS
        or (isinstance(t, (pa.Decimal128Type, pa.Decimal256Type)) and 0 <= t.scale <= t.precision)
        or (pa.types.is_fixed_size_binary(t) and t.byte_width > 0)
        or pa.types.is_time64(t)
        or pa.types.is_duration(t)
        or (pa.types.is_struct(t) and t.num_fields > 0)
        or pa.types.is_list(t)
        or pa.types.is_large_list(t)
    )


def parquet_holds_type(t: pa.DataType) -> bool:
    return all(_parquet_exact(node) for node in _type_nodes(t))


def ipc_refusal(t: pa.DataType) -> str | None:
    """Why IPC cannot stage `t`, or None. A dictionary may hold a struct, list, map or union of
    anything, but not a dictionary (IPC reads the inner indices back as values) or an extension
    type (the reader rejects the extension over dictionary storage)."""
    for node in _type_nodes(t):
        if pa.types.is_dictionary(node):
            if pa.types.is_dictionary(node.value_type):
                return "dictionary_in_dictionary"
            if isinstance(node.value_type, pa.BaseExtensionType):
                return "dictionary_of_extension"
    return None


def _refuse_fixed_list_null(data: pa.Table | pa.RecordBatch) -> None:
    for field, column in zip(data.schema, data.columns, strict=True):
        if not any(pa.types.is_fixed_size_list(t) for t in _type_nodes(field.type)):
            continue
        chunks = column.chunks if isinstance(column, pa.ChunkedArray) else (column,)
        for chunk in chunks:
            if any(
                pa.types.is_fixed_size_list(t) and a.null_count for t, a in _walk(field.type, chunk)
            ):
                raise ParquetFixedListNullError(f"Null fixed-size list in column {field.name!r}.")


class _CheckedParquetWriter:
    def __init__(self, writer: _FileBacked) -> None:
        self._writer = writer

    def write_table(self, table: pa.Table, *args: Any, **kwargs: Any) -> None:
        _refuse_fixed_list_null(table)
        self._writer.write_table(table, *args, **kwargs)

    def write_batch(self, batch: pa.RecordBatch, *args: Any, **kwargs: Any) -> None:
        _refuse_fixed_list_null(batch)
        self._writer.write_batch(batch, *args, **kwargs)

    def close(self) -> None:
        self._writer.close()

    def __enter__(self) -> _CheckedParquetWriter:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def write_output_table(table: pa.Table, txn: StageDir, component: str) -> None:
    """Write a published output table: `output_table` first, so the file carries no source
    key/value metadata (`safe_output`). The one engine entry for a whole published table."""
    _refuse_fixed_list_null(table)
    write_table(output_table(table), txn, component)


def output_parquet_writer(
    txn: StageDir, component: str, schema: pa.Schema
) -> _CheckedParquetWriter:
    """A published output writer built from `output_schema`, before the file is created. The
    footer holds the writer's schema, so batches that carry metadata cannot add to it."""
    return _CheckedParquetWriter(parquet_writer(txn, component, output_schema(schema)))


def ipc_new_file(txn: WritableDir, component: str, schema: pa.Schema) -> _FileBacked:
    fh = _writable(txn, component)
    try:
        writer = guarded(txn.display, txn.strict, pa.ipc.new_file, fh, schema)
    except BaseException:
        fh.close()
        raise
    return _FileBacked(writer, fh, txn.display, txn.strict)


def ipc_new_stream(txn: WritableDir, component: str, schema: pa.Schema) -> _FileBacked:
    fh = _writable(txn, component)
    try:
        writer = guarded(txn.display, txn.strict, pa.ipc.new_stream, fh, schema)
    except BaseException:
        fh.close()
        raise
    return _FileBacked(writer, fh, txn.display, txn.strict)


def ipc_read_file(txn: StageDir, component: str) -> pa.Table:
    """Read a whole IPC file written into this stage back as a table."""
    with _readable(txn, component) as fh:
        reader = guarded(txn.display, txn.strict, pa.ipc.open_file, fh)
        return guarded(txn.display, txn.strict, reader.read_all)


def ipc_read_stream_batches(txn: StageDir, component: str) -> list[pa.RecordBatch]:
    with _readable(txn, component) as fh:
        reader = guarded(txn.display, txn.strict, pa.ipc.open_stream, fh)
        return [b for b in reader]
