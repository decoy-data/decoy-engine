"""Which rows the post-scan leaves out of a column's judgement, because the config says so.

`ValueOrigins` says where a column's values come from, as it does for the check before a run and
for `unmask`. This module turns that into row masks over the tables the gate reads:

- a `when:` column: the rows its condition does not select. The run keeps no record of its row
  masks, so the condition is evaluated again, on the source values it was evaluated on, by the
  function every route uses (`_eval_predicate`, through the chunked route's `when_mask`).
- a child key column: the rows whose source key is not the key of a replaced parent row. An
  orphan key counts as replaced only under `remap`, when the parent column's rule replaces values.
- a column no rule changed: every row.

Anything that cannot be decided leaves the column out, so all of its rows are judged.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine.execution._transforms_gate import transform_bearing_mask_tables
from decoy_engine.execution.native._when_mask import WhenSpec, when_mask
from decoy_engine.expressions._when_parser import parse_when, when_column_refs
from decoy_engine.internal.pandas_compat import exact_int_types_mapper
from decoy_engine.plan.column_access import KeySource, ValueOrigins
from decoy_engine.profiling import KEY_BATCH_ROWS, passes_through
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.verification.postmask import KeptRows

if TYPE_CHECKING:
    from decoy_engine.verification.postmask import TableBatches

__all__ = ["KeptState"]

Column = tuple[str, str]
# A table by name, and the gate's way to open one of its sources (`raw`: before a declared cast).
Reader = Callable[[str], "TableBatches"]
Opener = Callable[[str, Any, bool], "TableBatches"]


class KeptState:
    """One run's left rows. `note_removed` records the rows the run removed, so a mask over the
    source rows can be laid over the output rows."""

    def __init__(self, config: Mapping[str, Any], registry: Any = None) -> None:
        self._config = config
        self._registry = registry
        self._removed: dict[str, set[int]] = {}

    def note_removed(self, table: str, removed: Collection[int]) -> None:
        self._removed.setdefault(table, set()).update(removed)

    def rows(
        self, tables: Collection[str], sources: Mapping[str, Any], opener: Opener, raw: bool
    ) -> dict[Column, KeptRows]:
        """The left rows of every configured column of `tables`, read from `sources` through the
        gate's own opener, so the rows are the ones the gate compares."""
        try:
            resolver = _Replaced(
                ValueOrigins.from_config(self._config, self._registry or get_default_registry()),
                sources,
                lambda name: opener(name, sources[name], raw),
            )
            # A transform can change what a condition reads and which rows there are.
            transformed = set(transform_bearing_mask_tables(self._config))
        except Exception as exc:
            if passes_through(exc):
                raise
            return {}
        kept: dict[Column, KeptRows] = {}
        for table in self._config.get("tables") or ():
            name = table.get("name")
            if name not in tables or name not in sources or name in transformed:
                continue
            for entry in table.get("columns") or ():
                column = entry.get("name")
                try:
                    replaced = resolver.of_column(name, column)
                except Exception as exc:
                    # No class of failure here may pass a row unchecked, so the column is
                    # simply judged in full.
                    if passes_through(exc):
                        raise
                    continue
                if replaced is None or replaced.all():
                    continue
                left = ~replaced
                output = np.delete(left, sorted(self._removed.get(name, ())))
                kept[(name, column)] = KeptRows(source=left, output=output)
        return kept


class _Replaced:
    """Which source rows of a column the config replaces: a boolean array, or None for a column
    whose rows cannot be told apart, which is judged in full."""

    def __init__(self, origins: ValueOrigins, sources: Collection[str], read: Reader) -> None:
        self._origins = origins
        self._sources = sources
        self._read = read
        self._known: dict[Column, np.ndarray | None] = {}

    def of_column(self, table: str, column: str) -> np.ndarray | None:
        """The mask of one configured column; None unless a key or a `when:` decides it."""
        rule = self._origins.row_rule(table, column)
        if rule is None:
            return None
        return self._replaced((table, column))

    def _replaced(self, target: Column) -> np.ndarray | None:
        if target in self._known:
            return self._known[target]
        self._known[target] = None  # a key that leads back to itself is judged in full
        table, column = target
        if table not in self._sources:
            return None
        rows = self._read(table).num_rows
        rule = self._origins.row_rule(table, column)
        if self._origins.of(table, column).kept:
            found: np.ndarray | None = np.zeros(rows, dtype=bool)
        elif rule is None:
            found = None
        elif rule.when is not None:
            found = self._selected(table, column, rule.when)
        else:
            found = self._through_keys(table, rule.keys)
        self._known[target] = found
        return found

    def _selected(self, table: str, column: str, expression: str) -> np.ndarray:
        refs = when_column_refs(parse_when(expression))
        spec = WhenSpec(column, "when", expression, refs)
        source = self._read(table)
        names = [r.column for r in refs]
        masks = [
            when_mask(spec, _table(batch), names, table=table).to_numpy(zero_copy_only=False)
            for batch in source.read(names, KEY_BATCH_ROWS)
        ]
        return _joined(masks, source.num_rows)

    def _through_keys(self, table: str, keys: tuple[KeySource, ...]) -> np.ndarray | None:
        found: np.ndarray | None = None
        for key in keys:
            one = self._through(table, key)
            if one is None:
                return None
            found = one if found is None else found | one
        return found

    def _through(self, table: str, key: KeySource) -> np.ndarray | None:
        """The child rows that take a replaced value through one relationship."""
        if key.parent_table not in self._sources:
            return None
        parent = self._read(key.parent_table)
        replaced = self._replaced((key.parent_table, key.parent_column))
        if replaced is None:
            if self._origins.of(key.parent_table, key.parent_column).kept:
                return None
            replaced = np.ones(parent.num_rows, dtype=bool)
        parents = _keys(parent, key.parent_columns)
        if len(parents) != len(replaced):
            return None
        every = pd.MultiIndex.from_frame(parents)
        changed = every[replaced]
        # A `remap` orphan is masked by the parent column's rule, which `when:` does not gate.
        orphan_replaced = key.policy == "remap" and bool(replaced.any())
        child = self._read(table)
        masks = []
        for batch in child.read(list(key.child_columns), KEY_BATCH_ROWS):
            frame = _frame(batch, key.child_columns)
            values = pd.MultiIndex.from_frame(frame, names=every.names)
            hit = np.asarray(values.isin(changed), dtype=bool)
            if orphan_replaced:
                hit |= ~np.asarray(values.isin(every), dtype=bool)
            # A key with a null part is left to the comparison, which skips null cells.
            hit |= frame.isna().any(axis=1).to_numpy()
            masks.append(hit)
        return _joined(masks, child.num_rows)


def _table(batch: Any) -> Any:
    return pa.Table.from_batches([batch])


def _frame(batch: Any, columns: tuple[str, ...]) -> pd.DataFrame:
    """The key columns as `k0..kn`, integers exact, in the order given."""
    return pd.DataFrame(
        {
            f"k{n}": batch.column(batch.schema.names.index(c)).to_pandas(
                types_mapper=exact_int_types_mapper
            )
            for n, c in enumerate(columns)
        }
    )


def _keys(table: TableBatches, columns: tuple[str, ...]) -> pd.DataFrame:
    frames = [_frame(b, columns) for b in table.read(list(columns), KEY_BATCH_ROWS)]
    if not frames:
        return pd.DataFrame({f"k{n}": [] for n in range(len(columns))})
    return pd.concat(frames, ignore_index=True)


def _joined(masks: list[np.ndarray], rows: int) -> np.ndarray:
    found = np.concatenate(masks) if masks else np.zeros(0, dtype=bool)
    if len(found) != rows:
        raise ValueError("post-scan row mask does not match its table")
    return found.astype(bool)
