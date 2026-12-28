"""Plan-time rules for `letter_case` (`contracts/letter_case.py`), masked and generated columns.

The rules read the config alone, so `decoy validate`, `compile_plan` and `run_pipeline` refuse the
same config before any data is read. Each refusal has a registered code, the registry summary as
its text and a path that names the table, the column and the key.

A child key takes its parent's delivered key, so a word on the child column has no effect on it.
A child that names one must therefore name the word its values come from: that of the key at the
top of the chain and, under `remap`, that of the parent column whose declaration draws the orphans.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import Name, Refusal, config_root_position
from decoy_engine.config import generate_columns_of
from decoy_engine.contracts.letter_case import (
    LETTER_CASE_FAKER_TYPES,
    LETTER_CASE_KEY,
    LETTER_CASE_PROVIDERS,
    LETTER_CASE_STRATEGIES,
    LETTER_CASES,
)
from decoy_engine.contracts.value_keyed import composite_member_names
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.checks._column_rules import columns, key_pairs, refusal
from decoy_engine.plan.checks._strategy_sites import StrategySite, column_sites, strategy_sites

__all__ = ["check_letter_case"]

_ColumnKey = tuple[str, str]
_Words = list[tuple[int | None, Any]]


def _at(table: Any, column: Any, *below: Any) -> Refusal:
    return refusal(
        config_root_position(
            "tables",
            Name(table),
            "columns",
            Name(column),
            "provider_config",
            *below,
            Name(LETTER_CASE_KEY),
        )
    )


def _names_word(site: StrategySite) -> bool:
    return isinstance(site.config, Mapping) and LETTER_CASE_KEY in site.config


def _takes_word(site: StrategySite) -> bool:
    if not (isinstance(site.strategy, str) and site.strategy in LETTER_CASE_STRATEGIES):
        return False
    if not (isinstance(site.provider, str) and site.provider in LETTER_CASE_PROVIDERS):
        return False
    # A member of a coherent group is built with the other members, not from its own pool.
    return site.column not in composite_member_names(site.table_entry.get("columns") or [])


def _check_site(site: StrategySite) -> None:
    below: tuple[Any, ...] = ()
    if site.nested:
        below = (*(() if site.rule is None else ("rules", site.rule)), "strategy_config")
    if not _takes_word(site):
        at = _at(site.table, site.column, *below)
        raise refusal_error(reasons.plan.LETTER_CASE_UNSUPPORTED, at)
    if site.config[LETTER_CASE_KEY] not in LETTER_CASES:
        at = _at(site.table, site.column, *below)
        raise refusal_error(reasons.plan.LETTER_CASE_INVALID, at)


def _generated(config: Mapping[str, Any]) -> Iterator[tuple[Any, Mapping[str, Any]]]:
    """Each `(table name, generate column)` that names a word."""
    tables = config.get("tables")
    for table in tables if isinstance(tables, list) else ():
        for col in generate_columns_of(table) if isinstance(table, Mapping) else ():
            if isinstance(col, Mapping) and LETTER_CASE_KEY in col:
                yield table.get("name"), col


def _check_generated(table: Any, col: Mapping[str, Any]) -> None:
    at = refusal(
        config_root_position(
            "tables",
            Name(table),
            "generate_columns",
            Name(col.get("name")),
            Name(LETTER_CASE_KEY),
        )
    )
    faker_type = col.get("faker_type", "word")
    takes = col.get("type") == "faker" and isinstance(faker_type, str)
    if not (takes and faker_type in LETTER_CASE_FAKER_TYPES):
        raise refusal_error(reasons.plan.LETTER_CASE_UNSUPPORTED, at)
    if col[LETTER_CASE_KEY] not in LETTER_CASES:
        raise refusal_error(reasons.plan.LETTER_CASE_INVALID, at)


def _heads(column: _ColumnKey, parents: Mapping[_ColumnKey, list[_ColumnKey]]) -> list[_ColumnKey]:
    """The key columns at the top of every chain above `column`, itself when nothing is above it.
    A cycle has no top, so then every column of the walk is one. Each column is visited once."""
    walked = {column: None}
    pending = [column]
    while pending:
        for above in parents.get(pending.pop(), []):
            if above not in walked:
                walked[above] = None
                pending.append(above)
    return [c for c in walked if c not in parents] or list(walked)


def _check_relationships(config: Mapping[str, Any]) -> None:
    words: dict[_ColumnKey, _Words] = {}
    for table, col in columns(config):
        found = [
            (site.rule, site.config[LETTER_CASE_KEY])
            for site in column_sites(table, col)
            if _names_word(site)
        ]
        words[(str(table), str(col.get("name")))] = found
    for table, col in _generated(config):
        words[(str(table), str(col.get("name")))] = [(None, col[LETTER_CASE_KEY])]
    pairs = list(key_pairs(config))
    parents: dict[_ColumnKey, list[_ColumnKey]] = {}
    for _, _, parent, child in pairs:
        parents.setdefault(child, []).append(parent)

    for _, policy, parent, child in pairs:
        wanted = words.get(child)
        if not wanted:
            continue
        sources = _heads(parent, parents)
        if policy == "remap":
            sources.append(parent)
        if any(words.get(source) != wanted for source in sources):
            raise refusal_error(reasons.plan.LETTER_CASE_RELATIONSHIP_DIFFERS, _at(*child))


def check_letter_case(config: Mapping[str, Any]) -> None:
    """Refuse the first `letter_case` that has no meaning where it is written.

    Raises:
        PlanCompileError: `letter_case_unsupported`, `letter_case_invalid` or
            `letter_case_relationship_differs`.
    """
    for site in strategy_sites(config):
        if _names_word(site):
            _check_site(site)
    for table, col in _generated(config):
        _check_generated(table, col)
    _check_relationships(config)
