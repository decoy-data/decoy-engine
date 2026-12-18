"""The keyed cardinality modes of the faker pool: `unique`, `match_source_cardinality` and scale.

Every value-keyed masking rule draws a pool slot from the mask key and the source value. This
module holds what the three set-level modes add to that pick, and the one place the distinct source
values are counted:

- `distinct_sources` finds the distinct non-null source values by their `faker_key_bytes`, keeps
  one typed representative per key and maps each row back to its value.
- `keyed_slots` turns the keyed home slots of those values into the delivered slots. `unique` and
  `match_source_cardinality` go to `place_one_to_one` (one pool value per source value). A scale
  mode keeps the fixed draws and refuses a set the pool cannot hold, before any output.

The sampler computes the home slots (`derive_pool_indices`) between the two calls and passes them
in, so this package never imports the sampler. Errors carry the table, the column, the mode and
counts only: never a source value, a pool value or key material.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.generation.pool._cardinality import CardinalityMode
from decoy_engine.generation.pool._errors import raise_uniqueness_impossible
from decoy_engine.generation.pool._keyed_draw import refuse_mixed_key_column
from decoy_engine.generation.pool._modes._one_to_one import place_one_to_one

__all__ = ["DistinctSources", "distinct_sources", "keyed_slots", "sample_keyed", "scale_target"]


@dataclass(frozen=True)
class DistinctSources:
    """The distinct non-null source values of one column, in first-seen order.

    `key_bytes[i]` and `representatives.iloc[i]` describe distinct value `i`. `value_of_row[j]` is
    the distinct value of the `j`-th non-null row, which sits at `positions[j]` of the column.
    """

    key_bytes: list[bytes]
    representatives: pd.Series
    value_of_row: NDArray[np.intp]
    positions: NDArray[np.intp]
    rows: int

    def gather(self, values_per_distinct: NDArray[np.object_]) -> pd.Series:
        """One output per row: the value of the row's distinct source, null where the source was."""
        out = np.full(self.rows, pd.NA, dtype=object)
        if len(self.positions):
            out[self.positions] = values_per_distinct[self.value_of_row]
        return pd.Series(out)


def distinct_sources(source: pd.Series) -> DistinctSources:
    """The distinct non-null values of `source`, counted by their `faker_key_bytes`.

    Equal values are merged first (the cheap pass); two values that share key bytes (a composed
    and a decomposed accent, which Unicode normalization makes one key) are then merged by those
    bytes, so the count is over keys, not over Python equality.
    """
    positions = np.flatnonzero(source.notna().to_numpy())
    nonnull = source.iloc[positions]
    codes, uniques = pd.factorize(nonnull)
    key_of: dict[bytes, int] = {}
    first_unique: list[int] = []
    distinct_of_unique: list[int] = []
    for u, value in enumerate(uniques.tolist()):
        index = key_of.setdefault(faker_key_bytes(value), len(key_of))
        if index == len(first_unique):
            first_unique.append(u)
        distinct_of_unique.append(index)
    representatives = pd.Series(uniques[first_unique]).reset_index(drop=True)
    return DistinctSources(
        key_bytes=list(key_of),
        representatives=representatives,
        value_of_row=np.asarray(distinct_of_unique, dtype=np.intp)[codes],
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


def keyed_slots(
    mode: CardinalityMode,
    *,
    mask_key: bytes,
    namespace: str,
    distinct: DistinctSources,
    home_slots: NDArray[np.int64],
    pool_values: NDArray[np.object_],
    scale: float,
    table: str | None = None,
    column: str | None = None,
) -> NDArray[np.int64]:
    """One raw pool slot per distinct source value, or the refusal that stops the run.

    `home_slots[i]` is the slot the plain `reuse` pick gives value `i`. `unique` and
    `match_source_cardinality` place the values one to one, so the delivered distinct count equals
    the source count. A scale mode keeps the home slots and checks them: at or above 1 every value
    needs its own pool value, below 1 the drawn pool values may not exceed the target.
    """
    try:
        count = len(distinct.key_bytes)
        if not count:
            return np.empty(0, dtype=np.int64)
        kind = mode.value
        if not len(pool_values):
            raise_uniqueness_impossible(
                needed=count, available=0, table=table, column=column, kind=kind
            )
        ids = _slot_value_ids(pool_values)
        if mode in (CardinalityMode.UNIQUE, CardinalityMode.MATCH_SOURCE_CARDINALITY):
            return place_one_to_one(
                mask_key,
                namespace,
                distinct.key_bytes,
                home_slots,
                ids,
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
    pool_values: NDArray[np.object_],
    source: pd.Series,
    mode: CardinalityMode,
    *,
    mask_key: bytes,
    namespace: str,
    scale: float,
    derive_homes: Callable[..., NDArray[np.int64]],
    table: str | None = None,
    column: str | None = None,
) -> pd.Series:
    """One pool value per row of `source` under a keyed set-level mode; null stays null.

    `derive_homes(values, seed=, namespace=, pool_size=)` is the sampler's checked batch pick,
    passed in so this package does not import the sampler.
    """
    try:
        refuse_mixed_key_column(source.dropna())
        distinct = distinct_sources(source)
        homes = (
            derive_homes(
                distinct.representatives,
                seed=mask_key,
                namespace=namespace,
                pool_size=len(pool_values),
            )
            if distinct.key_bytes and len(pool_values)
            else np.zeros(len(distinct.key_bytes), dtype=np.int64)
        )
        slots = keyed_slots(
            mode,
            mask_key=mask_key,
            namespace=namespace,
            distinct=distinct,
            home_slots=homes,
            pool_values=pool_values,
            scale=scale,
            table=table,
            column=column,
        )
        return distinct.gather(pool_values[slots])
    except BaseException:
        del mask_key
        raise
