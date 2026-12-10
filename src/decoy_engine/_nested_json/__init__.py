"""Nested JSON cell foundation: the rule model every nested-column reader shares.

Bottom layer, like `_canonical`: `plan`, `secret_providers` and `execution` all read a nested
column's child, so the one reader lives below them.
"""

from __future__ import annotations

from decoy_engine._nested_json._rules import (
    UNSET,
    EffectiveChild,
    NestedChild,
    effective_child,
    effective_provider,
    nested_children,
)
from decoy_engine._nested_json._target import TargetPath, TargetRefusal, parse_target

__all__ = [
    "UNSET",
    "EffectiveChild",
    "NestedChild",
    "TargetPath",
    "TargetRefusal",
    "effective_child",
    "effective_provider",
    "nested_children",
    "parse_target",
]
