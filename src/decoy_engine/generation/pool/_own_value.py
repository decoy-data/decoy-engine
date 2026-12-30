"""The keyed draw that never returns the row's own source value (NO-OWN-VALUE).

A masking draw picks a slot of a replacement set from the keyed bits of the source value. When
that slot holds the row's own value, `keyed_slots` takes a second keyed draw over the slots that
are left and maps it past the excluded ones (`nth_allowed_slot`). A slot that was already allowed
keeps its first index, so a row that was never at risk keeps its output.

"Own value" is `internal.own_value.own_value_rows`: both leak checks, and one text in another
letter case or spacing. A small
replacement set (at most `SMALL_DOMAIN_MAX` canonical keys) is first checked against the keys:
the union is not transitive, so a set where key equality and the checks disagree is refused before
anything is drawn. A large set excludes pair by pair. Whatever the candidates were, every pick is
then cleared by one call of `own_value_rows` on the real source and the delivered column.

Two kinds of set exist: `SlotSet`, held in memory (a pool, an element tuple, a composite slot
array), and `IntRange`, an integer range that is never expanded.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any, TypeAlias, overload

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.generation.pool._computed_draw import COMPUTED_NAMESPACE_MARKER, ComputedDrawSpec
from decoy_engine.generation.pool._errors import raise_own_value_refusal
from decoy_engine.generation.pool._own_range import IntRange
from decoy_engine.generation.pool._own_runs import (
    EMPTY,
    Analysis,
    Ints,
    Runs,
    merged,
    nth_allowed_run,
    nth_allowed_slot,
    runs_of_slots,
)
from decoy_engine.generation.pool._own_text import own_text_rows
from decoy_engine.generation.pool._own_text import text_keys as arrow_text_keys
from decoy_engine.internal.cell_atoms import is_null
from decoy_engine.internal.cell_codes import cell_key, has_null, join_keys, row_codes
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.own_value import (
    SMALL_DOMAIN_MAX,
    DomainKeys,
    canonical_domain,
    canonical_key,
    object_series,
    own_value_rows,
    own_value_spellings,
)
from decoy_engine.internal.row_select import take_rows

if TYPE_CHECKING:
    from decoy_engine.generation.pool._value_pool import SelectableValues, ValuePool

__all__ = [
    "OWN_SUFFIX",
    "Draw",
    "IntRange",
    "SlotSet",
    "keyed_slots",
    "nth_allowed_run",
    "nth_allowed_slot",
    "own_value_ready",
    "value_set_of",
]

Column: TypeAlias = pd.Series | pa.Array | pa.ChunkedArray
Draw: TypeAlias = Callable[[Ints, str, int], Ints]
# The reserved marker plus a fixed word. Compile refuses a written namespace holding the marker,
# so no user namespace can equal this suffix.
OWN_SUFFIX = COMPUTED_NAMESPACE_MARKER + "own-value"


# -- a set held in memory ---------------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class SlotSet:
    """A replacement set held in memory: `slot_values` by slot, and its canonical domain.

    Build it once per pool or element tuple (`SlotSet.of`); a duplicate value keeps every slot."""

    slot_values: Column
    domain: DomainKeys
    labels: list[object]
    # True when the cell objects of `slot_values` belong to the caller (an object array or a plain
    # sequence), so the caller's own byte count already has them. False when building this set boxed
    # them (a numeric array or an Arrow column): then they are this set's storage.
    caller_owned: bool = True

    @classmethod
    def of(cls, values: Column | Sequence[object]) -> SlotSet:
        """Wrap the slot values (a pandas Series, an Arrow array, or a plain sequence)."""
        owned = True
        if isinstance(values, pd.Series):
            column: Column = values.reset_index(drop=True)
            cells: list[object] = column.tolist()
            owned = column.dtype == object
        elif isinstance(values, (pa.Array, pa.ChunkedArray)):
            column, cells, owned = values, values.to_pylist(), False
        else:
            owned = not isinstance(values, np.ndarray) or values.dtype == object
            cells = list(values)
            column = object_series(cells)
        return cls(column, canonical_domain(cells), row_codes(column).cells, owned)

    @property
    def size(self) -> int:
        return self.domain.size

    @property
    def distinct(self) -> int:
        return self.domain.distinct

    @property
    def small(self) -> bool:
        return self.domain.distinct <= SMALL_DOMAIN_MAX

    @cached_property
    def key_order(self) -> dict[object, int]:
        return {key: i for i, key in enumerate(self.domain.keys)}

    @cached_property
    def all_text(self) -> bool:
        return all(type(label) is str for label in self.labels)

    @cached_property
    def text_keys(self) -> pa.Array | None:
        """The distinct keys as Arrow text, for the bulk own-value check. None unless every
        value is a text."""
        return arrow_text_keys(self.domain.keys) if self.all_text else None

    @cached_property
    def slot_key(self) -> Ints:
        out = np.full(self.domain.size, -1, dtype=np.int64)
        for i, key in enumerate(self.domain.keys):
            out[self.domain.slots[key]] = i
        return out

    def retained_bytes(self) -> int:
        """Bytes this set keeps alive once `key_order` and `slot_key` are built.

        Counts each container, array and object once, by identity: the slot column, the labels, the
        keys, the slot arrays, the key-order dict with its integer ordinals, and the cell objects
        building the set created. Cell objects the caller already owns (`caller_owned`, for example
        the strings of a pool's object array) are left out wherever they reappear as a label or a
        key. Call `own_value_ready` first: this reads the cached properties, so a lazy build
        would grow the number later."""
        header = sys.getsizeof(np.empty(0, dtype=np.int64))
        column = self.slot_values
        if isinstance(column, pd.Series):
            total = int(column.memory_usage(index=True, deep=False))
            held: list[object] = list(column.array)
        else:
            total = int(column.nbytes)
            held = []
        owned = {id(cell) for cell in held} if self.caller_owned else set()
        seen: set[int] = set()

        def count(obj: object) -> int:
            if id(obj) in owned or id(obj) in seen:
                return 0
            seen.add(id(obj))
            return sys.getsizeof(obj)

        total += sys.getsizeof(self) + sys.getsizeof(self.domain)
        total += sum(count(cell) for cell in held)
        total += sys.getsizeof(self.labels) + sum(count(label) for label in self.labels)
        total += sys.getsizeof(self.domain.keys) + sum(count(key) for key in self.domain.keys)
        total += sys.getsizeof(self.domain.slots) + sum(
            int(found.nbytes) + header for found in self.domain.slots.values()
        )
        total += sys.getsizeof(self.key_order) + sum(count(at) for at in self.key_order.values())
        keys = self.text_keys
        total += 0 if keys is None else sum(b.size for b in keys.buffers() if b is not None)
        return total + int(self.slot_key.nbytes) + header

    def own_text(self, source: Column, slots: Ints) -> tuple[Ints, Ints] | None:
        """The rows of `own_value_rows(source, self.take(slots))` that plain source text settles in
        bulk (`_own_text.py`), and the rows left to that function. None: ask it about every row."""
        keys = self.text_keys
        return None if keys is None else own_text_rows(source, keys, self.slot_key[slots])

    def analyze(self, cells: list[object]) -> Analysis:
        return _SlotAnalysis(self, cells)

    def take(self, slots: Ints) -> Column:
        return take_rows(self.slot_values, slots)


class _SlotAnalysis:
    def __init__(self, values: SlotSet, cells: list[object]) -> None:
        self.values = values
        self.cells = cells
        self.n_source = len(cells)
        self.source_rows: Callable[[int, int], Column] | None = None
        self.cls = (
            np.array(
                [values.key_order.get(canonical_key(c), -1) for c in cells],
                dtype=np.int64,
            )
            if values.small
            else np.empty(0, dtype=np.int64)
        )

    def agrees(self) -> bool:
        """Key equality and the pair rules give the same answer for every cell and label.

        A cell and label are compared when their join keys meet or their canonical keys are
        equal. A cell or label with no join keys is compared with every counterpart."""
        index = _CellIndex(self.cells)
        for label in self.values.labels:
            label_key = canonical_key(label)
            ids = index.near(label, label_key)
            if not ids:
                continue
            got = own_value_rows(
                object_series([self.cells[i] for i in ids]), object_series([label] * len(ids))
            )
            want = np.fromiter(
                (index.keys[i] == label_key for i in ids), dtype=bool, count=len(ids)
            )
            if not np.array_equal(got, want):
                return False
        return True

    def matches(self) -> Ints:
        return self.cls >= 0

    def own_first(self, codes: Ints, first: Ints) -> Ints:
        """Small sets only: a large set is cleared by the authority on the delivered column."""
        have = self.cls[codes]
        return (have >= 0) & (have == self.values.slot_key[first])

    def excluded(self, code: int) -> Runs:
        domain = self.values.domain
        if self.values.small:
            at = int(self.cls[code])
            return runs_of_slots(domain.slots[domain.keys[at]]) if at >= 0 else EMPTY
        text = self.cells[code]
        if type(text) is str and self.values.all_text:
            # Two texts are own exactly when their keys agree: the identity scan compares texts by
            # equality, the validator by equality or by number, and each gives one key.
            slots = domain.slots.get(canonical_key(text))
            return EMPTY if slots is None else runs_of_slots(slots)
        if self.source_rows is not None and code < self.n_source:
            cell: Column = self.source_rows(code, domain.size)
        else:
            cell = object_series([self.cells[code]] * domain.size)
        same = own_value_rows(cell, self.values.slot_values)
        return runs_of_slots(np.flatnonzero(same).astype(np.int64))


class _CellIndex:
    """Lookups from a join key or a canonical key to the cells that could meet a label."""

    def __init__(self, cells: list[object]) -> None:
        self.keys = [canonical_key(c) for c in cells]
        self.by_key: dict[object, list[int]] = {}
        self.by_join: dict[object, list[int]] = {}
        self.loose: list[int] = []  # no join keys: compared with every label
        for i, cell in enumerate(cells):
            self.by_key.setdefault(self.keys[i], []).append(i)
            joined = join_keys(cell)
            if joined is None:
                self.loose.append(i)
                continue
            for key in joined:
                self.by_join.setdefault(key, []).append(i)

    def near(self, label: object, label_key: object) -> list[int]:
        """The ids of every cell that could be the same as `label`, sorted."""
        joined = join_keys(label)
        if joined is None:
            return list(range(len(self.keys)))
        found = set(self.loose) | set(self.by_key.get(label_key, ()))
        for key in joined:
            found |= set(self.by_join.get(key, ()))
        return sorted(found)


# -- the keyed draw ---------------------------------------------------------------------------

ValueSet: TypeAlias = SlotSet | IntRange


def own_value_ready(pool: ValuePool) -> None:
    """Attach the pool's value set in place, built once, with its lazy parts forced.

    A pool whose values cannot be read as keys (bytes that are not UTF-8) stays unprepared and is
    still admitted: generation gathers by slot and never asks the question. A draw that needs the
    own-value check builds the set through `value_set_of`, which raises `UnreadableCellError`.

    The set is derived state of the pool, so it lives on the pool object: four production paths
    keep the object they built, and a copy would be built again and charged twice. Idempotent. A
    pool that already holds a set is left as it is, so its retained size never changes after the
    first call. Call it where the pool enters a byte budget, before it is measured."""
    if pool.own_value_set is not None:
        return
    try:
        prepared = SlotSet.of(pool.values)
    except UnreadableCellError:
        return
    # Force the cached properties now: a build left for the first draw would grow the set after
    # the ledger charged it.
    _ = (prepared.key_order, prepared.slot_key, prepared.text_keys)
    object.__setattr__(pool, "own_value_set", prepared)


def value_set_of(selectable: SelectableValues) -> ValueSet:
    """The value set of whatever a keyed draw selects from.

    A computed choice or range answers with the set its spec holds. A pool that went through
    `own_value_ready` answers with its attached set. Any other pool-like caller (an uncached pool,
    the native selector protocol) gets a set built from its current values and attaches nothing."""
    if isinstance(selectable, ComputedDrawSpec):
        return selectable.value_set
    attached = getattr(selectable, "own_value_set", None)
    if isinstance(attached, SlotSet):
        return attached
    return SlotSet.of(selectable.values)


def _checked(raw: Any, n: int, size: int) -> Ints:
    idx = np.asarray(raw)
    if (
        idx.shape != (n,)
        or idx.dtype.kind not in "iu"
        or (n and (idx.min() < 0 or idx.max() >= size))
    ):
        raise ValueError("keyed_slots: the draw returned indices outside the set")
    return idx.astype(np.int64)


@overload
def keyed_slots(
    source: Column,
    values: ValueSet,
    *,
    draw: Draw,
    source_groups: None = None,
    table: str | None = None,
    column: str | None = None,
) -> Ints: ...


@overload
def keyed_slots(
    source: Column,
    values: SlotSet,
    *,
    draw: Draw,
    source_groups: Sequence[Sequence[object]],
    table: str | None = None,
    column: str | None = None,
) -> tuple[Ints, list[Ints]]: ...


def keyed_slots(
    source: Column,
    values: ValueSet,
    *,
    draw: Draw,
    source_groups: Sequence[Sequence[object]] | None = None,
    table: str | None = None,
    column: str | None = None,
) -> Ints | tuple[Ints, list[Ints]]:
    """The slot of `values` for each non-null source cell, never the cell's own value.

    `draw(row_positions, namespace_suffix, pool_size)` is the caller's keyed index draw over the
    batch (the suffix is empty for the first draw). It is called once for all positions, then,
    only if some first pick is own, once per distinct excluded count `e` with the affected
    positions in order, `OWN_SUFFIX` and `m - e`. A first pick that is allowed is kept as drawn.

    `source_groups` gives each row the other typed spellings that share its draw key (placement
    and scale). A row excludes the union of all of them, and the call also returns, per row, the
    sorted excluded slots. Only a `SlotSet` can be grouped.

    Raises:
        GenerationError: `own_value_no_alternative` (fewer than two keys, or every slot excluded),
            `own_value_comparison_unproven` (keys and pair rules disagree, or an unreadable
            cell), `own_value_forced_swap` (two keys and a cell that holds one of them). All are
            raised before any draw and name only the table and column.
        ValueError: The source holds a null, or the draw misbehaves."""
    rows = len(source)
    if source_groups is not None and (
        len(source_groups) != rows or not isinstance(values, SlotSet)
    ):
        raise ValueError("keyed_slots: source_groups needs one group per row and a SlotSet")
    if isinstance(source, pd.Series):
        source = source.reset_index(drop=True)
    if has_null(source):
        raise ValueError("keyed_slots: the source holds a null")
    size = values.size
    if values.distinct < 2:
        raise_own_value_refusal(
            reasons.runtime.OWN_VALUE_NO_ALTERNATIVE, table=table, column=column
        )
    coded = row_codes(source)
    codes, cells = coded.codes, list(coded.cells)
    n_source = len(cells)
    by_row = _group_codes(codes, cells, source_groups) if source_groups is not None else None
    unproven = False
    try:
        analysis = values.analyze(cells)
        unproven = values.small and not analysis.agrees()
    except UnreadableCellError:
        unproven = True
    if unproven:
        raise_own_value_refusal(
            reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN, table=table, column=column
        )
    if values.small and values.distinct == 2 and bool(np.any(analysis.matches())):
        raise_own_value_refusal(reasons.runtime.OWN_VALUE_FORCED_SWAP, table=table, column=column)

    if isinstance(analysis, _SlotAnalysis):
        analysis.n_source = n_source
        analysis.source_rows = _source_rows(source, coded.first_row)
    position = np.arange(rows, dtype=np.int64)
    slots = _checked(draw(position, "", size), rows, size)
    if values.small:
        pair_rows: Ints
        pair_codes: Ints
        if by_row is None:
            pair_rows, pair_codes = position, codes
        else:
            pair_rows = np.repeat(position, [len(c) for c in by_row]).astype(np.int64)
            pair_codes = np.fromiter((c for group in by_row for c in group), dtype=np.int64)
        own_pair = np.asarray(analysis.own_first(pair_codes, slots[pair_rows]), dtype=bool)
        own = np.zeros(rows, dtype=bool)
        np.logical_or.at(own, pair_rows, own_pair)
    else:
        own = _own_now(source, source_groups, values, slots)

    runs_of: dict[tuple[int, ...], Runs] = {}

    def row_runs(i: int) -> tuple[tuple[int, ...], Runs]:
        key = by_row[i] if by_row is not None else (int(codes[i]),)
        if key not in runs_of:
            runs_of[key] = merged([analysis.excluded(c) for c in key])
        return key, runs_of[key]

    affected = np.flatnonzero(own)
    by_count: dict[int, list[tuple[int, tuple[int, ...]]]] = {}
    for i in affected.tolist():
        key, runs = row_runs(i)
        by_count.setdefault(runs.count(), []).append((i, key))
    if any(e >= size for e in by_count):
        raise_own_value_refusal(
            reasons.runtime.OWN_VALUE_NO_ALTERNATIVE, table=table, column=column
        )
    for e in sorted(by_count):
        found = by_count[e]
        at = np.array([i for i, _ in found], dtype=np.int64)
        second = _checked(draw(at, OWN_SUFFIX, size - e), len(at), size - e)
        keys = [k for _, k in found]
        for key in dict.fromkeys(keys):
            pick = np.fromiter((k == key for k in keys), dtype=bool, count=len(keys))
            slots[at[pick]] = runs_of[key].nth(second[pick])
    # The last word: one call on the real source and the delivered column, whole, in delivery
    # order. Everything above only picked candidates, so a wrong candidate ends here as a refusal.
    # A large set that redrew no row was already cleared by this same call.
    if (values.small or affected.size) and bool(
        np.any(_own_now(source, source_groups, values, slots))
    ):
        raise_own_value_refusal(
            reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN, table=table, column=column
        )
    if by_row is None:
        return slots
    forbidden = [row_runs(i)[1].slots() for i in range(rows)]
    return slots, forbidden


def _own_now(
    source: Column,
    groups: Sequence[Sequence[object]] | None,
    values: ValueSet,
    slots: Ints,
) -> Ints:
    """Rows whose delivered value is the source cell, or any spelling in its group, under either
    leak check. Asks about the real columns, in delivery order. Plain source text that is typed
    Arrow text is settled in bulk and only the other rows are asked, which gives the same answer."""
    delivered = values.take(slots)
    bulk = values.own_text(source, slots) if isinstance(values, SlotSet) else None
    if bulk is None:
        own = np.array(own_value_rows(source, delivered), dtype=bool)
    else:
        own, rest = bulk
        if rest.size:  # the rows plain text does not settle: the one definition answers them
            asked = own_value_rows(take_rows(source, rest), take_rows(delivered, rest))
            own[rest] = np.asarray(asked, dtype=bool)
    if groups is not None:
        own |= own_value_spellings(groups, delivered)
    return own


def _source_rows(source: Column, first_row: Ints) -> Callable[[int, int], Column]:
    """`rows(code, k)`: the typed source cell of `code` repeated `k` times, so the authority reads
    it as it reads the column. A group cell has no typed row and is read as it came."""

    def rows(code: int, k: int) -> Column:
        return take_rows(source, np.full(k, first_row[code], dtype=np.int64))

    return rows


def _group_codes(
    codes: Ints, cells: list[object], groups: Sequence[Sequence[object]]
) -> list[tuple[int, ...]]:
    """Per row, the sorted distinct codes of its own cell and every spelling in its group.

    A group cell joins an existing code only on `cell_key`; any other cell gets a new code.
    New cells are appended to `cells`, so one analysis serves them all."""
    index: dict[object, int] = {}
    for at, cell in enumerate(cells):
        key = cell_key(cell)
        if key is not None:
            index.setdefault(key, at)
    out: list[tuple[int, ...]] = []
    for code, group in zip(codes.tolist(), groups, strict=True):
        found = {code}
        for cell in group:
            if is_null(cell):
                raise ValueError("keyed_slots: a source group holds a null")
            key = cell_key(cell)
            known = None if key is None else index.get(key)
            at = len(cells) if known is None else known
            if known is None:
                cells.append(cell)
                if key is not None:
                    index[key] = at
            found.add(at)
        out.append(tuple(sorted(found)))
    return out
