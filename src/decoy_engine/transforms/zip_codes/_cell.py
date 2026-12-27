"""Which cells hold a US ZIP code, for the ZIP cascade of `geo_generalize`.

A cell is a ZIP only as 5 digits, 9 digits, or 5 and 4 digits with a hyphen or a space between
them (blanks around it are ignored), or as a number whose whole value has 5 or 9 digits. A shorter
number is not padded with zeros: 606 can be the prefix 606 or the ZIP 00606, and only the source
can tell.
"""

from __future__ import annotations

import re
from decimal import Decimal
from numbers import Real
from typing import Any

import pandas as pd

# ASCII digits only: `\d` also matches digits of other scripts.
_ZIP_TEXT = re.compile(r"([0-9]{5})(?:[- ]?[0-9]{4})?")
# NumPy numbers are `Real`; a Decimal is not.
_NUMBER: tuple[type, ...] = (Real, Decimal)


def read_zip5(value: Any) -> str | None:
    """The 5-digit ZIP a cell holds, ``""`` for a blank cell, or None for a cell that is no ZIP.

    A number is read as the whole number it holds, because a null in the column makes 60601 a
    float. A bool, a fraction and an infinity are no ZIP.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, _NUMBER):
        if value != value:  # NaN is how pandas writes a null
            return ""
        if not 0 <= value < 10**9 or value % 1:
            return None
        value = str(int(value))
    if not isinstance(value, str):
        return "" if value is None or value is pd.NA or value is pd.NaT else None
    text = value.strip()
    if not text:
        return ""
    match = _ZIP_TEXT.fullmatch(text)
    return match[1] if match else None
