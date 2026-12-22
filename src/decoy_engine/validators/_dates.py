"""Date binding and column checks shared by the relationship validators.

``DateColumn.bind`` reads one date field's Arrow type and returns the reader for it, before any
cell is read. It never guesses from a cell: a native date or timestamp is read as it is, text
needs its declared strptime layout and a number needs its declared unit. Every reader returns
exact epoch nanoseconds, an ``int`` or, for a float or decimal with a unit, a ``Fraction``, so
interval ordering is never changed by rounding. A cell that cannot be read is None.
``require_columns`` refuses a parent table that lacks a key or window column.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from fractions import Fraction
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine._arrow_types import is_date_leaf, is_text
from decoy_engine._config_text import Name
from decoy_engine.contracts.value_kind import (
    NULL,
    STRING,
    family,
    kind_of_arrow_type,
)
from decoy_engine.errors import ValidatorStateError

if TYPE_CHECKING:
    from decoy_engine.validators._types import RowSpan

_pc: Any = pc  # pc.* funcs are generated at import; the stubs miss them.

Instant = int | Fraction
Reader = Callable[["pa.ChunkedArray | pa.Array"], list[Instant | None]]

_NS_PER_UNIT = {
    "day": 86_400_000_000_000,
    "s": 1_000_000_000,
    "ms": 1_000_000,
    "us": 1_000,
    "ns": 1,
}
UNITS = tuple(_NS_PER_UNIT)
_NS_PER_ARROW_UNIT = {"s": 1_000_000_000, "ms": 1_000_000, "us": 1_000, "ns": 1}
_NS_PER_DAY = _NS_PER_UNIT["day"]
_EPOCH_DAY = date(1970, 1, 1).toordinal()
_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=UTC)
_EPOCH_NAIVE = datetime(1970, 1, 1)
# Years 1 to 9999, the range Python and the text layouts can hold. A number outside it is a bad
# cell, so a huge finite value can neither overflow nor sit inside a window by accident.
_MIN_NS = (date.min.toordinal() - _EPOCH_DAY) * _NS_PER_DAY
_MAX_NS = (date.max.toordinal() - _EPOCH_DAY + 1) * _NS_PER_DAY - 1


def require_columns(span: RowSpan, table: str, columns: list[str]) -> None:
    """Refuse a parent table that lacks a key or window column, naming the columns only."""
    names = set(span.output.schema.names)
    missing = [c for c in columns if c not in names]
    if missing:
        raise ValidatorStateError(
            code=reasons.runtime.VALIDATOR_COLUMN_MISSING,
            message=f"table {table!r} has no column(s) {missing!r} that the validator needs.",
        )


def _in_range(value: Instant) -> Instant | None:
    return value if _MIN_NS <= value <= _MAX_NS else None


def _native_reader(arrow_type: pa.DataType) -> Reader:
    """Exact nanoseconds from the storage integer of a date or timestamp (a zoned timestamp's
    storage is already the UTC instant). No unit conversion divides, so none rounds."""
    if pa.types.is_date32(arrow_type):
        factor, storage = _NS_PER_DAY, pa.int32()
    elif pa.types.is_date64(arrow_type):
        factor, storage = _NS_PER_ARROW_UNIT["ms"], pa.int64()
    else:
        factor, storage = _NS_PER_ARROW_UNIT[arrow_type.unit], pa.int64()

    def read(values: pa.ChunkedArray | pa.Array) -> list[Instant | None]:
        cells = _pc.cast(values, storage).to_pylist()
        return [None if c is None else _in_range(c * factor) for c in cells]

    return read


def _text_reader(layout: str) -> Reader:
    """Parse text with the declared layout by Python's calendar-checking ``strptime``. A cell
    that does not parse is None, and the parser's own message is dropped."""

    def parse(cell: str) -> Instant | None:
        try:
            stamp = datetime.strptime(cell, layout)
            if stamp.tzinfo is None:
                delta = stamp - _EPOCH_NAIVE
            else:
                delta = stamp - _EPOCH_UTC
        except (ValueError, OverflowError):
            return None
        return (delta.days * 86_400 + delta.seconds) * 1_000_000_000 + delta.microseconds * 1_000

    def read(values: pa.ChunkedArray | pa.Array) -> list[Instant | None]:
        seen: dict[str, Instant | None] = {}
        out: list[Instant | None] = []
        for cell in values.to_pylist():
            if cell is None:
                out.append(None)
                continue
            if cell not in seen:
                seen[cell] = parse(cell)
            out.append(seen[cell])
        return out

    return read


def _number_reader(unit: str) -> Reader:
    factor = _NS_PER_UNIT[unit]

    def one(cell: Any) -> Instant | None:
        if cell is None:
            return None
        try:
            exact = cell if isinstance(cell, int) else Fraction(cell)
        except (ValueError, OverflowError, ArithmeticError):
            return None  # NaN and the infinities
        value = exact * factor
        if isinstance(value, Fraction) and value.denominator == 1:
            value = value.numerator
        return _in_range(value)

    def read(values: pa.ChunkedArray | pa.Array) -> list[Instant | None]:
        return [one(cell) for cell in values.to_pylist()]

    return read


def _refusal_text(table: str, column: str, what: str, format_key: str, unit_key: str) -> str:
    return (
        f"column {Name(column).shown()} of table {Name(table).shown()} {what}. "
        f"Declare it in the validator params: {format_key} (the strptime layout "
        f"of a text column) or {unit_key} (the unit of a number, one of {', '.join(UNITS)})."
    )


class DateColumn:
    """One date field of one table: its declared layout and unit, applied by Arrow type.

    ``format_key`` and ``unit_key`` name the validator params that declare them, so a refusal can
    tell the user what to add.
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
            message=_refusal_text(
                self._table, self._column, what, self._format_key, self._unit_key
            ),
        )

    def bind(self, field_type: pa.DataType) -> Reader:
        """The reader for a field of this Arrow type, or a refusal. Reads no cell."""
        arrow_type = field_type.value_type if pa.types.is_dictionary(field_type) else field_type
        decode = pa.types.is_dictionary(field_type)
        kind = kind_of_arrow_type(arrow_type)
        if kind == NULL:
            return lambda values: [None] * len(values)
        if is_date_leaf(arrow_type):
            inner = _native_reader(arrow_type)
        elif kind == STRING:
            if self._layout is None:
                raise self._refuse("is text and has no declared layout")
            inner = _text_reader(self._layout)
            if not is_text(arrow_type):
                decode, arrow_type = True, pa.large_string()
        elif family(kind) == "number":
            if self._unit is None:
                raise self._refuse("is a number and has no declared unit")
            inner = _number_reader(self._unit)
        else:
            raise self._refuse("has a type that is not a date, text or number")
        if not decode:
            return inner
        target = arrow_type

        def read(values: pa.ChunkedArray | pa.Array) -> list[Instant | None]:
            return inner(_pc.cast(values, target))

        return read
