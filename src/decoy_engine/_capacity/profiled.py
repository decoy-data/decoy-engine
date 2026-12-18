"""When a profile's distinct count proves that a keyed column cannot fit its pool.

A profile counts RAW distinct values of the whole column. The sampler counts distinct KEYS
(`faker_key_bytes`) of the rows the rule selects, so the profile count is only an upper bound on the
keys of a text column (a composed and a decomposed accent are two strings and one key) and of a
rule gated by `when:` (it selects a subset). Refusing at compile on an upper bound would refuse a
pool that fits, so the compile checks refuse only when the count is also a lower bound: the rule
selects every row, and equal keys mean equal values for the column's type (integer, float and
boolean values; a null or NaN is excluded on both sides). Every other column defers to the sampler,
which checks the built pool against the real keys before any output.

Both compile checks (`plan._checks`, `generation.pool._validate`) ask `profile_proves_keyed_overflow`,
so they cannot disagree. A foundation leaf: it imports only the arithmetic of this package.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from decoy_engine._capacity import keyed_set_exceeds_pool

__all__ = ["exact_profiled_columns", "profile_proves_keyed_overflow"]

# `ColumnProfile.dtype` is `str(series.dtype)`: `int64`, `Int64`, `int64[pyarrow]`, `float64`,
# `bool`, `boolean`, or a database label such as `bigint`.
_VALUE_KEYED_DTYPE = re.compile(
    r"u?int(8|16|32|64)?|integer|bigint|smallint|tinyint|float(16|32|64)?|double|bool(ean)?"
)


def _keys_equal_values(dtype: str) -> bool:
    return _VALUE_KEYED_DTYPE.fullmatch(dtype.lower().split("[", 1)[0].strip()) is not None


def exact_profiled_columns(profile: Any) -> dict[tuple[str, str], tuple[int, str]]:
    """`(table, column) -> (distinct_count, dtype)` for each column whose count is exact.

    A missing profile, a sampled column and a column without a count are left out: they defer.
    """
    return {
        (table.name, col.name): (col.distinct_count, str(col.dtype))
        for table in getattr(profile, "tables", ())
        for col in getattr(table, "columns", ())
        if col.distinct_count is not None and not col.sampled
    }


def profile_proves_keyed_overflow(
    column: Mapping[str, Any],
    *,
    distinct_count: int,
    dtype: str,
    pool_size: int,
    gated: bool,
) -> bool:
    """True only when the exact profile count proves the keyed set cannot fit the pool.

    `column` carries `cardinality_mode` and `scale`; `gated` is whether the rule has a `when:`.
    """
    if gated or not _keys_equal_values(dtype):
        return False
    return keyed_set_exceeds_pool(
        column.get("cardinality_mode", "reuse"), column.get("scale"), distinct_count, pool_size
    )
