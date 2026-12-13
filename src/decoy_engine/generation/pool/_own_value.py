"""The keyed draw that never returns the row's own source value (NO-OWN-VALUE).

A masking draw picks a slot of a replacement set from the keyed bits of the source value. When
that slot holds the row's own value, `keyed_slots` takes a second keyed draw over the slots that
are left and maps it past the excluded ones (`nth_allowed_slot`). A slot that was already allowed
keeps its first index, so a row that was never at risk keeps its output.

"Own value" is `internal.own_value.own_value_rows`, the union of both leak checks. A small
replacement set (at most `SMALL_DOMAIN_MAX` canonical keys) is first checked against the keys:
the union is not transitive, so a set where key equality and the checks disagree is refused before
anything is drawn. A large set excludes pair by pair.

Two kinds of set exist: `SlotSet`, held in memory (a pool, an element tuple, a composite slot
array), and `IntRange`, an integer range that is never expanded.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Any, TypeAlias, overload

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.generation.pool._computed_draw import COMPUTED_NAMESPACE_MARKER
from decoy_engine.generation.pool._errors import raise_own_value_refusal
from decoy_engine.generation.pool._own_range import IntRange, float_of
from decoy_engine.generation.pool._own_runs import (
    EMPTY,
    Analysis,
    Ints,
    Runs,
    merged,
    nth_allowed_run,
    nth_allowed_slot,
    object_series,
    per_pair,
    runs_of_slots,
)
from decoy_engine.internal.cell_atoms import CellNotComparableError, is_null
from decoy_engine.internal.cell_text import UnreadableCellError, cell_text
from decoy_engine.internal.identical_rows import spellings
from decoy_engine.internal.own_value import (
    SMALL_DOMAIN_MAX,
    DomainKeys,
    canonical_domain,
    canonical_key,
    own_value_rows,
)

__all__ = [
    "OWN_SUFFIX",
    "Draw",
    "IntRange",
    "SlotSet",
    "keyed_slots",
    "nth_allowed_run",
    "nth_allowed_slot",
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

    @classmethod
    def of(cls, values: Column | Sequence[object]) -> SlotSet:
        """Wrap the slot values (a pandas Series, an Arrow array, or a plain sequence)."""
        if isinstance(values, pd.Series):
            column: Column = values.reset_index(drop=True)
            cells: list[object] = column.tolist()
        elif isinstance(values, (pa.Array, pa.ChunkedArray)):
            column, cells = values, values.to_pylist()
        else:
            cells = list(values)
            column = object_series(cells)
        return cls(column, canonical_domain(cells))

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
    def slot_key(self) -> Ints:
        out = np.full(self.domain.size, -1, dtype=np.int64)
        for i, key in enumerate(self.domain.keys):
            out[self.domain.slots[key]] = i
        return out

    def analyze(self, cells: list[object]) -> Analysis:
        return _SlotAnalysis(self, cells)

    def take(self, slots: Ints) -> Column:
        if isinstance(self.slot_values, pd.Series):
            return self.slot_values.iloc[slots].reset_index(drop=True)
        return self.slot_values.take(pa.array(slots))


class _SlotAnalysis:
    def __init__(self, values: SlotSet, cells: list[object]) -> None:
        self.values = values
        self.cells = cells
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

        Only a cell that either rule could join to a label is checked against it: the lookups
        are by text, by float and by key, and a cell the index cannot place is checked against
        every label. A cell outside every lookup is own to no label under both rules."""
        domain = self.values.domain
        if all(type(c) is str for c in self.cells) and all(type(x) is str for x in domain.labels):
            return True  # text against text: both rules read the same canonical text
        index = _CellIndex(self.cells)
        for label in domain.labels:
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
        if self.values.small:
            have = self.cls[codes]
            return (have >= 0) & (have == self.values.slot_key[first])
        cells = object_series(self.cells)
        return per_pair(
            codes,
            first,
            lambda c, f: own_value_rows(cells.iloc[c].reset_index(drop=True), self.values.take(f)),
        )

    def excluded(self, code: int) -> Runs:
        domain = self.values.domain
        if self.values.small:
            at = int(self.cls[code])
            return runs_of_slots(domain.slots[domain.keys[at]]) if at >= 0 else EMPTY
        same = own_value_rows(
            object_series([self.cells[code]] * domain.size), self.values.slot_values
        )
        return runs_of_slots(np.flatnonzero(same).astype(np.int64))


class _CellIndex:
    """Lookups from a text, a float or a key to the distinct cells that could join a label."""

    def __init__(self, cells: list[object]) -> None:
        self.keys = [canonical_key(c) for c in cells]
        self.by_text: dict[str, list[int]] = {}
        self.by_float: dict[float, list[int]] = {}
        self.by_key: dict[object, list[int]] = {}
        self.loose: list[int] = []  # cells the authority refuses to read: compared with all
        for i, cell in enumerate(cells):
            self.by_key.setdefault(self.keys[i], []).append(i)
            number = float_of(cell)
            if number is not None:
                self.by_float.setdefault(number, []).append(i)
            try:
                texts = {str(cell), cell_text(cell)}
                if not isinstance(cell, (str, bytes, bytearray, memoryview)):
                    texts |= spellings(cell)
            except (CellNotComparableError, UnreadableCellError):
                self.loose.append(i)
                continue
            for text in texts:
                self.by_text.setdefault(text, []).append(i)

    def near(self, label: object, label_key: object) -> list[int]:
        """The ids of every cell either rule could call the same as `label`, sorted."""
        found = set(self.loose) | set(self.by_key.get(label_key, ()))
        if not isinstance(label, str):  # no export spellings to look up: compare with all
            return list(range(len(self.keys)))
        found |= set(self.by_text.get(label, ()))
        number = float_of(label)
        if number is not None:
            found |= set(self.by_float.get(number, ()))
        return sorted(found)


class _Cells:
    """Distinct cells in first-seen order. Two cells share a code only when they match on type,
    text and Python equality together, a key finer than any rule that compares them, so the
    code of a cell never stands for a cell the authority reads differently."""

    def __init__(self, cells: list[object]) -> None:
        self.cells = cells
        self.index: dict[tuple[type, str, Any], int] = {}

    @staticmethod
    def key(cell: object) -> tuple[type, str, Any] | None:
        try:
            key = (type(cell), str(cell), cell)
            hash(key)
        except TypeError:  # an unhashable cell is its own code on every row
            return None
        return key

    def known(self) -> None:
        for at, cell in enumerate(self.cells):
            key = self.key(cell)
            if key is not None:
                self.index.setdefault(key, at)

    def code(self, cell: object) -> int:
        if is_null(cell):
            raise ValueError("keyed_slots: the source holds a null")
        key = self.key(cell)
        at = None if key is None else self.index.get(key)
        if at is None:
            at = len(self.cells)
            self.cells.append(cell)
            if key is not None:
                self.index[key] = at
        return at


# -- the keyed draw ---------------------------------------------------------------------------

ValueSet: TypeAlias = SlotSet | IntRange


def _distinct(source: Column) -> tuple[Ints, list[object]]:
    """Per-row codes into the list of distinct typed cells. Nulls are not allowed."""
    if isinstance(source, (pa.Array, pa.ChunkedArray)):
        whole = source.combine_chunks() if isinstance(source, pa.ChunkedArray) else source
        if whole.null_count:
            raise ValueError("keyed_slots: the source holds a null")
        coded = whole.dictionary_encode()
        return coded.indices.to_numpy(zero_copy_only=False).astype(np.int64), (
            coded.dictionary.to_pylist()
        )
    if source.dtype != object:
        return _distinct(pa.Array.from_pandas(source))
    registry = _Cells([])
    out = np.fromiter(
        (registry.code(c) for c in source.tolist()), dtype=np.int64, count=len(source)
    )
    return out, registry.cells


def _rows_of(column: Column, rows: Ints) -> Column:
    if isinstance(column, pd.Series):
        return column.iloc[rows].reset_index(drop=True)
    return column.take(pa.array(rows))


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
    size = values.size
    if values.distinct < 2:
        raise_own_value_refusal(
            reasons.runtime.OWN_VALUE_NO_ALTERNATIVE, table=table, column=column
        )
    codes, cells = _distinct(source)
    row_codes = _group_codes(codes, cells, source_groups) if source_groups is not None else None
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

    position = np.arange(rows, dtype=np.int64)
    slots = _checked(draw(position, "", size), rows, size)
    pair_rows: Ints
    pair_codes: Ints
    if row_codes is None:
        pair_rows, pair_codes = position, codes
    else:
        pair_rows = np.repeat(position, [len(c) for c in row_codes]).astype(np.int64)
        pair_codes = np.fromiter((c for group in row_codes for c in group), dtype=np.int64)
    own_pair = np.asarray(analysis.own_first(pair_codes, slots[pair_rows]), dtype=bool)
    own = np.zeros(rows, dtype=bool)
    np.logical_or.at(own, pair_rows, own_pair)

    runs_of: dict[tuple[int, ...], Runs] = {}

    def row_runs(i: int) -> tuple[tuple[int, ...], Runs]:
        key = row_codes[i] if row_codes is not None else (int(codes[i]),)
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
    # The last word is the identity authority on the typed source, not the cell list built above:
    # a cell read differently there (float32, odd text) can leave an exclusion short. Refuse then.
    # One check per distinct (cell, slot) pair, on the first typed row that holds the cell.
    typed = source.reset_index(drop=True) if isinstance(source, pd.Series) else source
    first_row = np.zeros(len(cells), dtype=np.int64)
    first_row[codes[::-1]] = position[::-1]

    def still_own(c: Ints, s: Ints) -> Ints:
        return own_value_rows(_rows_of(typed, first_row[c]), values.take(s))

    if bool(np.any(per_pair(codes, slots, still_own))):
        raise_own_value_refusal(
            reasons.runtime.OWN_VALUE_COMPARISON_UNPROVEN, table=table, column=column
        )
    if row_codes is None:
        return slots
    forbidden = [row_runs(i)[1].slots() for i in range(rows)]
    return slots, forbidden


def _group_codes(
    codes: Ints, cells: list[object], groups: Sequence[Sequence[object]]
) -> list[tuple[int, ...]]:
    """Per row, the sorted distinct codes of its own cell and every spelling in its group.

    Group cells that are not in `cells` are appended to it, so one analysis serves them all."""
    registry = _Cells(cells)
    registry.known()
    out: list[tuple[int, ...]] = []
    for code, group in zip(codes.tolist(), groups, strict=True):
        found = {code, *(registry.code(cell) for cell in group)}
        out.append(tuple(sorted(found)))
    return out
