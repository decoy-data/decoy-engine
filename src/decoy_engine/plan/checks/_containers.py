"""Plan check: the containers of a pipeline config are lists of mappings.

`tables`, a table's `columns`, `generate_columns` and `transforms`, and `relationships` with
its `children` and key `columns`, are lists; a table, a column, its `provider_config` and a
relationship entry are mappings. A list is a `list` (a subclass included) and a mapping is a `dict` (a subclass
included), which is what a YAML or JSON load and `PipelineConfig.model_dump()` produce. Any
other container (a tuple, a set, an iterator, a string, a mapping where a list belongs) is
refused with `plan.config_container_invalid` at the container's position.

Every entry asks the rule before its first read of the config: `config_bindings` (plan compile
and the config-only checks), `prepare_declared_execution_sources` (execution) and the two
estimate entries.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Expected,
    Problem,
    config_refusal,
    config_root_position,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error

__all__ = ["check_config_containers"]

_TABLE_LISTS = ("columns", "generate_columns", "transforms")


def _not_a_list(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.WRONG_TYPE, expected=Expected.LIST)
    return refusal_error(reasons.plan.CONFIG_CONTAINER_INVALID, refusal)


def _not_a_mapping(at: ConfigPosition) -> PlanCompileError:
    refusal = config_refusal(at, Problem.WRONG_TYPE, expected=Expected.MAPPING)
    return refusal_error(reasons.plan.CONFIG_CONTAINER_INVALID, refusal)


def _entries(value: Any, at: ConfigPosition) -> list[Any]:
    """`value` as the list it must be; absent and null are the empty list."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise _not_a_list(at)
    return value


def _mapping(value: Any, at: ConfigPosition) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _not_a_mapping(at)
    return value


def _check_end(end: Any, at: ConfigPosition, columns_at: ConfigPosition) -> None:
    """A relationship end that is present; a missing end or key list keeps its own check."""
    if end is not None:
        _entries(_mapping(end, at).get("columns"), columns_at)


def check_config_containers(config: Mapping[str, Any]) -> None:
    """Refuse a config whose table, column, relationship or key container is not a list, or
    whose table, column or relationship entry is not a mapping.

    Raises:
        PlanCompileError: `plan.config_container_invalid`, at the container or the entry.
    """
    for t, table in enumerate(_entries(config.get("tables"), config_root_position("tables"))):
        _mapping(table, config_root_position("tables", t))
        for key in _TABLE_LISTS:
            entries = _entries(table.get(key), config_root_position("tables", t, key))
            if key == "transforms":
                continue
            for c, entry in enumerate(entries):
                _mapping(entry, config_root_position("tables", t, key, c))
                options = entry.get("provider_config") if key == "columns" else None
                if options is not None and not isinstance(options, Mapping):
                    raise _not_a_mapping(
                        config_root_position("tables", t, key, c, "provider_config")
                    )
    relationships = _entries(config.get("relationships"), config_root_position("relationships"))
    for r, rel in enumerate(relationships):
        _mapping(rel, config_root_position("relationships", r))
        _check_end(
            rel.get("parent"),
            config_root_position("relationships", r, "parent"),
            config_root_position("relationships", r, "parent", "columns"),
        )
        children = _entries(
            rel.get("children"), config_root_position("relationships", r, "children")
        )
        for c, child in enumerate(children):
            if child is None:
                raise _not_a_mapping(config_root_position("relationships", r, "children", c))
            _check_end(
                child,
                config_root_position("relationships", r, "children", c),
                config_root_position("relationships", r, "children", c, "columns"),
            )
