"""`read_as_text`: a whole-number column of a Parquet file read as the text of its digits.

A CSV file gives an ID as text and a Parquet file can hold the same ID as a number. Decoy keys the
two differently, so the user names the column on the Parquet source and every reader then sees
text. `as_text` wraps an opened Parquet file: its schema and each batch already hold text, so no
later step, pandas least of all, can widen or round the number first.

Only a type whose schema proves whole numbers is taken: an integer, or a decimal with scale 0. A
text column stays as it is, and a column with only empty cells becomes empty text. Any other type
is refused before a row is read. A refusal names the table, the column and the kind of type, never
a value. `check_handed_over` is the same rule for a table that a caller supplies: it holds text
already or it is refused, because its numbers may have been rounded before they came here.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator
from types import TracebackType
from typing import TYPE_CHECKING, Any, TypeVar

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import is_text, type_kind
from decoy_engine._pandas_meta import decode_pandas_blob
from decoy_engine.errors import PipelineValidationError

if TYPE_CHECKING:
    import pyarrow.parquet as pq

_TEXT = pa.string()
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


def _refusal(code: str, table: str, detail: str) -> PipelineValidationError:
    return PipelineValidationError(f"{code}: source {table} {detail}", code=code)


def check_present(names: Collection[str], columns: Collection[str], *, table: str) -> None:
    """Refuse a declared column that the source does not have."""
    for name in columns:
        if name not in names:
            raise _refusal(
                reasons.config.SOURCE_FILE_DECLARED_COLUMN_MISSING,
                table,
                f"column {name} is named in read_as_text but the source has no such column; "
                "remove it or fix the name",
            )


def check_handed_over(schema: pa.Schema, columns: Collection[str], *, table: str) -> None:
    """Refuse a supplied table, loader table or chunk whose declared column is not text."""
    check_present(schema.names, columns, table=table)
    for field in schema:
        if field.name in columns and not (_is_text(field.type) or pa.types.is_null(field.type)):
            raise _refusal(
                reasons.config.SOURCE_FILE_READ_AS_TEXT_UNSUPPORTED,
                table,
                f"column {field.name} is named in read_as_text, but the table handed over holds "
                f"it as {_shown(field.type)}; hand the column over as text",
            )


def _text_meta(schema: pa.Schema, names: Collection[str]) -> dict[bytes, bytes] | None:
    """The schema metadata with the pandas entry of each cast column saying text. Left as stored,
    an `Int64` entry makes pandas build a number column from the text again."""
    metadata: dict[bytes, bytes] | None = schema.metadata
    blob = decode_pandas_blob(schema)
    entries = blob.get("columns") if isinstance(blob, dict) else None
    if metadata is None or not isinstance(entries, list):
        return metadata
    for entry in entries:
        if isinstance(entry, dict) and (entry.get("field_name") or entry.get("name")) in names:
            entry.update(pandas_type="unicode", numpy_type="object", metadata=None)
    return {**metadata, b"pandas": json.dumps(blob).encode("utf-8")}


def text_schema(schema: pa.Schema, columns: Collection[str], *, table: str) -> pa.Schema:
    """`schema` as a reader shows it: each declared column it holds is text."""
    fields: list[pa.Field] = []
    cast: set[str] = set()
    for field in schema:
        if field.name in columns and not _is_text(field.type):
            if not (_is_whole_number(field.type) or pa.types.is_null(field.type)):
                raise _refusal(
                    reasons.config.SOURCE_FILE_READ_AS_TEXT_UNSUPPORTED,
                    table,
                    f"column {field.name} is named in read_as_text, but it is stored as "
                    f"{_shown(field.type)}; only an integer column, or a decimal column with "
                    "scale 0, can be read as text",
                )
            field = field.with_type(_TEXT)
            cast.add(field.name)
        fields.append(field)
    return pa.schema(fields, metadata=_text_meta(schema, cast)) if cast else schema


def text_columns(source: _Rows, columns: Collection[str], *, table: str) -> _Rows:
    """`source` with each declared column it holds as the text of its digits; an empty cell stays
    empty. A projected read may lack a declared column."""
    schema = text_schema(source.schema, columns, table=table)
    if schema is source.schema:
        return source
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
        check_present(file.schema_arrow.names, columns, table=table)
        self.schema_arrow: pa.Schema = text_schema(file.schema_arrow, columns, table=table)

    @property
    def metadata(self) -> pq.FileMetaData:
        return self._file.metadata

    @property
    def num_row_groups(self) -> int:
        return int(self._file.num_row_groups)

    def iter_batches(self, **kwargs: Any) -> Iterator[pa.RecordBatch]:
        for batch in self._file.iter_batches(**kwargs):
            yield text_columns(batch, self._columns, table=self._table)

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


def as_text(file: pq.ParquetFile, columns: Collection[str], table: str) -> Any:
    """`file` itself when nothing is declared, else its text view. A refusal closes the file."""
    if not columns:
        return file
    try:
        return TextParquetFile(file, columns, table)
    except BaseException:
        file.close()
        raise


__all__ = [
    "TextParquetFile",
    "as_text",
    "check_handed_over",
    "check_present",
    "text_columns",
    "text_schema",
]
