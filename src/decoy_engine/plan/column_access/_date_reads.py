"""Which source columns a date strategy reads (DATE-RANGE-SENTINEL S5a, section 4.4b).

One classifier, `date_strategy_columns`, decides the set from entries of one shape. Two thin
views feed it: the config view reads the raw `columns` of a config table entry (the declaration
gate uses it), and the plan view reads the compiled plan's column seeds (the ingest guard uses
it). Both give the same set for the same config.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from decoy_engine.plan.column_access._anchors import windowed_date_anchor
from decoy_engine.plan.column_access._declarations import provider_is_composite
from decoy_engine.transforms.date_preserve import STRATEGIES

# One column entry: (name, strategy, provider, provider_config).
DateEntry = tuple[Any, Any, Any, Mapping[str, Any] | None]


def date_strategy_columns(entries: Iterable[DateEntry], registry: Any) -> frozenset[str]:
    """The columns a date strategy reads. A composite provider is never a date read; a scalar
    `date_shift` or `bucket_perturb` reads its own column; `windowed_date` reads its anchor."""
    reads: set[str] = set()
    for name, strategy, provider, provider_config in entries:
        if provider_is_composite(provider, registry):
            continue
        if strategy in STRATEGIES and isinstance(name, str):
            reads.add(name)
        elif strategy == "windowed_date":
            anchor = windowed_date_anchor(provider_config)
            if anchor is not None:
                reads.add(anchor)
    return frozenset(reads)


def config_date_reads(table_entry: Mapping[str, Any], registry: Any) -> frozenset[str]:
    """`date_strategy_columns` over the `columns` of one raw config table entry."""
    columns = [c for c in table_entry.get("columns") or [] if isinstance(c, Mapping)]
    return date_strategy_columns(
        ((c.get("name"), c.get("strategy"), c.get("provider"), _config(c)) for c in columns),
        registry,
    )


def plan_date_reads(plan: Any, table: str, registry: Any) -> frozenset[str]:
    """`date_strategy_columns` over the column seeds of `table` in a compiled plan."""
    per_table = dict(plan.seed_envelope.per_table)
    seeds = per_table[table].per_column if table in per_table else ()
    return date_strategy_columns(
        ((n, s.strategy, s.provider, dict(s.provider_config)) for n, s in seeds), registry
    )


def _config(column: Mapping[str, Any]) -> Mapping[str, Any] | None:
    pc = column.get("provider_config")
    return pc if isinstance(pc, Mapping) else None


__all__ = ["DateEntry", "config_date_reads", "date_strategy_columns", "plan_date_reads"]
