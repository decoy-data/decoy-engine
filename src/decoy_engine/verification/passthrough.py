"""Which of the columns a run writes it left as it read them, as `ValueOrigins` says."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from decoy_engine.config import classify_table_kinds
from decoy_engine.plan.column_access import ValueOrigins, transform_op_writes
from decoy_engine.providers_v2 import get_default_registry


def passthrough_columns(
    config: Mapping[str, Any], table: str, columns: Iterable[str]
) -> frozenset[str]:
    """The `columns` of mask table `table`, as written, that the run passes through: by a
    `passthrough` rule or by no rule.

    Left out: a foreign key column, a column that another rule writes, a column that a `derive`
    makes, and every column of a generated table. `config` is a validated config dict.
    """
    if classify_table_kinds(dict(config)).get(table) != "mask":
        return frozenset()
    origins = ValueOrigins.from_config(config, get_default_registry())
    derived = {
        column
        for entry in config.get("tables") or ()
        if entry.get("name") == table
        for op in entry.get("transforms") or ()
        for column in transform_op_writes(op) or ()
    }
    return frozenset(
        column
        for column in columns
        if column not in derived
        and not origins.is_child_key(table, column)
        and origins.of(table, column).kept  # no rule changed a cell
    )
