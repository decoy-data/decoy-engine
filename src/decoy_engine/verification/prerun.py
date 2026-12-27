"""The pre-run check of unmasked sensitive columns: the coverage rule plus the writer query.

`check_unmasked_columns` is the entry point a caller uses. It sits here because the writer query
(`plan.column_access`, the one the post-scan asks) is above `profiling`, where the coverage rule
lives. A column counts as masked by another rule only when that rule is known to write it: a
joint mask or composite bundle of the same table, or a child key of a masked parent key. A
`derive` transform does not count, since its expression can copy the value.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from decoy_engine.config import classify_table_kinds
from decoy_engine.plan.column_access import (
    ChildKey,
    KnownSet,
    config_child_keys,
    has_when,
    provider_is_composite,
    written_columns_by_table,
)
from decoy_engine.profiling import PreScanVerdict, evaluate_pre_scan
from decoy_engine.providers_v2 import ProviderRegistry, get_default_registry
from decoy_engine.safe_output import safe_error_type

__all__ = ["check_unmasked_columns"]

_LOG = logging.getLogger(__name__)

# (table, column) -> whether the writing rule reaches only some rows.
_Masked = dict[tuple[str, str], bool]


def check_unmasked_columns(
    config: Mapping[str, Any], core: Mapping[str, Any], *, report_only: bool = False
) -> PreScanVerdict:
    """Which sensitive source columns does `config` leave unmasked. See `evaluate_pre_scan`.

    `config` is a validated config dict and `core` a `scan-set/v1` core of its mask sources.
    """
    try:
        masked = _masked_by_other_rules(config)
    except Exception as exc:
        # Without the writer query every kept column is named: more names, never fewer.
        _LOG.warning("pre-run writer query failed error=%s", safe_error_type(exc).value)
        masked = {}
    by_table: dict[str, dict[str, bool]] = {}
    for (table, column), partial in masked.items():
        by_table.setdefault(table, {})[column] = partial
    return evaluate_pre_scan(config, core, report_only=report_only, masked_elsewhere=by_table)


def _masked_by_other_rules(config: Mapping[str, Any]) -> _Masked:
    registry = get_default_registry()
    tables = {t["name"]: t.get("columns") or [] for t in config.get("tables") or ()}
    # A composite runs without its `when:`, so it always writes every row.
    every_row = {
        name: [
            e
            for e in entries
            if not has_when(e) or provider_is_composite(e.get("provider"), registry)
        ]
        for name, entries in tables.items()
    }
    masked: _Masked = {key: True for key in _written(tables, registry)}
    masked.update({key: False for key in _written(every_row, registry)})
    _follow_keys(config, tables, masked)
    return masked


def _written(tables: Mapping[str, list[Any]], registry: ProviderRegistry) -> set[tuple[str, str]]:
    """The columns the writer query names for these entries. A table it cannot name gives none."""
    writes = written_columns_by_table(
        {"tables": [{"name": n, "columns": c} for n, c in tables.items()]},
        schemas={},
        edges=(),
        registry=registry,
    )
    return {
        (table, column)
        for table, state in writes.items()
        if isinstance(state, KnownSet)
        for column in state.columns
    }


def _follow_keys(
    config: Mapping[str, Any], tables: Mapping[str, list[Any]], masked: _Masked
) -> None:
    """Add the child keys of masked parent keys, following chains. A child is partial when its
    parent is, or when orphans keep their value (`orphan_policy: preserve`)."""
    edges: list[tuple[ChildKey, bool]] = []
    for relationship in config.get("relationships") or ():
        keeps = relationship.get("orphan_policy") == "preserve"
        expanded = config_child_keys({"relationships": [relationship]})
        edges += [(edge, keeps) for edge in expanded or ()]
    kinds = classify_table_kinds(dict(config))
    own = {
        (table, e["name"]): has_when(e)
        for table, entries in tables.items()
        for e in entries
        if e.get("strategy") not in (None, "passthrough")
    }
    changed = True
    while changed:
        changed = False
        for edge, keeps in edges:
            parent_table = str(getattr(edge, "parent_table", ""))
            parents = getattr(edge, "parent_columns", ())
            for parent, child in zip(parents, edge.child_columns, strict=False):
                key = (parent_table, parent)
                if kinds.get(parent_table) == "generate":
                    partial = False
                elif key in own or key in masked:
                    partial = own.get(key, True) and masked.get(key, True)
                else:
                    continue
                target = (edge.child_table, child)
                partial = partial or keeps
                if target not in masked or (masked[target] and not partial):
                    masked[target] = partial
                    changed = True
