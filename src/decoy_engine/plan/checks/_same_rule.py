"""Whether two mask columns declare the same rule, however each one is written.

A foreign key child holds the values of its parent key, so what it declares has to be the parent's
rule (`_relationship_child_rules.py`). Two entries are the same rule when they give one source value
the same masked value: an option written with its default equals an omitted one, and a namespace the
engine filled in does not count as written. A setting that has a reader of its own is read through
that reader. `_DEFAULTS` holds the rest. `tests/integration/test_same_rule_outputs.py` runs each
row of the two tables below to prove that the difference they hide changes no output.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from decoy_engine.contracts.output_width import redact_with_of
from decoy_engine.contracts.value_keyed import (
    composite_default_namespace,
    is_own_scope_default,
    pool_scope_fields,
    resolve_allow_collisions,
    resolve_deterministic,
)
from decoy_engine.generation.composite import COMPOSITES
from decoy_engine.transforms.date_shift import WINDOW_OPTION_NAMES, shift_window
from decoy_engine.transforms.fpe_options import resolve_fpe_settings

__all__ = ["same_options", "same_rule"]

Entry = Mapping[str, Any]
Declared = tuple[str, Entry]  # a table name and one of its column entries

_DEFAULTS: Final[Mapping[str, Mapping[str, Any]]] = {
    "bucket_perturb": {"bucket": "month"},
    "bucketize": {"format": "lower", "declared_integer_output": False},
    "code_set": {"mode": "mask", "chapter_preserve": False},
    "text_mask": {"token": "[REDACTED]", "unmatched_span_policy": "redact"},
    "text_redact": {"token": "[REDACTED]", "label_token": False},
}
# Their output is the value and the options alone, so a namespace changes nothing.
_READS_NO_NAMESPACE: Final = frozenset(
    {"bucketize", "geo_generalize", "redact", "text_mask", "text_redact", "top_code", "truncate"}
)
# `check_date_preserve_values` refuses this option on a child key: the parent key alone lists the
# dates, and the child inherits them. So it is no difference between the two.
_ON_THE_PARENT_ONLY: Final = "preserve_values"
_WINDOW: Final = frozenset(str(name) for name in WINDOW_OPTION_NAMES)


def _options(entry: Entry) -> Any:
    """The options of `entry` as its strategy reads them."""
    cfg = entry.get("provider_config") or {}
    strategy = entry.get("strategy")
    if not isinstance(cfg, Mapping):
        return cfg
    if entry.get("provider") in COMPOSITES:
        # The scope names the roles of the bundle, not its columns: they differ between two tables.
        return composite_default_namespace(entry)
    if strategy == "fpe":
        return resolve_fpe_settings(cfg), cfg.get("fpe_join_group") or None
    if strategy == "faker":
        return pool_scope_fields(entry) or cfg
    if strategy == "redact":
        return redact_with_of(dict(cfg))  # an explicit null is a replacement of its own
    # Every other strategy reads a null option as one that is not set.
    left = {k: v for k, v in cfg.items() if v is not None and k != _ON_THE_PARENT_ONLY}
    if strategy == "truncate":
        from_end = left.pop("from_end", False)
        left.setdefault("keep", "tail" if from_end else "head")
    if strategy == "date_shift":
        return shift_window(cfg), {k: v for k, v in left.items() if k not in _WINDOW}
    defaults = _DEFAULTS.get(str(strategy), {})
    return {k: v for k, v in left.items() if k not in defaults or v != defaults[k]}


def _draw(entry: Entry) -> Any:
    """How the rule picks a value, for the strategies whose output depends on it."""
    if entry.get("strategy") == "shuffle":
        return resolve_deterministic(entry)
    if entry.get("strategy") != "faker":
        return None
    mode = None if resolve_allow_collisions(entry) else entry.get("cardinality_mode")
    mode = mode or "reuse"
    return mode, entry.get("scale") if mode == "scale_source_cardinality" else None


def _written_namespace(table: str, entry: Entry) -> Any:
    return None if is_own_scope_default(table, entry) else entry.get("namespace")


def _same_namespace(child: Declared, parent: Declared, link: Any) -> bool:
    """A child that writes no namespace follows the relationship. A parent key that writes none
    has the one of the relationship, `link`."""
    if child[1].get("strategy") in _READS_NO_NAMESPACE:
        return True
    own = _written_namespace(*child)
    above = _written_namespace(*parent) or link
    return own is None or above is None or own == above


def same_options(one: Entry, other: Entry) -> bool:
    """The same strategy with the same options."""
    return one.get("strategy") == other.get("strategy") and _options(one) == _options(other)


def same_rule(child: Declared, parent: Declared, *, link: Any) -> bool:
    """Whether a child key declares the rule of its parent key: options, provider, draw and
    namespace. `link` is the namespace of the relationship."""
    (_, one), (_, other) = child, parent
    return (
        same_options(one, other)
        and (one.get("provider") or None) == (other.get("provider") or None)
        and _draw(one) == _draw(other)
        and _same_namespace(child, parent, link)
    )
