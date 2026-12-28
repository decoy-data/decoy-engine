"""The refusals of `read_as_text` for a config source: the rule is in `io/_read_as_text.py`.

A refusal names the table, the column and the kind of type, never a value.
"""

from __future__ import annotations

from collections.abc import Collection

import pyarrow as pa

from decoy_engine.io._read_as_text import Refuse, check_present, first_not_text
from decoy_engine.profile._csv_reader import source_refusal
from decoy_engine.validation_result import CODES


def refuse_text(table: str) -> Refuse:
    """The coded error for a column of `table` that cannot be read as text."""

    def refuse(column: str, kind: str | None) -> Exception:
        if kind is None:
            return source_refusal(
                CODES.SOURCE_FILE_DECLARED_COLUMN_MISSING,
                table,
                f"column {column} is named in read_as_text but the source has no such column; "
                "remove it or fix the name",
            )
        return source_refusal(
            CODES.SOURCE_FILE_READ_AS_TEXT_UNSUPPORTED,
            table,
            f"column {column} is named in read_as_text, but it is stored as {kind}; only an "
            "integer column, or a decimal column with scale 0, can be read as text",
        )

    return refuse


def check_handed_over(schema: pa.Schema, columns: Collection[str], *, table: str) -> None:
    """Refuse a supplied table, loader table or chunk whose declared column is not text."""
    check_present(schema.names, columns, refuse_text(table))
    found = first_not_text(schema, columns)
    if found is not None:
        raise source_refusal(
            CODES.SOURCE_FILE_READ_AS_TEXT_UNSUPPORTED,
            table,
            f"column {found[0]} is named in read_as_text, but the table handed over holds it as "
            f"{found[1]}; hand the column over as text",
        )
