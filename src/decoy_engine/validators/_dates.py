"""Date binding and column checks shared by the relationship validators.

``DateColumn`` turns one date field of a table into integer microseconds. It binds from the
field's own Arrow type, before any cell is read, and never guesses from a cell: a native date or
timestamp is read as it is, text needs its declared strptime layout and a number needs its
declared unit. ``require_columns`` refuses a parent table that lacks a key or window column.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine.errors import ValidatorStateError

if TYPE_CHECKING:
    from decoy_engine.validators._types import RowSpan

_pc: Any = pc  # pc.* funcs are generated at import; the stubs miss them.

# Microseconds per declared unit. "ns" divides instead, so it is handled apart.
_UNIT_US = {"day": 86_400_000_000, "s": 1_000_000, "ms": 1_000, "us": 1}
UNITS = (*_UNIT_US, "ns")


def require_columns(span: RowSpan, table: str, columns: list[str]) -> None:
    """Refuse a parent table that lacks a key or window column, naming the columns only."""
    names = set(span.output.schema.names)
    missing = [c for c in columns if c not in names]
    if missing:
        raise ValidatorStateError(
            code=reasons.runtime.VALIDATOR_COLUMN_MISSING,
            message=f"table {table!r} has no column(s) {missing!r} that the validator needs.",
        )


def _is_text(arrow_type: pa.DataType) -> bool:
    return bool(pa.types.is_string(arrow_type) or pa.types.is_large_string(arrow_type))


def _is_number(arrow_type: pa.DataType) -> bool:
    return bool(pa.types.is_integer(arrow_type) or pa.types.is_floating(arrow_type))


def _is_native(arrow_type: pa.DataType) -> bool:
    return bool(pa.types.is_date(arrow_type) or pa.types.is_timestamp(arrow_type))


class DateColumn:
    """One date field of one table: its declared layout and unit, applied by Arrow type.

    ``format_key`` and ``unit_key`` name the validator params that declare them, so a refusal can
    tell the user what to add. A cell that does not parse comes back as None, as does a null.
    """

    def __init__(
        self,
        *,
        table: str,
        column: str,
        layout: str | None,
        unit: str | None,
        format_key: str,
        unit_key: str,
    ) -> None:
        self._table = table
        self._column = column
        self._layout = layout
        self._unit = unit
        self._format_key = format_key
        self._unit_key = unit_key

    def _refuse(self, what: str) -> ValidatorStateError:
        return ValidatorStateError(
            code=reasons.runtime.VALIDATOR_DATE_BINDING_UNDECLARED,
            message=(
                f"column {self._column!r} of table {self._table!r} {what}. "
                f"Declare it in the validator params: {self._format_key} (the strptime layout "
                f"of a text column) or {self._unit_key} (the unit of a number, one of "
                f"{', '.join(UNITS)})."
            ),
        )

    def parse(self, values: pa.ChunkedArray | pa.Array) -> list[int | None]:
        """Integer microseconds per cell, bound by the Arrow type of ``values``."""
        arrow_type = values.type
        if pa.types.is_null(arrow_type):
            return [None] * len(values)
        if _is_native(arrow_type):
            return self._native(values)
        if _is_text(arrow_type):
            if self._layout is None:
                raise self._refuse("is text and has no declared layout")
            return self._text(values, self._layout)
        if _is_number(arrow_type):
            if self._unit is None:
                raise self._refuse("is a number and has no declared unit")
            return self._number(values, self._unit)
        raise self._refuse("has a type that is not a date, text or number")

    @staticmethod
    def _micros(values: pa.ChunkedArray | pa.Array) -> list[int | None]:
        return list(_pc.cast(values, pa.int64()).to_pylist())

    def _native(self, values: pa.ChunkedArray | pa.Array) -> list[int | None]:
        tz = values.type.tz if pa.types.is_timestamp(values.type) else None
        stamps = _pc.cast(values, pa.timestamp("us", tz=tz), safe=False)
        return self._micros(stamps)

    def _text(self, values: pa.ChunkedArray | pa.Array, layout: str) -> list[int | None]:
        stamps = _pc.strptime(values, format=layout, unit="us", error_is_null=True)
        return self._micros(stamps)

    @staticmethod
    def _number(values: pa.ChunkedArray | pa.Array, unit: str) -> list[int | None]:
        out: list[int | None] = []
        for cell in values.to_pylist():
            if cell is None or (isinstance(cell, float) and not math.isfinite(cell)):
                out.append(None)
            elif unit == "ns":
                out.append(int(cell) // 1_000)
            else:
                out.append(int(cell * _UNIT_US[unit]))
        return out
