"""Which masking rules draw by source value: the one resolver of a column's `deterministic` flag.

A value-keyed rule gives equal source values equal fakes from the mask key. This follows the
pattern of Delphix Secure Lookup, which hashes the input with a key to pick from a list and makes
a random pick an explicit setting. The engine has no second rule for it: config validation (which
stamps the answer into the dump) and the pre-validation secret walk both call
`resolve_deterministic`, so a raw config and its validated form cannot disagree about keyed-ness.
This module imports pydantic only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pydantic import TypeAdapter, ValidationError

__all__ = ["resolve_allow_collisions", "resolve_deterministic"]

# The config model's own bool rule, so a raw spelling reads as it will after validation.
_CONFIG_BOOL: TypeAdapter[bool] = TypeAdapter(bool)


def _flag(value: Any) -> bool:
    if value is None:
        return False
    try:
        return _CONFIG_BOOL.validate_python(value)
    except ValidationError:
        return bool(value)


def resolve_deterministic(column: Mapping[str, Any]) -> bool:
    """The stored `deterministic` flag of one mask column, from its raw or validated mapping.

    An omitted or null flag is `False`. A value the schema would refuse reads as its truthiness,
    so a malformed config is never classified as less keyed than it looks. `allow_collisions` is
    a separate override and is not folded in here.
    """
    return _flag(column.get("deterministic"))


def resolve_allow_collisions(column: Mapping[str, Any]) -> bool:
    """The `allow_collisions` override of one column, read with the same bool rule."""
    return _flag(column.get("allow_collisions"))
