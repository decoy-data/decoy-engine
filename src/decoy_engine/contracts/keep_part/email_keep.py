"""The `keep` option of `email_mask`: its words and its type rule, in one place.

Pattern: Pydantic strict mode (no coercion between `bool`, `int` and `str`). The plan check, the
handler and the strategy catalog ask this module; no other module spells the words.
"""

from __future__ import annotations

from typing import Any

__all__ = ["KEEP_CHOICES", "KEEP_KEY", "keep_problem", "keep_value"]

KEEP_KEY = "keep"
KEEP_CHOICES: tuple[str, ...] = ("domain", "domain_class")


def keep_problem(provider_config: Any) -> str | None:
    """None when `provider_config` is exactly `{keep: <word>}`, else the name of the fault."""
    if type(provider_config) is not dict:
        return "keep_invalid"
    if set(provider_config) - {KEEP_KEY}:
        return "option_unknown"
    value = provider_config.get(KEEP_KEY)
    if type(value) is not str or value not in KEEP_CHOICES:
        return "keep_invalid"
    return None


def keep_value(provider_config: Any) -> str:
    """The word of an accepted option. Raises `ValueError` for any other."""
    if keep_problem(provider_config) is not None:
        raise ValueError("keep")
    return str(provider_config[KEEP_KEY])
