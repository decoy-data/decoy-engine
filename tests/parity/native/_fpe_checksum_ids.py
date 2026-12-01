"""Valid identifiers per checksum scheme for the FPE checksum parity tests.

Every value comes from the shipped check-digit calculator (`decoy_engine.checksums`), so the
oracle accepts it going forward. The charset a scheme runs under is the one its K2 corpus group
uses: ASCII digits, and for vin the `ALPHANUM` preset.
"""

from __future__ import annotations

import random

from decoy_engine import checksums

SCHEMES = ("luhn", "npi", "ean13", "gtin", "isbn13", "vin")
CHARSET = {s: ("ALPHANUM" if s == "vin" else "digits") for s in SCHEMES}
_VIN_ALPHABET = "0123456789ABCDEFGHJKLMNPRSTUVWXYZ"
_BODY_LENGTHS = {
    "luhn": (6, 9, 12, 15),
    "npi": (9,),
    "ean13": (12,),
    "gtin": (7, 11, 12, 13),
    "isbn13": (12,),
    "vin": (16,),
}


def identifier(scheme: str, body: str) -> str:
    """The value with its check digit in place (vin keeps it at position 8)."""
    check = checksums.calc_check_digit(scheme, body)
    return body[:8] + check + body[8:] if scheme == "vin" else body + check


def body_for(scheme: str, rng: random.Random, n: int) -> str:
    alphabet = _VIN_ALPHABET if scheme == "vin" else "0123456789"
    body = "".join(rng.choice(alphabet) for _ in range(n))
    if scheme == "npi":
        body = rng.choice("12") + body[1:]
    elif scheme == "isbn13":
        body = rng.choice(("978", "979")) + body[3:]
    return body


def valid_ids(scheme: str, count: int, seed: int = 20261130) -> list[str]:
    rng = random.Random(f"{scheme}:{seed}")
    lengths = _BODY_LENGTHS[scheme]
    return [
        identifier(scheme, body_for(scheme, rng, lengths[i % len(lengths)])) for i in range(count)
    ]


def luhn_of_length(total: int, seed: int = 1) -> str:
    """A Luhn-valid digit string of exactly `total` characters (check digit included)."""
    rng = random.Random(seed)
    return identifier("luhn", "".join(rng.choice("0123456789") for _ in range(total - 1)))
