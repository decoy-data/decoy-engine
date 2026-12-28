"""`read_as_text`: a whole-number column of a Parquet file read as the text of its digits.

A CSV file gives an ID as text and a Parquet file can hold the same ID as a number. Decoy keys the
two differently, so the user names the column on the Parquet source and every reader then sees
text. `open_text_parquet` wraps the opened Parquet file: its schema and each batch already hold
text, so no later step, pandas least of all, can widen or round the number first.

Only a type whose schema proves whole numbers is taken: an integer, or a decimal with scale 0. A
text column stays as it is, and a column with only empty cells becomes empty text. Any other type
is refused before a row is read, from the footer of the whole file. The refusals are here too, so
each reader gives the same coded error; it names the table and the column, never a value. `check_handed_over` is the same rule for a table that a caller supplies: it holds text
already or it is refused, because its numbers may have been rounded before they came here.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from types import TracebackType
from typing import TYPE_CHECKING, Any, TypeVar

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import is_text
from decoy_engine._config_text import (
    ConfigPosition,
    Name,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine._pandas_meta import present_fields_meta
from decoy_engine.errors import PipelineValidationError
from decoy_engine.fileaccess import FileHandle
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter

if TYPE_CHECKING:
    import pyarrow.parquet as pq

_TEXT = pa.string()
_Rows = TypeVar("_Rows", pa.Table, pa.RecordBatch)


def _is_text(kind: pa.DataType) -> bool:
    if pa.types.is_dictionary(kind):
        kind = kind.value_type
    view = getattr(pa.types, "is_string_view", None)  # pyarrow 16
    return is_text(kind) or (view is not None and bool(view(kind)))


def is_whole_number(kind: pa.DataType) -> bool:
    """Whether a column of this type can be read as text."""
    return bool(pa.types.is_integer(kind) or (pa.types.is_decimal(kind) and kind.scale == 0))


def _setting(table: str) -> ConfigPosition:
    return config_root_position("sources", Name(table), "read_as_text")


def _check_present(names: Collection[str], columns: Collection[str], at: ConfigPosition) -> None:
    """Refuse a declared column that the source does not have."""
    for name in columns:
        if name not in names:
            refusal = config_refusal(
                at,
                Problem.NOT_FOUND,
                names=(Name(name),),
                hint="The source has no such column. Remove it or fix the name.",
            )
            raise PipelineValidationError(
                refusal.text,
                path=refusal.key,
                code=reasons.config.SOURCE_FILE_DECLARED_COLUMN_MISSING,
            )


def check_handed_over(schema: pa.Schema, columns: Collection[str], *, table: str) -> None:
    """Refuse a supplied table, loader table or chunk whose declared column is not text."""
    at = config_root_position("sources", Name(table), "read_as_text")
    _check_present(schema.names, columns, at)
    for field in schema:
        if field.name in columns and not (_is_text(field.type) or pa.types.is_null(field.type)):
            refusal = config_refusal(
                at,
                Problem.WRONG_TYPE,
                names=(Name(field.name),),
                hint="The table handed over does not hold text here. Hand the column over as text.",
            )
            raise PipelineValidationError(
                refusal.text,
                path=refusal.key,
                code=reasons.config.SOURCE_FILE_READ_AS_TEXT_UNSUPPORTED,
            )


def _text_schema(schema: pa.Schema, columns: Collection[str], at: ConfigPosition) -> pa.Schema:
    """`schema` as a reader shows it: each declared column it holds is text, and pandas metadata
    no longer describes it. It may be the schema of a projected read, which lacks some. The same
    object comes back when nothing changes."""
    held: set[str] = set()
    out = schema
    for position, field in enumerate(schema):
        if field.name not in columns:
            continue
        held.add(field.name)
        if _is_text(field.type):
            continue
        if not (is_whole_number(field.type) or pa.types.is_null(field.type)):
            refusal = config_refusal(
                at,
                Problem.WRONG_TYPE,
                names=(Name(field.name),),
                hint="Only an integer column, or a decimal column with scale 0, can be read as text.",
            )
            raise PipelineValidationError(
                refusal.text,
                path=refusal.key,
                code=reasons.config.SOURCE_FILE_READ_AS_TEXT_UNSUPPORTED,
            )
        out = out.set(position, field.with_type(_TEXT))
    return present_fields_meta(out, without=held) if held else out


def _text_columns(source: _Rows, columns: Collection[str], table: str) -> _Rows:
    """`source` with each declared column it holds as the text of its digits; an empty cell stays
    empty. A projected read may lack a declared column."""
    stored = source.schema  # one object: each access builds another
    schema = _text_schema(stored, columns, _setting(table))
    if schema is stored:
        return source  # a rebuild of a read without columns would lose its row count
    arrays = [
        column if column.type.equals(field.type) else column.cast(field.type)
        for column, field in zip(source.columns, schema, strict=True)
    ]
    return type(source).from_arrays(arrays, schema=schema)


class TextParquetFile:
    """The part of `pq.ParquetFile` that the readers use, with the declared columns as text."""

    def __init__(self, file: pq.ParquetFile, columns: Collection[str], table: str) -> None:
        self._file = file
        self._columns = columns
        self._table = table
        stored = file.schema_arrow
        _check_present(stored.names, columns, _setting(table))
        self.schema_arrow: pa.Schema = _text_schema(stored, columns, _setting(table))

    @property
    def metadata(self) -> pq.FileMetaData:
        return self._file.metadata

    @property
    def num_row_groups(self) -> int:
        return int(self._file.num_row_groups)

    def iter_batches(self, **kwargs: Any) -> Iterator[pa.RecordBatch]:
        for batch in self._file.iter_batches(**kwargs):
            yield _text_columns(batch, self._columns, self._table)

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> TextParquetFile:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()


def open_text_parquet(
    handle: FileHandle, columns: Collection[str], table: str, **options: Any
) -> Any:
    """The opened source file, with the `read_as_text` columns of `table` as text. The footer of
    the whole file is judged here, before any read; a refusal closes the file."""
    file = arrow_adapter.parquet_file(handle, **options)
    if not columns:
        return file
    try:
        return TextParquetFile(file, columns, table)
    except BaseException:
        file.close()
        raise


def read_text_table(
    handle: FileHandle, columns: Collection[str], table: str, projection: list[str] | None
) -> pa.Table:
    """`read_unique_table` of the whole file or of `projection`, with the same columns as text.
    The footer is judged first, because a projection can leave a declared column out."""
    if columns:
        open_text_parquet(handle, columns, table).close()
    return _text_columns(arrow_adapter.read_unique_table(handle, projection), columns, table)


__all__ = [
    "TextParquetFile",
    "check_handed_over",
    "is_whole_number",
    "open_text_parquet",
    "read_text_table",
]
