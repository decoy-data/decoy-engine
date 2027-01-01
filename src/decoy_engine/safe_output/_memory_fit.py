"""Read the three figures of a memory verdict or notice from a reason record.

The leaf `SafeCount.memory_fit_counts` mints the slots for a listed caller; this module is the one
place that knows which records qualify. The reason identities and the ordered count keys come from
`_capacity.codes`, the same constants the producers use, so a change there reaches the reader at
once. The record type is checked by identity with the public `ReasonRecord`.
"""

from __future__ import annotations

from decoy_engine._capacity.codes import (
    MEMORY_FIT_COUNT_KEYS,
    MEMORY_NOTICE,
    MEMORY_NOTICE_COUNT_KEYS,
    SEQUENTIAL_FIT_REFUSED,
    SEQUENTIAL_FIT_UNVERIFIED,
)
from decoy_engine._safe_text import install_memory_fit_extractor
from decoy_engine.reasons import ReasonRecord

_KEYS = {
    (code.namespace, str(code)): keys
    for code, keys in (
        (SEQUENTIAL_FIT_REFUSED, MEMORY_FIT_COUNT_KEYS),
        (SEQUENTIAL_FIT_UNVERIFIED, MEMORY_FIT_COUNT_KEYS),
        (MEMORY_NOTICE, MEMORY_NOTICE_COUNT_KEYS),
    )
}

_REASONS = frozenset(_KEYS)


def memory_fit_values(record: object) -> tuple[int, int, int] | None:
    """The three figures of a qualifying record, in its registered order, else `None`.

    Each figure must be an exact `int` (not a `bool` or a subclass) that is not negative. There is
    no upper bound: the producer accepts any non-negative integer.
    """
    if type(record) is not ReasonRecord:
        return None
    keys = _KEYS.get((record.namespace, record.code))
    if keys is None:
        return None
    found = dict(record.context.counts)
    first, second, third = (found.get(key) for key in keys)
    if (
        type(first) is int
        and type(second) is int
        and type(third) is int
        and min(first, second, third) >= 0
    ):
        return first, second, third
    return None


install_memory_fit_extractor(memory_fit_values)
