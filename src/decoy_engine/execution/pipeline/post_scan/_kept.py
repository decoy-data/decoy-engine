"""Which rows the post-scan leaves out of a column's judgement, because the config says so.

`ValueOrigins` says where a column's values come from, as it does for the check before a run and
for `unmask`. This module turns that into row masks over the tables the gate reads:

- a column with its own `when:`: the rows its condition does not select. The run keeps no record
  of its row masks, so the condition is evaluated again, on the source values it was evaluated on,
  by the function every route uses (`_eval_predicate`, through the chunked route's `when_mask`).
- a child key column whose whole chain keeps every row: every row. This is decided by the rules
  alone, with no read of any key.

Every other child key is judged in full: a chain that replaces some or all rows, a `when:` above
it, a key of several columns that holds a null, a parent the gate has no source for. A table with
transforms, there or up the chain, is not decided either.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa

from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables
from decoy_engine.execution.native._when_mask import WhenSpec, when_mask
from decoy_engine.expressions._when_parser import parse_when, when_column_refs
from decoy_engine.plan.column_access import RowRule, ValueOrigins
from decoy_engine.profiling import KEY_BATCH_ROWS, passes_through
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.verification.postmask import KeptRows

if TYPE_CHECKING:
    from decoy_engine.execution.pipeline.post_scan._sources import GateSources
    from decoy_engine.verification.postmask import TableBatches

__all__ = ["KeptState"]

Column = tuple[str, str]
# The gate's way to open one of its sources (`raw`: before a declared cast).


class KeptState:
    """One run's left rows. `note_removed` records the rows the run removed, so a mask over the
    source rows can be laid over the output rows."""

    def __init__(self, config: Mapping[str, Any], registry: Any = None) -> None:
        self._config = config
        self._registry = registry
        self._removed: dict[str, set[int]] = {}

    def note_removed(self, table: str, removed: Collection[int]) -> None:
        self._removed[table] = self._removed.get(table, set()) | set(removed)

    def removed(self) -> Mapping[str, set[int]]:
        """The rows the run removed from each output table after masking."""
        return self._removed

    def rows(
        self, tables: Collection[str], sources: Mapping[str, Any], reads: GateSources
    ) -> dict[Column, KeptRows]:
        """The left rows of every configured column of `tables` that has them, read from
        `sources` through the gate's own opener, so the rows are the ones the gate compares."""
        transformed = self._transformed()
        if transformed is None:
            return {}
        kept: dict[Column, KeptRows] = {}
        for table in self._config.get("tables") or ():
            name = table.get("name")
            if name not in tables or name not in sources or name in transformed:
                continue
            kept.update(
                self._table_rows(
                    table,
                    reads.batches(name, sources[name]),
                    partial(reads.null_free, name, sources[name]),
                    set(sources),
                    transformed,
                    sorted(self._removed.get(name, ())),
                )
            )
        return kept

    def rows_of_table(
        self,
        name: str,
        source: TableBatches,
        removed: Sequence[int],
        known: Collection[str],
    ) -> dict[Column, KeptRows]:
        """`rows` for one table a route hands over with the source it masked (typed, after its own
        transforms) and the positions of it the run removed. That source is the one row selection,
        so the table's own transforms exclude nothing; a table up a chain still does."""
        transformed = self._transformed()
        if transformed is None:
            return {}
        table = next((t for t in self._config.get("tables") or () if t.get("name") == name), None)
        if table is None:
            return {}
        return self._table_rows(
            table,
            source,
            partial(batches_null_free, source),
            set(known),
            transformed - {name},
            list(removed),
        )

    def _transformed(self) -> set[str] | None:
        try:
            # A transform can change what a condition reads and which rows there are.
            return set(transform_bearing_mask_tables(self._config))
        except Exception as exc:
            if passes_through(exc):
                raise
            return None

    def _table_rows(
        self,
        table: Mapping[str, Any],
        source: TableBatches,
        null_free: Callable[[Sequence[str]], bool],
        known: Collection[str],
        transformed: Collection[str],
        removed: list[int],
    ) -> dict[Column, KeptRows]:
        try:
            origins = ValueOrigins.from_config(
                self._config, self._registry or get_default_registry()
            )
        except Exception as exc:
            if passes_through(exc):
                raise
            return {}
        name = str(table.get("name"))
        kept: dict[Column, KeptRows] = {}
        for entry in table.get("columns") or ():
            column = entry.get("name")
            try:
                rule = origins.row_rule(name, column)
                if rule is None:
                    continue
                if rule.when is not None:
                    left = partial(_left_by_condition, source, column, rule.when)
                elif any(t in transformed or t not in known for t, _ in rule.above):
                    continue
                elif rule.gated_above is not None:
                    kept[(name, column)] = KeptRows(parent=".".join(rule.gated_above))
                    continue
                elif _kept_whole(origins, rule, (name, column), null_free):
                    left = partial(np.ones, source.num_rows, dtype=bool)
                else:
                    continue
                kept[(name, column)] = KeptRows(partial(_both_sides, left, removed))
            except Exception as exc:
                # No class of failure here may pass a row unchecked, so the column is
                # simply judged in full.
                if passes_through(exc):
                    raise
        return kept


def batches_null_free(source: TableBatches, columns: Sequence[str]) -> bool:
    """Whether `columns` of `source` hold no null."""
    return not any(
        batch.column(i).null_count
        for batch in source.read(columns, KEY_BATCH_ROWS)
        for i in range(batch.num_columns)
    )


def _both_sides(
    left: Callable[[], np.ndarray], removed: list[int]
) -> tuple[np.ndarray, np.ndarray]:
    """The left rows over the source, the rows the run removed marked too, and over the output,
    without them."""
    over_source = left()
    stayed = np.ones(len(over_source), dtype=bool)
    stayed[removed] = False
    return over_source | ~stayed, over_source[stayed]


def _left_by_condition(source: TableBatches, column: str, expression: str) -> np.ndarray:
    return ~_selected(source, column, expression)


def _kept_whole(
    origins: ValueOrigins, rule: RowRule, target: Column, null_free: Callable[[Sequence[str]], bool]
) -> bool:
    """Whether no rule up the chain changes a row. A key of several columns is written as null
    wherever one part is null, so it also needs a source that is known to hold none."""
    origin = origins.of(*target)
    if not rule.above or not origin.kept:
        return False
    if not origin.null_loses_key:
        return True
    return null_free(rule.key_columns)


def _selected(source: TableBatches, column: str, expression: str) -> np.ndarray:
    """The rows the condition selects. The one call of the run's predicate here."""
    refs = when_column_refs(parse_when(expression))
    spec = WhenSpec(column, "when", expression, refs)
    names = list(dict.fromkeys(r.column for r in refs))
    masks = [
        when_mask(spec, pa.Table.from_batches([batch]), names, table=source.name).to_numpy(
            zero_copy_only=False
        )
        for batch in source.read(names, KEY_BATCH_ROWS)
    ]
    found = np.concatenate(masks) if masks else np.zeros(0, dtype=bool)
    if len(found) != source.num_rows:
        raise ValueError("post-scan row mask does not match its table")
    return found.astype(bool)
