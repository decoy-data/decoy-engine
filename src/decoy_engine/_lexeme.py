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


def lexeme_columns_by_table(config: Mapping[str, Any]) -> dict[str, frozenset[str]]:
    out: dict[str, frozenset[str]] = {}
    for table in config.get("tables") or ():
        declared = frozenset(
            c["name"] for c in table.get("columns") or () if c.get("logical_type") is not None
        )
        if declared:
            out[table["name"]] = declared
    return out


def profile_descriptors(config: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Source descriptors with the declared columns attached; the config itself is not mutated."""
    declared = lexeme_columns_by_table(config)
    out: dict[str, dict[str, Any]] = {}
    for name, descriptor in (config.get("sources") or {}).items():
        out[name] = (
            {**descriptor, LEXEME_KEY: sorted(declared[name])}
            if name in declared
            else dict(descriptor)
        )
    return out


def _cell(field: str) -> str | None:
    """A field of a declared column: its text, or null when it is empty."""
    return field or None


def _hidden_cell(field: str) -> bytes | None:
    """``_cell`` for the Python parser of pandas, which looks for its words after the converter ran:
    it finds none in bytes. ``cells_from_bytes`` gives the text back."""
    return field.encode("utf-8", "surrogatepass") or None


def pandas_lexeme_kwargs(columns: Any, *, c_parser: bool = True) -> dict[str, Any]:
    """``read_csv`` options for a read that infers types; ``{}`` when there are none."""
    names = list(columns or ())
    return (
        {"converters": dict.fromkeys(names, _cell if c_parser else _hidden_cell)} if names else {}
    )


def cells_from_bytes(frame: Any, declared: Collection[str]) -> Any:
    """``frame`` with the text of the columns that ``_hidden_cell`` read."""
    for name in declared:
        if name in frame.columns:
            frame[name] = [
                cell.decode("utf-8", "surrogatepass") if isinstance(cell, bytes) else None
                for cell in frame[name]
            ]
    return frame


def text_with_nulls(frame: Any, declared: Collection[str]) -> Any:
    """``frame``, read as exact text, with the nulls each column has: the empty fields, and the
    words of pandas too in a column that is not in ``declared``."""
    for at, name in enumerate(frame.columns):
        cells = frame.iloc[:, at]
        empty = cells.isin([""] if name in declared else PANDAS_DEFAULT_NA_VALUES)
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
