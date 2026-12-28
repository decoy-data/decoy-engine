"""The fewest characters a value of a detector can have.

A rule that keeps the first or last characters of a value takes a value of a kind out only when it
keeps fewer than this. A kind without an entry (a name, an e-mail address, a street) has no
useful floor. Each number is at or below the shortest form the detector matches.
"""

from __future__ import annotations

from typing import Final

MIN_VALUE_LENGTHS: Final[dict[str, int]] = {
    "cvv": 3,
    "eu_date": 6,
    "iban": 15,
    "ipv4": 7,
    "iso_date": 8,
    "npi": 10,
    "pan": 13,
    "ssn": 9,
    "us_date": 6,
    "us_phone": 10,
    "us_zip": 5,
}
