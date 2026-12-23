"""The keyed cardinality modes of the faker pool: `unique`, `match_source_cardinality` and scale.

Every value-keyed masking rule draws a pool slot from the mask key and the source value. This
module holds what the three set-level modes add to that pick, and the one place the distinct source
values are counted:

- `distinct_sources` finds the distinct non-null source values by their `faker_key_bytes`, keeps
  one typed representative per key and maps each row back to its value.
- `mode_slots` turns the corrected home slots of those values into the delivered slots. `unique`
  and `match_source_cardinality` go to `place_one_to_one` (one pool value per source value), with
  the pool values each source value may not receive. A scale mode keeps the fixed draws and
  refuses a set the pool cannot hold, before any output.
- `sample_keyed` is the one keyed pick for every mode. Its index draw goes through `keyed_slots`
  (the no-own-value rule), so no pooled value a row already holds is delivered to that row.

The sampler injects its checked batch index draw as `derive_slots`, so this package never imports
the sampler. Errors carry the table, the column, the mode and counts only: never a source value, a
pool value or key material.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from decoy_engine import reasons
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.generation.pool._cardinality import CardinalityMode
from decoy_engine.generation.pool._errors import (
    raise_own_value_refusal,
    raise_uniqueness_impossible,
)
from decoy_engine.generation.pool._keyed_draw import refuse_mixed_key_column
from decoy_engine.generation.pool._modes._one_to_one import place_one_to_one
from decoy_engine.generation.pool._own_value import SlotSet, keyed_slots, value_set_of
from decoy_engine.internal.cell_codes import cell_key
from decoy_engine.internal.own_value import own_value_rows
from decoy_engine.internal.row_select import take_rows

if TYPE_CHECKING:
    from decoy_engine.generation.pool._value_pool import ValuePool

__all__ = ["DistinctSources", "distinct_sources", "mode_slots", "sample_keyed", "scale_target"]


@dataclass(frozen=True)
class DistinctSources:
    """The distinct non-null source values of one column, in byte order of their keys.

    `key_bytes[i]` and `representatives.iloc[i]` describe distinct value `i`. A representative is
    a row of the source column, so it keeps the source dtype. `value_of_row[j]` is
    the distinct value of the `j`-th non-null row, which sits at `positions[j]` of the column.
    """

    key_bytes: list[bytes]
    representatives: pd.Series
    # Per distinct value, the other typed spellings that share its key bytes (a composed and a
    # decomposed accent). The own-value rule excludes every one of them for the value's draw.
    spellings: list[list[object]]
    value_of_row: NDArray[np.intp]
    positions: NDArray[np.intp]
    rows: int

    def gather(self, values_per_distinct: NDArray[np.object_]) -> pd.Series:
        """One output per row: the value of the row's distinct source, null where the source was."""
        out = np.full(self.rows, pd.NA, dtype=object)
        if len(self.positions):
            out[self.positions] = values_per_distinct[self.value_of_row]
        return pd.Series(out)


# Dtype kinds whose factorize hash table is exact for the faker key: integer, unsigned, float,
# bool, timedelta and datetime. Every other dtype (object, string, categorical) is grouped by key.
_EXACT_HASH_KINDS = "iufbmM"


def distinct_sources(source: pd.Series) -> DistinctSources:
    """The distinct non-null values of `source`, counted by their `faker_key_bytes`.

    The count is over the keys the draw uses, never over Python equality: `Decimal("1.0")` and
    `Decimal("1.00")` are equal but keyed apart. One key gets one draw, so that draw must be
    cleared against every form of the key that the own-value check tells apart (a UTC and a Paris
    timestamp of one instant, a composed and a decomposed accent). Those are the cells whose
    `cell_key` differs, or that have none (`cell_key` is None: never merged). The forms of a key are
    put in a fixed order and the first is its representative, so the row order cannot change the
    set. A column of an exact-hash dtype holds one declared type, so merging its equal values first
    changes no spelling; it feeds the same loop. Text columns never take that pass: a string hash
    table can merge strings with an embedded NUL.
    """
    positions = np.flatnonzero(source.notna().to_numpy())
    nonnull = source.iloc[positions]
    if getattr(nonnull.dtype, "kind", "O") in _EXACT_HASH_KINDS:
        codes, uniques = pd.factorize(nonnull)
        cells, back = uniques.tolist(), codes
        # The first non-null row of each factorized value: the row a typed form is read from.
        first_row = np.unique(codes, return_index=True)[1]
    else:
        cells = nonnull.tolist()
        back = None
        first_row = np.arange(len(cells), dtype=np.intp)
    # Each form keeps the POSITION of its row in `source`. Representatives and spellings are
    # selected from the original typed column by that position, never rebuilt from Python values,
    # so a float32 or a zoned timestamp keeps the width and zone the own-value check parses.
    at_row = positions[first_row]
    key_of: dict[bytes, int] = {}
    forms: list[list[tuple[object, int]]] = []
    seen: list[set[object]] = []
    index_of_cell = np.empty(len(cells), dtype=np.intp)
    for at, cell in enumerate(cells):
        index = key_of.setdefault(faker_key_bytes(cell), len(key_of))
        form = cell_key(cell)
        if index == len(forms):
            forms.append([(cell, int(at_row[at]))])
            seen.append(set() if form is None else {form})
        elif form is None or form not in seen[index]:
            forms[index].append((cell, int(at_row[at])))
            if form is not None:
                seen[index].add(form)
        index_of_cell[at] = index
    # The draw must be a function of the set of keys and of the forms of each key, never of the
    # order the rows came in: the own-value comparison reads the cells as one column, and a column
    # of mixed forms is typed by its first cell. So keys go in byte order and the forms of a key in
    # a fixed text order, and the first form is the representative.
    keys = list(key_of)
    by_key = sorted(range(len(forms)), key=lambda i: keys[i])
    rank = np.empty(len(forms), dtype=np.intp)
    rank[by_key] = np.arange(len(forms), dtype=np.intp)
    ordered = [sorted(forms[i], key=lambda f: (type(f[0]).__name__, repr(f[0]))) for i in by_key]
    first_at = np.array([group[0][1] for group in ordered], dtype=np.intp)
    index_of_cell = rank[index_of_cell]
    return DistinctSources(
        key_bytes=[keys[i] for i in by_key],
        representatives=take_rows(source, first_at),
        spellings=[[source.iloc[at] for _, at in group[1:]] for group in ordered],
        value_of_row=index_of_cell if back is None else index_of_cell[back],
        positions=positions,
        rows=len(source),
    )


def scale_target(distinct: int, scale: float) -> int:
    """The distinct pool values a scale mode may deliver: the source count times the scale."""
    return max(1, round(distinct * scale))


def _slot_value_ids(pool_values: NDArray[np.object_]) -> NDArray[np.intp]:
    """The id of the distinct pool value at each raw slot (the pool can repeat a value)."""
    codes, _ = pd.factorize(pool_values)
    return np.asarray(codes, dtype=np.intp)


def mode_slots(
    mode: CardinalityMode,
    *,
    mask_key: bytes,
    namespace: str,
    distinct: DistinctSources,
    home_slots: NDArray[np.int64],
    forbidden: Sequence[NDArray[np.int64]],
    pool_values: NDArray[np.object_],
    scale: float,
    table: str | None = None,
    column: str | None = None,
) -> NDArray[np.int64]:
    """One raw pool slot per distinct source value, or the refusal that stops the run.

    `home_slots[i]` is the slot the plain `reuse` pick gives value `i`, already moved off the
    value's own pool value. `forbidden[i]` lists the raw slots that hold a pool value value `i`
    may not receive (its own value and its other spellings). `unique` and
    `match_source_cardinality` place the values one to one, so the delivered distinct count equals
    the source count. A scale mode keeps the home slots and checks them: at or above 1 every value
    needs its own pool value, below 1 the drawn pool values may not exceed the target.
    """
    try:
        count = len(distinct.key_bytes)
        if not count:
            return np.empty(0, dtype=np.int64)
        kind = mode.value
        ids = _slot_value_ids(pool_values)
        if mode in (CardinalityMode.UNIQUE, CardinalityMode.MATCH_SOURCE_CARDINALITY):
            return place_one_to_one(
                mask_key,
                namespace,
                distinct.key_bytes,
                home_slots,
                ids,
                [ids[slots] for slots in forbidden],
                table=table,
                column=column,
                mode=kind,
            )
        drawn = len(np.unique(ids[home_slots]))
        if scale >= 1:
            if drawn != count:
                raise_uniqueness_impossible(
                    needed=count, available=drawn, table=table, column=column, kind=kind
                )
        elif drawn > scale_target(count, scale):
            raise_uniqueness_impossible(
                needed=drawn,
                available=scale_target(count, scale),
                table=table,
                column=column,
                kind=kind,
            )
        return home_slots
    except BaseException:
        del mask_key
        raise


def sample_keyed(
    pool: ValuePool,
    source: pd.Series,
    mode: CardinalityMode,
    *,
    mask_key: bytes,
    namespace: str,
    scale: float,
    derive_slots: Callable[..., NDArray[np.int64]],
    table: str | None = None,
    column: str | None = None,
) -> pd.Series:
    """One pool value per row of `source` under a keyed mode; null stays null.

    Every mode asks `keyed_slots` for its slots, so a row never receives its own value. `reuse`
    draws for each non-null row. The set modes draw for each distinct source value (with its
    other spellings excluded too), then place or check the corrected slots. A batch with no
    non-null row returns all null without a draw, on every mode.

    `derive_slots(values, seed=, namespace=, pool_size=)` is the sampler's checked batch pick,
    passed in so this package does not import the sampler.
    """
    try:
        refuse_mixed_key_column(source.dropna())
        reuse = mode is CardinalityMode.REUSE
        rows = np.flatnonzero(source.notna().to_numpy())
        distinct = None if reuse else distinct_sources(source)
        draw_source = (
            source.iloc[rows].reset_index(drop=True)
            if distinct is None
            else distinct.representatives
        )

        def _draw(pos: NDArray[np.int64], suffix: str, size: int) -> NDArray[np.int64]:
            return derive_slots(
                draw_source.iloc[pos], seed=mask_key, namespace=namespace + suffix, pool_size=size
            )

        if not len(draw_source):
            return pd.Series(np.full(len(source), pd.NA, dtype=object))
        values = value_set_of(pool)
        if distinct is None:
            slots = keyed_slots(draw_source, values, draw=_draw, table=table, column=column)
        else:
            if not isinstance(values, SlotSet):
                raise TypeError("a pooled draw needs the pool's slot set")
            homes, forbidden = keyed_slots(
                draw_source,
                values,
                draw=_draw,
                source_groups=distinct.spellings,
                table=table,
                column=column,
            )
            slots = mode_slots(
                mode,
                mask_key=mask_key,
                namespace=namespace,
                distinct=distinct,
                home_slots=homes,
                forbidden=forbidden,
                pool_values=pool.values,
                scale=scale,
                table=table,
                column=column,
            )
        selected = pool.values[slots]
        if distinct is None:
            # Built as a list, as the sampler always did, so a null-free integer or boolean pool
            # gives a typed Series and a column with nulls stays object.
            result: list[object] = [pd.NA] * len(source)
            for at, value in zip(rows.tolist(), selected, strict=True):
                result[at] = value
            return pd.Series(result)
        # The last word on the real rows, in delivery order: placement moves values after the
        # draw, so the delivered column is asked about once more.
        delivered = pd.Series(selected[distinct.value_of_row], dtype=object)
        if bool(np.any(own_value_rows(source.iloc[rows].reset_index(drop=True), delivered))):
            raise_own_value_refusal(
                reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN, table=table, column=column
            )
        return distinct.gather(selected)
    except BaseException:
        del mask_key
        raise
