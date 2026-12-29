"""Contract-aware CSV framing: which columns must reach the casting boundary as exact lexemes.

pandas' and Arrow's default vocabularies turn a word such as ``NA`` into a null before the
declared-casting boundary can count it as a sentinel. A column that declares ``logical_type`` is
therefore read without type inference, and only an empty field of it is null; undeclared columns
keep the vocabulary. Every CSV reader takes the declared columns from the source descriptor
(``profile_descriptors``) or the dialect made from it, and applies the rule of this module.

Dependency-free on purpose: the readers in ``profile`` and ``io`` both import it.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

LEXEME_KEY = "lexeme_columns"

# pandas' default `na_values`, the set the full-frame CSV read (`read_csv(dtype=str)`)
# treats as null; the chunked read must match it for CSV->CSV byte parity.
PANDAS_DEFAULT_NA_VALUES: tuple[str, ...] = (
    "",
    "#N/A",
    "#N/A N/A",
    "#NA",
    "-1.#IND",
    "-1.#QNAN",
    "-NaN",
    "-nan",
    "1.#IND",
    "1.#QNAN",
    "<NA>",
    "N/A",
    "NA",
    "NULL",
    "NaN",
    "None",
    "n/a",
    "nan",
    "null",
)


class DeclaredColumns(list[str]):
    """The columns of a source with a declared type, as a descriptor carries them. The type tells
    them from a list that a user wrote: `LEXEME_KEY` is no key of a config."""


def lexeme_columns_by_table(config: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """The columns with a ``logical_type`` per table. An entry of another shape is skipped: a scan
    reads the sources of a pipeline that nobody validated."""
    out: dict[str, frozenset[str]] = {}
    tables = config.get("tables")
    for table in tables if isinstance(tables, (list, tuple)) else ():
        columns = table.get("columns") if isinstance(table, Mapping) else None
        declared = frozenset(
            c["name"]
            for c in (columns if isinstance(columns, (list, tuple)) else ())
            if isinstance(c, Mapping)
            and c.get("logical_type") is not None
            and isinstance(c.get("name"), str)
        )
        if declared and isinstance(table.get("name"), str):
            out[table["name"]] = declared
    return out


def with_declared(
    descriptors: Mapping[str, Mapping[str, Any]], config: Mapping[str, Any]
) -> dict[str, dict[str, Any]]:
    """Copies of the source descriptors, each with the columns that ``config`` declares for it."""
    declared = lexeme_columns_by_table(config)
    out = {name: dict(descriptor) for name, descriptor in descriptors.items()}
    for name in declared.keys() & out.keys():
        out[name][LEXEME_KEY] = DeclaredColumns(sorted(declared[name]))
    return out


def profile_descriptors(config: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Source descriptors with the declared columns attached; the config itself is not mutated."""
    return with_declared(config.get("sources") or {}, config)


def declared_of(descriptor: Mapping[str, Any]) -> tuple[str, ...]:
    """The declared columns that a source descriptor carries. Only this function reads them: for the
    dialect of a CSV file, and for a CSV object of S3 or GCS, which has one fixed dialect."""
    return tuple(descriptor.get(LEXEME_KEY) or ())


def split_declared(descriptor: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The descriptor that a user can write, and the declared columns that ``with_declared`` added
    to it (``{}`` when it added none)."""
    public = dict(descriptor)
    held = isinstance(public.get(LEXEME_KEY), DeclaredColumns)
    return public, {LEXEME_KEY: public.pop(LEXEME_KEY)} if held else {}


def _cell(field: str | None) -> str | None:
    """A field of a declared column: its text, or null when it is empty."""
    return field or None


def _hidden_cell(field: str | None) -> bytes | None:
    """``_cell`` for the Python parser of pandas, which looks for its words after the converter ran:
    it finds none in bytes. ``bytes_to_text`` gives the text back. That parser hands over None
    for the missing end of a short row."""
    return field.encode("utf-8", "surrogatepass") if field else None


def pandas_lexeme_kwargs(columns: Any, *, c_parser: bool = True) -> dict[str, Any]:
    """``read_csv`` options for a read that infers types; ``{}`` when there are none."""
    names = list(columns or ())
    return (
        {"converters": dict.fromkeys(names, _cell if c_parser else _hidden_cell)} if names else {}
    )


def bytes_to_text(frame: Any, declared: Collection[str]) -> Any:
    """``frame`` with the text of the columns that ``_hidden_cell`` read."""
    for name in declared:
        if name in frame.columns:
            frame[name] = [
                cell.decode("utf-8", "surrogatepass") if isinstance(cell, bytes) else None
                for cell in frame[name]
            ]
    return frame


def text_with_nulls(frame: Any, declared: Collection[str], *, exact: bool = False) -> Any:
    """``frame``, read as exact text, with the nulls each column has: the empty fields of a column in
    ``declared``, and those and the words of pandas in another one, which ``exact`` leaves alone."""
    for at, name in enumerate(frame.columns):
        cells = frame.iloc[:, at]
        empty = cells.isin([""] if name in declared else () if exact else PANDAS_DEFAULT_NA_VALUES)
        if empty.any():
            frame.isetitem(at, cells.mask(empty))
    return frame


def integer_columns_by_table(config: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    """Declared integer columns per table: the ones pandas must keep exact (see
    ``declared_casting.declared_integer_columns``, the plan-side twin)."""
    out: dict[str, frozenset[str]] = {}
    for table in config.get("tables") or ():
        ints = frozenset(
            c["name"] for c in table.get("columns") or () if c.get("logical_type") == "integer"
        )
        if ints:
            out[table["name"]] = ints
    return out
