"""Column projection and ordering for `read_csv_source(columns=...)`, and its `CsvModes`.

Split out of `_csv_reader`: pandas ignores the order of `usecols`, so the requested order is
restored here for every frame and chunk. No message here quotes a column name.
"""

from __future__ import annotations

import contextlib
from collections.abc import Collection, Iterator, Sequence
from typing import TYPE_CHECKING, Any, TypedDict

import pandas as pd

from decoy_engine._lexeme import pandas_lexeme_kwargs
from decoy_engine.contracts.calendar_dates import parse_source_dates

if TYPE_CHECKING:
    from decoy_engine.profile._csv_reader import CsvDialect, OpenHandle


class CsvModes(TypedDict, total=False):
    """How the cells of a CSV read are typed, beyond `dtype`.

    `exact_text`: no missing-value words, so `NA` and an empty field stay the text they are.
    `text_columns`, `date_columns`: columns of a whole read with `dtype=None` that stay text, or
    become dates by the rule of pandas' `parse_dates`: a column with a cell that is no date stays
    text. A name the file lacks is a `ValueError` that quotes no name."""

    exact_text: bool
    text_columns: Collection[str]
    date_columns: Collection[str]


def _mode_options(
    modes: CsvModes, names: list[str] | None, dtype: type[str] | None, *, whole: bool
) -> dict[str, Any]:
    """The pandas options of `modes`; a headerless file (`names`) keys its columns by position."""
    options: dict[str, Any] = {"dtype": dtype}
    if modes.get("exact_text"):
        options |= {"keep_default_na": False, "na_filter": False}
    if as_text := {*modes.get("text_columns", ()), *modes.get("date_columns", ())}:
        if dtype is not None or not whole:
            raise ValueError("read_csv_source: typed columns need dtype=None and a whole read")
        known = as_text if names is None else [names.index(c) for c in as_text if c in names]
        options["dtype"] = dict.fromkeys(known, str)
    return options


def _with_dates(frame: pd.DataFrame, modes: CsvModes) -> pd.DataFrame:
    """`frame` with its `date_columns`, read as text, parsed; every named column must be there."""
    dates = modes.get("date_columns", ())
    if not {*modes.get("text_columns", ()), *dates} <= set(frame.columns):
        raise ValueError("read_csv_source: a typed column is one the file does not have")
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


def _shaped(result: Any, columns: Sequence[str]) -> Any:
    """`_ordered` over one frame, or lazily over each chunk of an iterator."""
    if isinstance(result, pd.DataFrame):
        return _ordered(result, columns)
    return _shaped_chunks(result, columns)


def _shaped_chunks(
    chunks: Iterator[pd.DataFrame], columns: Sequence[str]
) -> Iterator[pd.DataFrame]:
    # A generator expression would reach `chunks` only through reference counting when it is
    # closed; the finally closes the file handle at the call that closes this.
    try:
        for chunk in chunks:
            yield _ordered(chunk, columns)
    finally:
        close = getattr(chunks, "close", None)
        if close is not None:
            close()


def _projection(
    dialect: CsvDialect, columns: Sequence[str] | int
) -> tuple[dict[str, Any], list[str] | None, Sequence[str] | None]:
    """The pandas `usecols` for `columns`, the names the kept columns carry in file order
    (headerless only; with a header pandas names them itself), and the names to order by (None
    for the first n columns of a file with a header, which pandas already returns in order).

    With a header a callable keeps a missing name from raising a pandas error that quotes it;
    `_ordered` then refuses the mismatch with a fixed message."""
    declared = list(dialect.column_names or ())
    if isinstance(columns, int):
        if columns > 0 and dialect.has_header:
            return {"usecols": range(columns)}, None, None
        columns = declared[: max(columns, 0)]
    if not columns:
        raise ValueError("read_csv_source: columns names no column")
    if len(set(columns)) != len(columns):
        raise ValueError("read_csv_source: columns names a column more than once")
    if dialect.has_header:
        wanted = frozenset(columns)
        return {"usecols": lambda name: name in wanted}, None, columns
    if any(c not in declared for c in columns):
        raise ValueError("read_csv_source: columns names a column the file does not have")
    positions = sorted(declared.index(c) for c in columns)
    return {"usecols": positions}, [declared[p] for p in positions], columns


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


def _positional_lexemes(columns: tuple[str, ...], names: list[str]) -> dict[str, dict[int, type]]:
    """Headerless files key converters by position, so map the declared names onto it."""
    return pandas_lexeme_kwargs([names.index(c) for c in columns if c in names])
