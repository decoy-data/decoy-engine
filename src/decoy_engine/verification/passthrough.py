"""Which of the columns a run writes go out unmasked, as `ValueOrigins` says."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from decoy_engine.config import classify_table_kinds
from decoy_engine.plan.column_access import ValueOrigins
from decoy_engine.providers_v2 import get_default_registry


def passthrough_columns(
    config: Mapping[str, Any], table: str, columns: Iterable[str], registry: Any = None
) -> frozenset[str]:
    """The `columns` of mask table `table`, as written, that go out unmasked: by a `passthrough`
    rule or by no rule, a column that a `derive` makes among them.

    A foreign key column counts when the key it copies goes out unmasked. Left out: a column that
    another rule writes, a key that a masked parent key reaches (also an orphan kept beside it),
    and every column of a generated table. `config` is a validated config dict; `registry` is the
    run's provider registry (the default one when omitted).
    """
    if classify_table_kinds(dict(config)).get(table) != "mask":
        return frozenset()
    origins = ValueOrigins.from_config(config, registry or get_default_registry())
    return frozenset(
        column
        for column in columns
        if (origin := origins.of(table, column)).kept  # no rule changed a cell
        and not origin.may_hold_parent_value  # nor does a masked parent key reach it
    )
