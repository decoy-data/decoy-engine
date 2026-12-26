"""Reading a cell as an IP address and writing one back.

An address is a number with a family, so every text form of one address is equal. The reader is
the standard library `ipaddress.ip_address` behind three tests: the cell is text, at most 45
ASCII characters, and holds no `%` (an IPv6 zone).

Sources: RFC 3986 section 3.2.2 (`dec-octet`, no leading zero in an IPv4 field); RFC 4291 section
2.2 (the three IPv6 text forms) and section 2.5.5.2 (the IPv4-mapped block, read as IPv4);
RFC 5952 section 4 (the text written: lower case, the longest run of zero fields as `::`);
RFC 1122 section 3.2.1.3 (`0.0.0.0`, never a destination).
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Any

__all__ = ["NOT_AN_ADDRESS", "Address", "read_address", "write_address"]

# Written for a text cell that is not an address. It is canonical address text, so a cell that is
# not an address can never equal it.
NOT_AN_ADDRESS = "0.0.0.0"  # noqa: S104 - a masked value, never bound to
_MAX_TEXT = 45  # the longest IPv6 text form, with dotted decimal in its last 32 bits


@dataclass(frozen=True)
class Address:
    family: int  # 4 or 6
    value: int


def read_address(cell: Any) -> Address | None:
    """The address the cell holds, or `None` when it holds none."""
    if not isinstance(cell, str):
        return None
    text = str.__str__(cell)  # a subclass is read by its characters
    if len(text) > _MAX_TEXT or not text.isascii() or "%" in text:
        return None
    try:
        parsed = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return Address(4, int(parsed.ipv4_mapped))
    return Address(parsed.version, int(parsed))


def write_address(address: Address) -> str:
    """The canonical text of the address. No IPv6 address is written with dotted decimal."""
    if address.family == 4:
        return str(ipaddress.IPv4Address(address.value))
    if address.value >> 32 == 0xFFFF:
        # The library writes a mapped address with dotted decimal in some patch versions.
        return f"::ffff:{address.value >> 16 & 0xFFFF:x}:{address.value & 0xFFFF:x}"
    return ipaddress.IPv6Address(address.value).compressed
