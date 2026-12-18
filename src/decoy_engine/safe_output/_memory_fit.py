"""Read the three byte figures of a memory verdict from a reason record (MEMLIMIT-REFUSE M5e).

The leaf `SafeCount.memory_fit_counts` mints the slots for a listed caller; this module is the one
place that knows which records qualify. The reason identities and the ordered count keys come from
`_capacity.codes`, the same constants the producers use, so a change there reaches the reader at
once. The record type is checked by identity with the public `ReasonRecord`.
"""

from __future__ import annotations

from decoy_engine._capacity.codes import (
    MEMORY_FIT_COUNT_KEYS,
    SEQUENTIAL_FIT_REFUSED,
    SEQUENTIAL_FIT_UNVERIFIED,
)
from decoy_engine._safe_text import install_memory_fit_extractor
from decoy_engine.reasons import ReasonRecord

_REASONS = frozenset(
    {
        (SEQUENTIAL_FIT_REFUSED.namespace, str(SEQUENTIAL_FIT_REFUSED)),
        (SEQUENTIAL_FIT_UNVERIFIED.namespace, str(SEQUENTIAL_FIT_UNVERIFIED)),
    }
)


def memory_fit_values(record: object) -> tuple[int, int, int] | None:
    """The lower bound, budget and host limit of a qualifying record, else `None`.

    Each figure must be an exact `int` (not a `bool` or a subclass) that is not negative. There is
    no upper bound: the producer accepts any non-negative integer.
    """
    if type(record) is not ReasonRecord:
        return None
    if (record.namespace, record.code) not in _REASONS:
        return None
    found = dict(record.context.counts)
    values = [found.get(key) for key in MEMORY_FIT_COUNT_KEYS]
    lower_bound, budget, host_limit = values
    if (
        type(lower_bound) is int
        and type(budget) is int
        and type(host_limit) is int
        and min(lower_bound, budget, host_limit) >= 0
    ):
        return lower_bound, budget, host_limit
    return None


install_memory_fit_extractor(memory_fit_values)
