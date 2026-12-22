"""Date binding and column checks shared by the relationship validators.

``DateColumn.bind`` reads one date field's Arrow type and returns the reader for it, before any
cell is read. It never guesses from a cell: a native date or timestamp is read as it is, text
needs its declared strptime layout and a number needs its declared unit. Every reader returns
exact epoch nanoseconds, an ``int`` or, for a float or decimal with a unit, a ``Fraction``, so
interval ordering is never changed by rounding. A cell that cannot be read is None.
``require_columns`` refuses a parent table that lacks a key or window column.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Callable
from datetime import UTC, datetime
from fractions import Fraction
from typing import TYPE_CHECKING, Any, NamedTuple

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine._arrow_types import (
    CALENDAR_FIRST_DAY_NUMBER,
    CALENDAR_LAST_DAY_NUMBER,
    is_date_leaf,
    is_text,
)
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


class DateCells(NamedTuple):
    """One decoded column: its exact instants and its null mask, from the same array."""

    instants: list[Instant | None]
    nulls: list[bool]


Reader = Callable[["pa.ChunkedArray | pa.Array"], DateCells]

# The one scale table. A date32 counts "day", a date64 "ms", a timestamp its own unit, and a
# declared numeric unit reads from the same names.
_NS_PER_UNIT = {"s": 1_000_000_000, "ms": 1_000_000, "us": 1_000, "ns": 1}
_NS_PER_UNIT = {"day": 86_400 * _NS_PER_UNIT["s"], **_NS_PER_UNIT}
UNITS = tuple(_NS_PER_UNIT)
_EPOCH_UTC = datetime(1970, 1, 1, tzinfo=UTC)
_EPOCH_NAIVE = datetime(1970, 1, 1)
# The calendar the engine admits (day numbers from `_arrow_types`). A number outside it is a bad
# cell, so a huge finite value can neither overflow nor sit inside a window by accident.
_MIN_NS = CALENDAR_FIRST_DAY_NUMBER * _NS_PER_UNIT["day"]
# Half open: the first nanosecond of year 10000 is the first one out, so a fractional count just
# below it is still in.
_END_NS = (CALENDAR_LAST_DAY_NUMBER + 1) * _NS_PER_UNIT["day"]

# Directives whose text is the same in every locale and zone, each capturing one field. The rest
# (`%Z`, `%a`, `%b`, `%c`, `%p`, ...) read the host locale or zone, so one cell could give two
# instants on two hosts. A directive may appear once: `%Y-%Y` is no layout CPython can compile.
_CAPTURES = frozenset("YymdHMSfzj")
_DIRECTIVE = re.compile(r"%(.?)", re.DOTALL)
# What each capture matches in the cell, used only to read back the year and the ordinal day.
_OWN_PATTERN = {"Y": r"(?P<Y>\d{4})", "y": r"(?P<y>\d{2})", "j": r"(?P<j>\d{1,3})"}
_ANY_FIELD = r"[^\s]+?"
_FORMAT_HINT = "use a numeric layout built from %Y %y %m %d %H %M %S %f %z %j"


def require_columns(span: RowSpan, table: str, columns: list[str]) -> None:
    """Refuse a parent table that lacks a key or window column, naming the columns only."""
    names = set(span.output.schema.names)
    missing = [c for c in columns if c not in names]
    if missing:
        raise ValidatorStateError(
            code=reasons.runtime.VALIDATOR_COLUMN_MISSING,
            message=f"table {table!r} has no column(s) {missing!r} that the validator needs.",
        )


def to_instant(exact_ns: Instant) -> Instant | None:
    """The one range decision, on an exact UTC nanosecond count from any reader."""
    return exact_ns if _MIN_NS <= exact_ns < _END_NS else None


def _native_reader(arrow_type: pa.DataType) -> Callable[[pa.Array | pa.ChunkedArray], list[Any]]:
    """Exact UTC nanoseconds from the storage integer of a date or timestamp (a zoned
    timestamp's storage is already the UTC instant). No conversion divides, so none rounds."""
    if pa.types.is_date32(arrow_type):
        factor, storage = _NS_PER_UNIT["day"], pa.int32()
    elif pa.types.is_date64(arrow_type):
        factor, storage = _NS_PER_UNIT["ms"], pa.int64()
    else:
        factor, storage = _NS_PER_UNIT[arrow_type.unit], pa.int64()

    def read(values: pa.ChunkedArray | pa.Array) -> list[Any]:
        cells = _pc.cast(values, storage).to_pylist()
        return [None if c is None else to_instant(c * factor) for c in cells]

    return read


class _Layout(NamedTuple):
    """A declared layout split once into literals and directives (`%%` is a literal `%`)."""

    tokens: tuple[tuple[str, str], ...]

    @classmethod
    def of(cls, layout: str) -> _Layout:
        tokens: list[tuple[str, str]] = []
        end = 0
        for found in _DIRECTIVE.finditer(layout):
            if found.start() > end:
                tokens.append(("lit", layout[end : found.start()]))
            char = found.group(1)
            tokens.append(("lit", "%") if char == "%" else ("dir", char))
            end = found.end()
        if end < len(layout):
            tokens.append(("lit", layout[end:]))
        return cls(tuple(tokens))

    def problem(self) -> str | None:
        """Why this layout cannot be read the same on every host, or None."""
        chars = [text for kind, text in self.tokens if kind == "dir"]
        if any(char not in _CAPTURES for char in chars):
            return "has a text layout that depends on the host locale or zone"
        if len(set(chars)) != len(chars):
            return "has a text layout that repeats a directive"
        return None

    def ordinal_check(self) -> re.Pattern[str] | None:
        """A pattern that reads the cell's own year and ordinal day, or None without `%j`."""
        if not any(kind == "dir" and text == "j" for kind, text in self.tokens):
            return None
        parts: list[str] = []
        for kind, text in self.tokens:
            if kind == "dir":
                parts.append(_OWN_PATTERN.get(text, _ANY_FIELD))
            else:
                parts.append(r"\s+".join(re.escape(piece) for piece in re.split(r"\s+", text)))
        return re.compile("".join(parts))


def _ordinal_in_year(pattern: re.Pattern[str], cell: str) -> bool:
    """`strptime` rolls an ordinal past the year's last day into the next year (2021-366 reads as
    2022-01-01), so the ordinal is checked against the year the cell itself names."""
    found = pattern.fullmatch(cell)
    if found is None:
        return False
    fields = found.groupdict()
    if fields.get("Y") is not None:
        year = int(fields["Y"])
    elif fields.get("y") is not None:
        year = int(fields["y"]) + (2000 if int(fields["y"]) <= 68 else 1900)
    else:
        year = 1900  # the year `strptime` assumes when the layout names none
    return 1 <= int(fields["j"]) <= (366 if calendar.isleap(year) else 365)


def _text_reader(
    layout: str, ordinal: re.Pattern[str] | None
) -> Callable[[pa.Array | pa.ChunkedArray], list[Any]]:
    """Parse text with the declared layout by Python's calendar-checking ``strptime``. A cell
    that does not parse is None, and the parser's own message is dropped."""

    def parse(cell: str) -> Instant | None:
        try:
            stamp = datetime.strptime(cell, layout)
            if ordinal is not None and not _ordinal_in_year(ordinal, cell):
                return None
            delta = stamp - (_EPOCH_NAIVE if stamp.tzinfo is None else _EPOCH_UTC)
        except (ValueError, OverflowError):
            return None
        micros = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
        return to_instant(micros * _NS_PER_UNIT["us"])

    def read(values: pa.ChunkedArray | pa.Array) -> list[Any]:
        seen: dict[str, Instant | None] = {}
        out: list[Any] = []
        for cell in values.to_pylist():
            if cell is None:
                out.append(None)
                continue
            if cell not in seen:
                seen[cell] = parse(cell)
            out.append(seen[cell])
        return out

    return read


def _number_reader(unit: str) -> Callable[[pa.Array | pa.ChunkedArray], list[Any]]:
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
        return to_instant(value)

    def read(values: pa.ChunkedArray | pa.Array) -> list[Any]:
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
        """The reader for a field of this Arrow type, or a refusal. Reads no cell.

        The reader decodes a dictionary once, takes the null mask and the instants from that
        one decoded array, and returns both."""
        value_type = field_type.value_type if pa.types.is_dictionary(field_type) else field_type
        kind = kind_of_arrow_type(value_type)
        if kind == NULL:
            inner: Callable[[Any], list[Any]] = lambda values: [None] * len(values)
        elif is_date_leaf(value_type):
            inner = _native_reader(value_type)
        elif kind == STRING:
            if self._layout is None:
                raise self._refuse("is text and has no declared layout")
            parsed = _Layout.of(self._layout)
            problem = parsed.problem()
            if problem is not None:
                raise self._refuse(f"{problem}; {_FORMAT_HINT}")
            inner = _text_reader(self._layout, parsed.ordinal_check())
            if not is_text(value_type):
                value_type = pa.large_string()
        elif family(kind) == "number":
            if self._unit is None:
                raise self._refuse("is a number and has no declared unit")
            inner = _number_reader(self._unit)
        else:
            raise self._refuse("has a type that is not a date, text or number")
        decode = value_type != field_type

        def read(values: pa.ChunkedArray | pa.Array) -> DateCells:
            decoded = _pc.cast(values, value_type) if decode else values
            return DateCells(inner(decoded), decoded.is_null().to_pylist())

        return read
