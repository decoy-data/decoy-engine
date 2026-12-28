"""The cells of a text column that hold a value of an exact form, counted.

Pattern: exact forms with check rules (Microsoft Presidio recognizers + python-stdnum).
A kind is a fixed layout plus the check its standard defines, counted per kind as Amazon Macie and
Google Sensitive Data Protection count findings:

- email: RFC 5321 and 5322 dot-atom local part and domain labels, narrowed.
- ssn: the SSA number rules, as Presidio `UsSsnRecognizer` applies them.
- pan: issuer prefix and length as Presidio `CreditCardRecognizer`, then `stdnum.luhn`.
- iban: ISO 13616 through `stdnum.iban` (country length and structure, mod 97).
- us_phone: the North American Numbering Plan layout, written with separators.

Digits and letters are ASCII, so a value beside text in another script is still found. No pattern
has two repeats that can share text, so the time for a cell is linear in its length. These forms are stricter than the column detectors of the same id
and are separate from the span patterns that masking uses.

The result holds counts and fixed ids only. No cell text is kept, raised or logged.
"""

from __future__ import annotations

import functools
import itertools
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
from stdnum import iban, luhn, numdb

from decoy_engine.internal.cell_text import column_text

_BATCH = 100_000

# A number may not touch a letter or digit, nor be joined to a digit by `.` or `-`.
_LEFT = r"(?<![0-9A-Za-z])(?<![0-9][.-])"
_RIGHT = r"(?![0-9A-Za-z]|[.-][0-9])"

# The lookbehind gives each run of address characters one start, which keeps the search linear.
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+)")
_SSN = re.compile(_LEFT + r"(?!000|666|9)[0-9]{3}-(?!00)[0-9]{2}-(?!0000)[0-9]{4}" + _RIGHT)
_US_PHONE = re.compile(
    _LEFT
    + r"(?:\+?1[ .-])?"
    + r"(?:\([2-9][0-9]{2}\) ?[2-9][0-9]{2}-|[2-9][0-9]{2}([.-])[2-9][0-9]{2}\1)[0-9]{4}"
    + _RIGHT
)
_PAN = re.compile(
    _LEFT
    + r"(?:[0-9]{13,19}"
    + r"|[0-9]{4}([ -])[0-9]{4}\1[0-9]{4}\1[0-9]{4}"
    + r"|[0-9]{4}([ -])[0-9]{6}\2[0-9]{5})"
    + _RIGHT
)
# Visa, Mastercard, American Express, Diners, Discover, JCB, UnionPay.
_ISSUER = re.compile(
    r"4(?:[0-9]{12}|[0-9]{15}|[0-9]{18})"
    r"|(?:5[1-5][0-9]{2}|222[1-9]|22[3-9][0-9]|2[3-6][0-9]{2}|27[01][0-9]|2720)[0-9]{12}"
    r"|3[47][0-9]{13}"
    r"|3(?:0[0-5]|[689][0-9])[0-9]{11}"
    r"|(?:6011|65[0-9]{2}|64[4-9][0-9])[0-9]{12,15}"
    r"|35(?:2[89]|[3-8][0-9])[0-9]{12,15}"
    r"|62[0-9]{14,17}"
)
_IBAN_HEAD = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}[0-9]{2}")

# A cell that matches no kind can fail this; a cell that matches one never does. Each
# alternative is a piece every match of some kind contains: email `@`; ssn and us_phone three
# digits and a separator; pan 13 digits or two groups of four; iban its head.
_FIRST_STEP = r"@|[0-9]{3}[.-]|[0-9]{13}|[0-9]{4}[ -][0-9]{4}|[A-Z]{2}[0-9]{2}"


@dataclass(frozen=True)
class CellHit:
    """The number of cells that hold at least one value of one kind."""

    detector_id: str
    cells: int


@dataclass(frozen=True)
class CellScan:
    """`cells_hit` of `cells_checked` non-empty cells hold a value of some kind. A cell of two
    kinds counts once here and once under each kind. `detectors` lists the kinds found."""

    cells_checked: int
    cells_hit: int
    detectors: tuple[CellHit, ...]


def _matches(pattern: re.Pattern[str], cell: str) -> Iterator[re.Match[str]]:
    """A match at every start, overlaps included: a refused match must not hide a later one."""
    match = pattern.search(cell)
    while match:
        yield match
        match = pattern.search(cell, match.start() + 1)


def _is_address(local: str, domain: str) -> bool:
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return False
    # The address may stop at any label of letters; what follows it starts with a dot.
    for index, label in enumerate(domain.split(".")):
        if not label or len(label) > 63 or label.startswith("-") or label.endswith("-"):
            break
        if index and len(label) >= 2 and label.isalpha():
            return True
    return False


def _has_email(cell: str) -> bool:
    return any(_is_address(m[1], m[2]) for m in _matches(_EMAIL, cell))


def _has_ssn(cell: str) -> bool:
    return _SSN.search(cell) is not None


def _has_pan(cell: str) -> bool:
    for match in _matches(_PAN, cell):
        digits = match[0].replace(" ", "").replace("-", "")
        if _ISSUER.fullmatch(digits) and luhn.is_valid(digits):
            return True
    return False


@functools.cache
def _iban_rest(country: str) -> re.Pattern[str] | None:
    """The pattern for what follows the four head characters, at the country's exact length."""
    bban = numdb.get("iban").info(country)[0][1].get("bban")
    if not bban:
        return None
    length = sum(int(n) for n in re.findall(r"([0-9]+)!", bban))
    return re.compile(rf"(?: ?[A-Z0-9]){{{length}}}(?![A-Za-z0-9])")


def _has_iban(cell: str) -> bool:
    for head in _IBAN_HEAD.finditer(cell):
        rest = _iban_rest(head[0][:2])
        match = rest.match(cell, head.end()) if rest else None
        if match and iban.is_valid(cell[head.start() : match.end()].replace(" ", "")):
            return True
    return False


def _has_us_phone(cell: str) -> bool:
    return _US_PHONE.search(cell) is not None


_CHECKS: tuple[tuple[str, Callable[[str], bool]], ...] = (
    ("email", _has_email),
    ("ssn", _has_ssn),
    ("pan", _has_pan),
    ("iban", _has_iban),
    ("us_phone", _has_us_phone),
)


def _could_match(cells: list[str]) -> Iterable[str]:
    """The cells the check rules have to read."""
    try:
        array = pa.array(cells, pa.large_string())
        passed = pc.match_substring_regex(array, _FIRST_STEP)  # type: ignore[attr-defined, unused-ignore]
    except (UnicodeError, pa.ArrowException):
        return cells  # Arrow cannot hold every str (a lone surrogate), so each cell is read
    return itertools.compress(cells, passed.to_pylist())


def count_cells(series: pd.Series) -> CellScan:
    """Count the non-empty cells of a text column that hold a value of each exact kind.

    Cells are read as text by `column_text`, so a cell of bytes that are not UTF-8 raises
    `UnreadableCellError`. `series` is not changed."""
    checked = hit = 0
    by_kind = dict.fromkeys((kind for kind, _ in _CHECKS), 0)
    for start in range(0, len(series), _BATCH):
        cells = [c for c in column_text(series.iloc[start : start + _BATCH]).tolist() if c]
        checked += len(cells)
        for cell in _could_match(cells):
            found = [kind for kind, has in _CHECKS if has(cell)]
            hit += bool(found)
            for kind in found:
                by_kind[kind] += 1
    hits = tuple(CellHit(kind, n) for kind, n in by_kind.items() if n)
    return CellScan(cells_checked=checked, cells_hit=hit, detectors=hits)


def _holds_text(column: pd.Series) -> bool:
    """True for a column with a text cell. The cells decide, not a profiled type: a text column
    with an empty cell, or with a parser chunk of digits, profiles as `mixed`."""
    return column.dtype.kind not in "biufcmM" and any(isinstance(c, str) for c in column.array)


def count_text_columns(
    frame: pd.DataFrame, written: pd.DataFrame | None = None
) -> dict[str, CellScan]:
    """`count_cells` for each column of `frame` that holds text, by the column's name as text.

    `frame` decides which columns: a column typed as numbers is not one, though `written` holds
    its text. `written` gives some columns as the source writes them, row for row; a text column
    found there is counted from it, so a count does not turn on how a parser typed a cell."""
    read = {} if written is None else {str(name): column for name, column in written.items()}
    return {
        str(name): count_cells(read.get(str(name), column))
        for name, column in frame.items()
        if _holds_text(column)
    }
