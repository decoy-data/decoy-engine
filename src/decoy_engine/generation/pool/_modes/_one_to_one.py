"""Keyed one-to-one placement of distinct source values onto distinct pool values.

`place_one_to_one` is open addressing with a keyed insertion order. Each source value has a home
slot (the slot the `reuse` pick gives it). Values claim slots in the order of a keyed tag. A value
whose home slot holds an already claimed pool value walks on to the next free raw slot. It is a
function of the key, the namespace, the raw pool and the set of values, never of row order, row
count or route. Nothing calls it yet; the `unique` and `match_source_cardinality` modes will.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from numpy.typing import ArrayLike, NDArray

from decoy_engine.determinism._derive import DeriveContext, check_seed_and_namespace
from decoy_engine.generation.pool._errors import raise_uniqueness_impossible

ORDER_NAMESPACE = "faker/one-to-one-order"


def _frame(namespace: str) -> bytes:
    raw = namespace.encode("utf-8")
    return len(raw).to_bytes(4, "big") + raw


def _insertion_order(mask_key: bytes, namespace: str, key_bytes: Sequence[bytes]) -> list[int]:
    # The key and the source bytes are dropped from this frame on any failure, as `derive` does.
    try:
        prefix = _frame(namespace)
        ctx = DeriveContext.for_column(mask_key, ORDER_NAMESPACE)
        tags = list(ctx.derive_sources(ORDER_NAMESPACE, (prefix + kb for kb in key_bytes)))
        return sorted(range(len(tags)), key=lambda i: (tags[i], key_bytes[i]))
    except BaseException:
        del mask_key, key_bytes
        raise


class _NextFree:
    """Next free raw slot at or after a position, with path compression.

    `steps` counts parent-link reads and slot takes, so a test can bound the work without a clock.
    """

    def __init__(self, size: int) -> None:
        self._next = list(range(size + 1))  # index `size` is the "no free slot" sentinel
        self._size = size
        self.steps = 0

    def find(self, start: int) -> int:
        nxt = self._next
        root = start
        while nxt[root] != root:
            root = nxt[root]
            self.steps += 1
        while nxt[start] != root:
            nxt[start], start = root, nxt[start]
        return root

    def take(self, slot: int) -> None:
        self._next[slot] = slot + 1
        self.steps += 1

    def first_free_from(self, home: int) -> int:
        slot = self.find(home)
        return self.find(0) if slot == self._size else slot


def _place_ordered(
    order: Sequence[int], home: Sequence[int], ids: NDArray[np.intp], n_values: int
) -> tuple[list[int], int]:
    """Walk `order`, give each value its first free slot, and return the slots and step count."""
    by_value = np.argsort(ids, kind="stable").tolist()
    ends = np.cumsum(np.bincount(ids, minlength=n_values)).tolist()
    ids_list = ids.tolist()
    free = _NextFree(len(ids_list))
    slots = [0] * len(order)
    for i in order:
        slot = free.first_free_from(home[i])
        slots[i] = slot
        value = ids_list[slot]
        for taken in by_value[ends[value - 1] if value else 0 : ends[value]]:
            free.take(taken)
    return slots, free.steps


def place_one_to_one(
    mask_key: bytes,
    namespace: str,
    key_bytes: Sequence[bytes],
    home_slots: ArrayLike,
    slot_value_ids: ArrayLike,
    *,
    table: str | None = None,
    column: str | None = None,
    mode: str | None = None,
) -> NDArray[np.int64]:
    """Return one raw pool slot per distinct source value, no two holding the same pool value.

    `key_bytes[i]` and `home_slots[i]` describe distinct source value `i`; the result keeps that
    order. `slot_value_ids[s]` is the id of the distinct pool value at raw slot `s`. A value whose
    home slot holds a pool value nobody claimed earlier keeps that slot. Refuses with
    `uniqueness_impossible` when there are more source values than distinct pool values; the
    error names only the table, column, mode and counts.
    """
    try:
        check_seed_and_namespace(len(mask_key), namespace)
        homes = np.asarray(home_slots, dtype=np.int64)
        raw_ids = np.asarray(slot_value_ids)
        if homes.ndim != 1 or len(homes) != len(key_bytes) or raw_ids.ndim != 1:
            raise ValueError("home_slots and key_bytes must be equal-length 1-d inputs")
        if raw_ids.dtype.kind not in "iu":
            raise ValueError("slot_value_ids must be an integer array")
        if len(homes) and (int(homes.min()) < 0 or int(homes.max()) >= len(raw_ids)):
            raise ValueError("a home slot is outside the pool")
        _, ids = np.unique(raw_ids, return_inverse=True)
        ids = ids.astype(np.intp).reshape(-1)
        n_values = int(ids.max()) + 1 if len(ids) else 0
        if len(homes) > n_values:
            raise_uniqueness_impossible(
                needed=len(homes), available=n_values, table=table, column=column, kind=mode
            )
        if not len(homes):
            return np.empty(0, dtype=np.int64)
        order = _insertion_order(mask_key, namespace, key_bytes)
        slots, _ = _place_ordered(order, homes.tolist(), ids, n_values)
        return np.asarray(slots, dtype=np.int64)
    except BaseException:
        del mask_key, key_bytes
        raise
