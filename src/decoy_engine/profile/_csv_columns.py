"""Column projection and ordering for `read_csv_source(columns=...)`, and its `column_types`.

Split out of `_csv_reader`: pandas ignores the order of `usecols`, so the requested order is
restored here for every frame and chunk. No message here quotes a column name.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any

import pandas as pd

from decoy_engine._lexeme import pandas_lexeme_kwargs
from decoy_engine.contracts.calendar_dates import parse_source_dates

if TYPE_CHECKING:
    from decoy_engine.profile._csv_reader import CsvDialect, OpenHandle

ColumnTypes = Mapping[str, type[str] | type[date]]


def _name_position(names: Sequence[str]) -> str | None:
    for position, name in enumerate(names, 1):
        if not name.strip():
            return f"blank name at position {position}"
    seen: dict[str, int] = {}
    for position, name in enumerate(names, 1):
        if name in seen:
            return f"duplicate name at positions {seen[name]} and {position}"
        seen[name] = position
    return None


def _declared_dtype(
    types: ColumnTypes | None,
    names: list[str] | None,
    dtype: type[str] | None,
    *,
    exact_text: bool,
    whole: bool,
) -> Any:
    """The pandas `dtype`: text for `exact_text`, else `dtype`, else the columns of `types` as text
    (a date is parsed later). A headerless file (`names`) keys its columns by position."""
    if dtype is not None and dtype is not str:
        raise TypeError("read_csv_source: dtype must be None or str")
    if not types:
        return str if exact_text else dtype
    if exact_text or dtype or not whole or not set(types.values()) <= {str, date}:
        raise ValueError(
            "read_csv_source: column_types needs dtype=None, a whole read and the types str or date"
        )
    if names is not None:
        _known(types, names)
    return dict.fromkeys(types if names is None else map(names.index, types), str)


def _known(types: ColumnTypes, header: Collection[str]) -> None:
    if not set(types) <= set(header):
        raise ValueError("read_csv_source: column_types names a column the file does not have")


def _with_dates(frame: pd.DataFrame, types: ColumnTypes, use: dict[str, Any]) -> pd.DataFrame:
    """`frame` with the date columns of `types`, read as text, parsed. `use` is its projection."""
    kept = use.get("usecols")
    if not isinstance(kept, list):  # headerless names were checked before the read
        _known(types, kept.header if isinstance(kept, _Kept) else frame.columns)
    dates = [c for c, kind in types.items() if kind is date and c in frame.columns]
    for name in dates if len(frame) else ():
        with contextlib.suppress(ValueError, TypeError):  # a cell that is no date
            cells = frame[name].to_numpy(dtype=object)
            frame[name] = parse_source_dates(cells, errors="raise").to_numpy()
    return frame


def _ordered(frame: pd.DataFrame, columns: Sequence[str]) -> pd.DataFrame:
    """`frame` holding exactly `columns`, in that order. pandas ignores the order of `usecols`,
    so the requested order is restored here, once, for every frame and chunk."""
    if len(frame.columns) != len(columns) or set(frame.columns) != set(columns):
        raise ValueError("read_csv_source: columns names a column the file does not have")
    return frame[list(columns)]


_Change = Callable[[pd.DataFrame], pd.DataFrame]


def _shaped(result: Any, columns: Sequence[str] | None, nulls: _Change | None = None) -> Any:
    """The result of a read, one frame or an iterator of chunks (then lazily): `_ordered` by
    `columns`, and with the nulls that `nulls` finds."""

    def change(frame: pd.DataFrame) -> pd.DataFrame:
        kept = frame if columns is None else _ordered(frame, columns)
        return kept if nulls is None else nulls(kept)

    if columns is None and nulls is None:
        return result
    return change(result) if isinstance(result, pd.DataFrame) else _changed(result, change)


def _changed(chunks: Iterator[pd.DataFrame], change: _Change) -> Iterator[pd.DataFrame]:
    # A generator expression would reach `chunks` only through reference counting when it is
    # closed; the finally closes the file handle at the call that closes this.
    try:
        for chunk in chunks:
            yield change(chunk)
    finally:
        close = getattr(chunks, "close", None)
        if close is not None:
            close()


class _Kept:
    """The `usecols` of a file with a header: the `wanted` names, or the first n columns.

    A callable keeps a missing name from raising a pandas error that quotes it. pandas asks it for
    every name of the header, so it also knows the names that are not kept."""

    def __init__(self, wanted: Collection[str] | int) -> None:
        self.wanted = wanted
        self.header: dict[str, int] = {}

    def __call__(self, name: str) -> bool:
        at = self.header.setdefault(name, len(self.header))
        return at < self.wanted if isinstance(self.wanted, int) else name in self.wanted


def _projection(
    dialect: CsvDialect, columns: Sequence[str] | int
) -> tuple[dict[str, Any], list[str] | None, Sequence[str] | None]:
    """The pandas `usecols` for `columns`, the names the kept columns carry in file order
    (headerless only; with a header pandas names them itself), and the names to order by (None
    for the first n columns of a file with a header, which pandas already returns in order).

    `_ordered` refuses a name that a file with a header does not have."""
    declared = list(dialect.column_names or ())
    if isinstance(columns, int):
        if isinstance(columns, bool) or columns < 1:
            raise ValueError("read_csv_source: columns names no column")
        if dialect.has_header:
            return {"usecols": _Kept(columns)}, None, None
        columns = declared[:columns]
    if not columns:
        raise ValueError("read_csv_source: columns names no column")
    if len(set(columns)) != len(columns):
        raise ValueError("read_csv_source: columns names a column more than once")
    if dialect.has_header:
        return {"usecols": _Kept(frozenset(columns))}, None, columns
    if any(c not in declared for c in columns):
        raise ValueError("read_csv_source: columns names a column the file does not have")
    positions = sorted(declared.index(c) for c in columns)
    return {"usecols": positions}, [declared[p] for p in positions], columns


def _kept_only(
    declared: Sequence[str], dialect: CsvDialect, columns: Sequence[str] | int
) -> Sequence[str]:
    """The declared columns that a projection keeps. The Python parser of pandas gives a converter
    of a column that it dropped to one that it kept."""
    if isinstance(columns, int):
        if dialect.has_header:
            return declared  # keyed by name, and pandas ignores a name it did not keep
        columns = (dialect.column_names or ())[:columns]
    return [name for name in declared if name in columns]


def _zero_rows(
    open_handle: OpenHandle, names: list[str], *, chunked: bool
) -> pd.DataFrame | Iterator[pd.DataFrame]:
    """The headerless `nrows=0` result, without tokenizing a byte of content.

    Opening the handle runs the file-access policy and `stat` proves the file exists, so a
    missing or denied path fails here as it does for any read. The empty frame matches what
    pandas returns for `nrows=0` (object columns, empty RangeIndex); a chunked read yields
    no chunk, as pandas does.
    """
    with open_handle() as handle:
        handle.stat()
    if chunked:
        return iter(())
    return pd.DataFrame({name: pd.Series(dtype=object) for name in names})


def _positional_lexemes(columns: Sequence[str], names: list[str], c_parser: bool) -> dict[str, Any]:
    """Headerless files key converters by position, so map the declared names onto it."""
    positions = [names.index(c) for c in columns if c in names]
    return pandas_lexeme_kwargs(positions, c_parser=c_parser)
