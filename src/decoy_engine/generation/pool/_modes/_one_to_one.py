"""Keyed one-to-one placement of distinct source values onto distinct pool values.

`place_one_to_one` is open addressing with a keyed insertion order. Each source value has a home
slot (the slot the `reuse` pick gives it). Values claim slots in the order of a keyed tag. A value
whose home slot holds an already claimed pool value walks on to the next free raw slot. It is a
function of the key, the namespace, the raw pool and the set of values, never of row order, row
count or route. Nothing calls it yet; the `unique` and `match_source_cardinality` modes will.
A caller may forbid pool values per key; the walk skips them and a swap resolves the last key.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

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

    `steps` counts parent-link reads, slot takes and forbidden-slot probes, so a test can bound
    the work without a clock.
    """

    def __init__(self, size: int) -> None:
        self._next = list(range(size + 1))  # index `size` is the "no free slot" sentinel
        self._size = size
        self.steps = 0

    @property
    def size(self) -> int:
        """The sentinel returned when no free slot qualifies."""
        return self._size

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

    def first_allowed_from(self, home: int, ids: Sequence[int], forbidden: frozenset[int]) -> int:
        """First free slot from `home` (wrapping) whose pool value is not forbidden.

        A forbidden slot is skipped, never taken, so a later value can still claim it. Returns
        the sentinel `size` when no free slot is allowed.
        """
        slot = self.first_free_from(home)
        if not forbidden:
            return slot
        first = slot
        while slot != self._size and ids[slot] in forbidden:
            slot = self.first_free_from(slot + 1)
            self.steps += 1
            if slot == first:  # went all the way round the free slots
                return self._size
        return slot


class _NoPlacementError(Exception):
    """Raised inside placement when no walk and no swap can seat a value."""

    def __init__(self, key_index: int) -> None:
        super().__init__("no placement")
        self.key_index = key_index


_NO_VALUES: frozenset[int] = frozenset()


def _place_ordered(
    order: Sequence[int],
    home: Sequence[int],
    ids: NDArray[np.intp],
    n_values: int,
    forbidden: Sequence[frozenset[int]] | None = None,
) -> tuple[list[int], int]:
    """Walk `order`, give each value its first allowed free slot, and return slots and steps.

    `forbidden[i]` holds the distinct pool value ids key `i` may not receive. When every free
    value is forbidden for a key, it swaps with a placed key (plan 4.4); `_NoPlacementError` carries
    the key index when no swap works.
    """
    by_value = np.argsort(ids, kind="stable").tolist()
    ends = np.cumsum(np.bincount(ids, minlength=n_values)).tolist()
    ids_list = ids.tolist()
    free = _NextFree(len(ids_list))
    slots = [0] * len(order)
    placed: list[int] = []

    def forb_of(i: int) -> frozenset[int]:
        return _NO_VALUES if forbidden is None else forbidden[i]

    def claim(slot: int) -> None:
        value = ids_list[slot]
        for taken in by_value[ends[value - 1] if value else 0 : ends[value]]:
            free.take(taken)

    def swap(i: int) -> bool:
        # Latest placed key first. It must hold a value `i` may take, and must be able to move.
        forb_i = forb_of(i)
        for u in reversed(placed):
            old = slots[u]
            if ids_list[old] in forb_i:
                continue
            new = free.first_allowed_from(home[u], ids_list, forb_of(u))
            if new == free.size:
                continue
            slots[u] = new
            claim(new)
            slots[i] = old
            return True
        return False

    for i in order:
        slot = free.first_allowed_from(home[i], ids_list, forb_of(i))
        if slot == free.size:
            if not swap(i):
                raise _NoPlacementError(i)
        else:
            slots[i] = slot
            claim(slot)
        placed.append(i)
    return slots, free.steps


def _is_id(v: object) -> bool:
    """A Python int (not bool) of any size, or a NumPy signed or unsigned integer scalar."""
    if isinstance(v, np.integer):
        return np.dtype(type(v)).kind in "iu"
    return isinstance(v, int) and not isinstance(v, bool)


def _forbidden_sets(
    forbidden: Sequence[Iterable[int]] | None, uniq: NDArray[Any], n_keys: int
) -> list[frozenset[int]] | None:
    """Map caller ids (the id space of `slot_value_ids`) to internal distinct ids per key.

    An id that is not in the pool forbids nothing. Returns None when no key forbids a value.
    """
    if forbidden is None:
        return None
    if len(forbidden) != n_keys:
        raise ValueError("forbidden and key_bytes must be equal-length")
    # Exact int lookup: numpy compares mixed uint64 and int64 arrays through float64.
    internal = {int(v): i for i, v in enumerate(uniq.tolist())}
    out: list[frozenset[int]] = []
    for entry in forbidden:
        ids = list(entry)
        if not all(_is_id(v) for v in ids):
            raise ValueError("forbidden ids must be integers")
        out.append(frozenset(internal[int(v)] for v in ids if int(v) in internal))
    return out if any(out) else None


def place_one_to_one(
    mask_key: bytes,
    namespace: str,
    key_bytes: Sequence[bytes],
    home_slots: ArrayLike,
    slot_value_ids: ArrayLike,
    forbidden: Sequence[Iterable[int]] | None = None,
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

    `forbidden[i]`, when given, lists the pool value ids (the id space of `slot_value_ids`) that
    value `i` must not receive. The walk skips a forbidden slot without taking it. If every free
    value is forbidden for a value, it swaps with the latest placed value that can move (plan
    4.4). Refuses with `uniqueness_impossible` when no swap works; the counts are the number of
    values and the pool values that value may take, never a value. With no forbidden ids the
    result is the plain keyed placement.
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
        uniq, ids = np.unique(raw_ids, return_inverse=True)
        ids = ids.astype(np.intp).reshape(-1)
        n_values = int(ids.max()) + 1 if len(ids) else 0
        if len(homes) > n_values:
            raise_uniqueness_impossible(
                needed=len(homes), available=n_values, table=table, column=column, kind=mode
            )
        if not len(homes):
            return np.empty(0, dtype=np.int64)
        forb = _forbidden_sets(forbidden, uniq, len(homes))
        order = _insertion_order(mask_key, namespace, key_bytes)
        stuck: int | None = None
        try:
            slots, _ = _place_ordered(order, homes.tolist(), ids, n_values, forb)
        except _NoPlacementError as err:
            stuck = err.key_index
        if stuck is not None:
            # Raised outside the handler so the error carries no chained context.
            allowed = n_values - (len(forb[stuck]) if forb else 0)
            raise_uniqueness_impossible(
                needed=len(homes), available=allowed, table=table, column=column, kind=mode
            )
        return np.asarray(slots, dtype=np.int64)
    except BaseException:
        del mask_key, key_bytes
        raise
