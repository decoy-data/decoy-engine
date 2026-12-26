"""The keep options of `ip_prefix`: their names, ranges and type rule, in one place.

The kept prefix is at most 24 bits of an IPv4 address and 64 of an IPv6 address, so a config
leaves at least 8 host bits for IPv4 and the 64-bit interface identifier for IPv6 (RFC 4291
section 2.5.1).

Pattern: Pydantic strict mode (no coercion between `bool`, `int`, `float` and `str`). The plan
check, the handler and the strategy catalog ask this module; no other module spells the names,
the ranges or the type test.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "KEEP_V4_KEY",
    "KEEP_V4_MAX",
    "KEEP_V6_KEY",
    "KEEP_V6_MAX",
    "keep_bits",
    "keep_problem",
    "keep_problem_key",
]

KEEP_V4_KEY = "keep_bits_v4"
KEEP_V6_KEY = "keep_bits_v6"
KEEP_V4_MAX = 24
KEEP_V6_MAX = 64
_MAXIMA = ((KEEP_V4_KEY, KEEP_V4_MAX), (KEEP_V6_KEY, KEEP_V6_MAX))


def keep_problem_key(provider_config: Any) -> str | None:
    """The first of the two keys whose value is not an `int` in its range.

    `None` when both are, and when `provider_config` is not a mapping.
    """
    if type(provider_config) is not dict:
        return None
    for key, highest in _MAXIMA:
        value = provider_config.get(key)
        if type(value) is not int or not 0 <= value <= highest:
            return key
    return None


def keep_problem(provider_config: Any) -> str | None:
    """None when `provider_config` is exactly the two keys in range, else the fault's name."""
    if type(provider_config) is not dict:
        return "keep_invalid"
    if set(provider_config) - {KEEP_V4_KEY, KEEP_V6_KEY}:
        return "option_unknown"
    if keep_problem_key(provider_config) is not None:
        return "keep_invalid"
    return None


def keep_bits(provider_config: Any) -> tuple[int, int]:
    """`(keep_bits_v4, keep_bits_v6)` of accepted options. Raises `ValueError` for any other."""
    if keep_problem(provider_config) is not None:
        raise ValueError("keep_bits")
    return provider_config[KEEP_V4_KEY], provider_config[KEEP_V6_KEY]
