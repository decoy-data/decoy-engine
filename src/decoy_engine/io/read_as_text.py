"""`read_as_text`: a whole-number column of a Parquet file read as the text of its digits.

A CSV file gives an ID as text and a Parquet file can hold the same ID as a number. Decoy keys the
two differently, so the user names the column on the Parquet source and every reader then sees
text. `as_text` wraps an opened Parquet file: its schema and each batch already hold text, so no
later step, pandas least of all, can widen or round the number first.

Only a type whose schema proves whole numbers is taken: an integer, or a decimal with scale 0. A
text column stays as it is, and a column with only empty cells becomes empty text. Any other type
is refused before a row is read. The caller passes the refusal (`Refuse`), so this module holds the
rule and each reader its own coded error. `first_not_text` is the same rule for a table that a
caller supplies: it holds text already or it is refused, because its numbers may have been rounded
before they came here.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from types import TracebackType
from typing import TYPE_CHECKING, Any, TypeVar

import pyarrow as pa

from decoy_engine._arrow_types import is_text, type_kind
from decoy_engine._pandas_meta import present_fields_meta

if TYPE_CHECKING:
    import pyarrow.parquet as pq

_TEXT = pa.string()
# The error for a declared column and its kind of type, or None when the source lacks the column.
Refuse = Callable[[str, "str | None"], Exception]
_Rows = TypeVar("_Rows", pa.Table, pa.RecordBatch)


def _is_text(kind: pa.DataType) -> bool:
    if pa.types.is_dictionary(kind):
        kind = kind.value_type
    view = getattr(pa.types, "is_string_view", None)  # pyarrow 16
    return is_text(kind) or (view is not None and bool(view(kind)))


def _shown(kind: pa.DataType) -> str:
    """The kind of type for a refusal: no field name of a nested type and no time zone."""
    nested = type_kind(kind)
    return nested if nested != "other" else str(kind).split("[")[0]


def _is_whole_number(kind: pa.DataType) -> bool:
    return bool(pa.types.is_integer(kind) or (pa.types.is_decimal(kind) and kind.scale == 0))


def text_schema(schema: pa.Schema, columns: Collection[str], refuse: Refuse) -> pa.Schema:
    """`schema` as a reader shows it: each declared column it holds is text. It may be the schema
    of a projected read, which lacks some."""
    fields: list[pa.Field] = []
    cast: set[str] = set()
    for field in schema:
        if field.name in columns and not _is_text(field.type):
            if not (_is_whole_number(field.type) or pa.types.is_null(field.type)):
                raise refuse(field.name, _shown(field.type))
            field = field.with_type(_TEXT)
            cast.add(field.name)
        fields.append(field)
    if not cast:
        return schema
    for position, field in enumerate(fields):
        schema = schema.set(position, field)
    return present_fields_meta(schema, retyped=cast)


def check_present(names: Collection[str], columns: Collection[str], refuse: Refuse) -> None:
    """Refuse a declared column that the source does not have."""
    for name in columns:
        if name not in names:
            raise refuse(name, None)


def first_not_text(schema: pa.Schema, columns: Collection[str]) -> tuple[str, str] | None:
    """The first declared column of a supplied table that is not text, with its kind of type."""
    for field in schema:
        if field.name in columns and not (_is_text(field.type) or pa.types.is_null(field.type)):
            return field.name, _shown(field.type)
    return None


def text_columns(source: _Rows, columns: Collection[str], refuse: Refuse) -> _Rows:
    """`source` with each declared column it holds as the text of its digits; an empty cell stays
    empty. A projected read may lack a declared column."""
    schema = text_schema(source.schema, columns, refuse)
    if schema is source.schema:
        return source
    arrays = [
        column if column.type.equals(field.type) else column.cast(field.type)
        for column, field in zip(source.columns, schema, strict=True)
    ]
    return type(source).from_arrays(arrays, schema=schema)


class TextParquetFile:
    """The part of `pq.ParquetFile` that the readers use, with the declared columns as text."""

    def __init__(self, file: pq.ParquetFile, columns: Collection[str], refuse: Refuse) -> None:
        self._file = file
        self._columns = columns
        self._refuse = refuse
        check_present(file.schema_arrow.names, columns, refuse)
        self.schema_arrow: pa.Schema = text_schema(file.schema_arrow, columns, refuse)

    @property
    def metadata(self) -> pq.FileMetaData:
        return self._file.metadata

    @property
    def num_row_groups(self) -> int:
        return int(self._file.num_row_groups)

    def iter_batches(self, **kwargs: Any) -> Iterator[pa.RecordBatch]:
        for batch in self._file.iter_batches(**kwargs):
            yield text_columns(batch, self._columns, self._refuse)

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


def as_text(file: pq.ParquetFile, columns: Collection[str], refuse: Refuse) -> Any:
    """`file` itself when nothing is declared, else its text view. A refusal closes the file."""
    if not columns:
        return file
    try:
        return TextParquetFile(file, columns, refuse)
    except BaseException:
        file.close()
        raise


__all__ = [
    "Refuse",
    "TextParquetFile",
    "as_text",
    "check_present",
    "first_not_text",
    "text_columns",
    "text_schema",
]
