"""The one locality table the address composites and the table build script share.

The rows are the shipped reference table `us_zip5_city_state` (GeoNames postal codes, CC BY 4.0),
read once per process through the reference-table loader. This module also owns the two
spelling normalizers, so the build script that orders the table and the runtime that looks a
state up agree on one definition (dev-rules/architecture.md: one place for one rule).

The normalizers canonicalize place spellings for lookup only. They never change a value that
is written to the output, and they log nothing, so no cell value can reach a log (F31).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine.generation.pool import Runs, merged, runs_of_slots
from decoy_engine.internal.cell_text import UnreadableCellError, cell_text
from decoy_engine.internal.own_value import canonical_key, own_value_rows
from decoy_engine.internal.pandas_missing import is_null_cell
from decoy_engine.reference_tables import load_shipped_table

_SHIPPED_TABLE = "us_zip5_city_state"
KEEP_KEY = "keep"
# A state needs this many rows to ship, and a draw with fewer candidates is warned about.
LOCALITY_FLOOR = 20
_WHITESPACE = re.compile(r"\s+")


def fold_text(value: str) -> str:
    """Strip, collapse runs of whitespace, casefold. The one spelling fold for places."""
    return _WHITESPACE.sub(" ", value.strip()).casefold()


def city_key(value: str) -> str:
    """The lookup and sort form of a city name."""
    return fold_text(value)


def state_aliases(pairs: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Map each folded state code and each folded state name to its code.

    `pairs` holds (code, name) tuples. A spelling that would map to two codes is refused
    here, at build time, not at lookup time.
    """
    aliases: dict[str, str] = {}
    for code, name in pairs:
        for spelling in (code, name):
            folded = fold_text(spelling)
            if aliases.setdefault(folded, code) != code:
                raise ValueError("a state spelling maps to two codes")
    return aliases


def state_code(value: object, aliases: Mapping[str, str] | None = None) -> str | None:
    """The state code for a state spelling, or None when the table does not know it.

    `tx`, ` TX `, `Texas` and `texas` give `TX`. `Tex`, `T.X.`, `N/A`, `AE`, `48`, empty
    text and null give None. Only text is looked up; any other type gives None.
    """
    if not isinstance(value, str):
        return None
    table = locality().state_aliases if aliases is None else aliases
    return table.get(fold_text(value))


def kept_roles(provider_config: Mapping[str, Any] | Iterable[tuple[str, Any]]) -> tuple[str, ...]:
    """The roles a group keeps, read from a column's `provider_config`. The one reader.

    A missing key, an empty list or any value that is not a list of names gives no roles.
    """
    items = provider_config.items() if isinstance(provider_config, Mapping) else provider_config
    for key, value in items:
        if key == KEEP_KEY and isinstance(value, (list, tuple)):
            return tuple(dict.fromkeys(v for v in value if isinstance(v, str)))
    return ()


def keep_declaration(
    provider_config: Mapping[str, Any] | Iterable[tuple[str, Any]],
) -> tuple[bool, Any]:
    """Whether a column's `provider_config` names `keep`, and the value as written.

    The plan rules need the raw value to tell a malformed list from an absent one, and they must
    not spell the key themselves: this and `kept_roles` are the only readers."""
    items = provider_config.items() if isinstance(provider_config, Mapping) else provider_config
    for key, value in items:
        if key == KEEP_KEY:
            return True, value
    return False, None


@dataclass(frozen=True)
class Scope:
    """A half-open run of table rows a draw is made from."""

    start: int
    stop: int


@dataclass(frozen=True)
class Candidates:
    """The rows of a scope that stay allowed after a block, and the map from index to row.

    The block is held as runs: a full mask blocks a whole state, up to thousands of adjacent
    rows, and one of these is remembered per distinct source address."""

    scope: Scope
    blocked: Runs

    @property
    def size(self) -> int:
        return self.scope.stop - self.scope.start - self.blocked.count()

    def rows(self, index: Any) -> np.ndarray:
        """Table rows for indices in `[0, size)`: the allowed rows in table order."""
        return self.scope.start + self.blocked.nth(index)


@dataclass(frozen=True, eq=False)
class Locality:
    """The loaded table: (city, state, zip) triples in id order, and the lookups on them."""

    triples: tuple[tuple[str, str, str], ...]
    state_aliases: Mapping[str, str]
    state_runs: Mapping[str, Scope]
    city_rows: Mapping[str, np.ndarray]
    zips: np.ndarray
    zip_rows: Mapping[object, np.ndarray]
    triple_set: frozenset[tuple[str, str, str]]
    city_zip_set: frozenset[tuple[str, str]]

    def scope(self, kept_state: object = None) -> Scope:
        """The run of the kept state, or the whole table when it is null or unknown."""
        code = state_code(kept_state, self.state_aliases)
        return self.state_runs[code] if code is not None else Scope(0, len(self.triples))

    def blocked(
        self,
        scope: Scope,
        *,
        state: object = None,
        city: object = None,
        zip_code: object = None,
        keep: bool = False,
    ) -> Runs:
        """The offsets from `scope.start` the row may not draw, as runs.

        These are the rows of the source city, the rows whose zip is the source zip under
        `own_value_rows`, and on a full mask the source state's run. A null or unknown part
        adds nothing."""
        found: list[Runs] = []
        own = None if keep else self.state_runs.get(state_code(state, self.state_aliases) or "")
        if own is not None:
            low, high = max(own.start, scope.start), min(own.stop, scope.stop)
            if low < high:
                found.append(Runs(np.array([low]), np.array([high])))
        if isinstance(city, str):
            rows = self.city_rows.get(city_key(city), np.empty(0, dtype=np.int64))
            found.append(runs_of_slots(rows[(rows >= scope.start) & (rows < scope.stop)]))
        if not is_null_cell(zip_code):
            found.append(runs_of_slots(self._zip_rows(scope, zip_code)))
        union = merged(found)
        return Runs(union.starts - scope.start, union.stops - scope.start)

    def block(self, scope: Scope, **source: Any) -> np.ndarray:
        """`blocked` as sorted, distinct offsets."""
        return self.blocked(scope, **source).slots()

    def _zip_rows(self, scope: Scope, zip_code: object) -> np.ndarray:
        """Rows of the scope whose zip is the source zip under `own_value_rows`.

        For a plain string source every pair rule reads two digit strings as the same only when
        their canonical keys agree, so the index narrows the rows. Any other source type
        converts the table zip into its own type (float16 rounds `"10001"` to 10000), so keys
        can differ for a pair that is own: all in-scope zips are asked, with the scalar kept."""
        if type(zip_code) is str:
            rows = self.zip_rows.get(canonical_key(zip_code), np.empty(0, dtype=np.int64))
            rows = rows[(rows >= scope.start) & (rows < scope.stop)]
        else:
            rows = np.arange(scope.start, scope.stop)
        if rows.size == 0:
            return rows
        drawn = pd.Series(self.zips[rows], dtype=object)
        same = own_value_rows(pd.Series([zip_code] * rows.size, dtype=object), drawn)
        return rows[same]

    def candidates(self, scope: Scope, block: np.ndarray) -> Candidates:
        return Candidates(scope, runs_of_slots(block))

    def row_candidates(
        self, *, keep: bool, state: object, city: object, zip_code: object
    ) -> Candidates:
        """The rows one source row may draw from: the one scope, block and candidate path.

        With `keep` the scope is the kept state's run (the whole table for a null or unknown
        state); on a full mask it is the whole table and the source state's run is blocked."""
        state, city, zip_code = source_cell(state), source_cell(city), source_cell(zip_code)
        scope = self.scope(state) if keep else self.scope()
        return Candidates(
            scope, self.blocked(scope, state=state, city=city, zip_code=zip_code, keep=keep)
        )

    def is_table_row(
        self, city: object, state: object, zip_code: object, *, keep: bool = False
    ) -> bool:
        """Whether an output row is a table row. `state` is the output state, kept or masked.

        City and zip must be text, and so must a present state. Without `keep` the triple must
        be a verbatim table row. With `keep` a known kept state is read as its code, and a null
        or unknown one leaves the (city, zip) pair to check."""
        if not isinstance(city, str) or not isinstance(zip_code, str):
            return False
        if state is not None and not isinstance(state, str):
            return False
        if not keep:
            return state is not None and (city, state, zip_code) in self.triple_set
        code = state_code(state, self.state_aliases)
        if code is not None:
            return (city, code, zip_code) in self.triple_set
        return (city, zip_code) in self.city_zip_set


def _frozen(values: Sequence[Any], dtype: Any = np.int64) -> np.ndarray:
    """A read-only array, so the cached index cannot be changed by a caller."""
    out = np.array(values, dtype=dtype)
    out.setflags(write=False)
    return out


def build_locality(triples: Sequence[tuple[str, str, str]], aliases: Mapping[str, str]) -> Locality:
    """The lookups over `triples`. Each state must be one run of rows, in id order."""
    runs: dict[str, Scope] = {}
    cities: dict[str, list[int]] = {}
    zips: dict[object, list[int]] = {}
    for i, (city, state, zip_code) in enumerate(triples):
        zips.setdefault(canonical_key(zip_code), []).append(i)
        runs[state] = Scope(runs[state].start if state in runs else i, i + 1)
        cities.setdefault(city_key(city), []).append(i)
    if sum(r.stop - r.start for r in runs.values()) != len(triples):
        raise ValueError("a state is not one run of rows")
    return Locality(
        triples=tuple(triples),
        state_aliases=aliases,
        state_runs=runs,
        city_rows={k: _frozen(v) for k, v in cities.items()},
        zips=_frozen([t[2] for t in triples], object),
        zip_rows={k: _frozen(v) for k, v in zips.items()},
        triple_set=frozenset(triples),
        city_zip_set=frozenset((t[0], t[2]) for t in triples),
    )


@lru_cache(maxsize=1)
def locality() -> Locality:
    """Load the locality table once for the process."""
    table = load_shipped_table(_SHIPPED_TABLE)
    triples = tuple(
        zip(table.column("city"), table.repeated_column("state"), table.column("zip"), strict=True)
    )
    return build_locality(triples, state_aliases(table.distinct_rows("state", "state_name")))


_BYTES = (bytes, bytearray, memoryview)


def source_cell(value: object) -> object:
    """A source cell as the exclusion reads it: bytes by their decoded text, as the engine's own
    value equality does, so a binary `b"Washington"` is the city `Washington`. Any other value
    is unchanged, and so are bytes that do not decode (no table text can equal them).

    `Locality.row_candidates` and `CandidateMemo` call this first, so the block and the memo
    always see the same cell."""
    if isinstance(value, _BYTES):
        try:
            return cell_text(value)
        except UnreadableCellError:
            return value
    return value


def source_cells(series: pd.Series) -> list[object]:
    """The cells of one member as stored. A numpy scalar keeps its type: `Series.tolist` would
    widen a float16 to a float, and the zip rule depends on the stored type."""
    return list(series.to_numpy())


def supplied_cells(
    member_sources: Mapping[str, pd.Series] | None, role: str, count: int
) -> list[object]:
    """The cells of one role, or `count` nulls when the role was not supplied.

    A null part adds nothing to a row's own-value exclusion, so a role the group does not declare
    never changes which rows a draw may return."""
    if member_sources is None or role not in member_sources:
        return [None] * count
    return source_cells(member_sources[role])


_NULL_KEY = object()
_UNSAFE = object()


def _memo_key(value: object) -> object:
    """What two cells must share for the exclusion to treat them alike, or `_UNSAFE`.

    Text keys by its value. Any other cell keys by its type and value, so an int and a float16
    with the same number stay apart (they judge a ZIP differently). Every null is one key.
    A cell that cannot be keyed is never remembered."""
    if isinstance(value, str):
        return value
    try:
        if is_null_cell(value):
            return _NULL_KEY
        hash(value)
    except (TypeError, ValueError):
        return _UNSAFE
    return (type(value), value)


class CandidateMemo:
    """`Locality.row_candidates` remembered per distinct source tuple of one call.

    The candidates depend on the normalized (state, city, zip) alone, so a table of repeated
    addresses scans each distinct tuple once. The key keeps the type of a non-text cell, so equal
    keys always mean equal exclusion sets. The draw and both keep warnings read through a memo.

    A table of all-different addresses would remember every row, so a full memo starts over.
    That costs a repeated scan, never a different answer."""

    MAX_ENTRIES = 1 << 16

    def __init__(self, loc: Locality, *, keep: bool) -> None:
        self._loc = loc
        self._keep = keep
        self._seen: dict[tuple[object, ...], Candidates] = {}

    def get(self, state: object, city: object, zip_code: object) -> Candidates:
        cells = (source_cell(state), source_cell(city), source_cell(zip_code))
        key = tuple(_memo_key(c) for c in cells)
        if any(k is _UNSAFE for k in key):
            return self._loc.row_candidates(
                keep=self._keep, state=cells[0], city=cells[1], zip_code=cells[2]
            )
        found = self._seen.get(key)
        if found is None:
            if len(self._seen) >= self.MAX_ENTRIES:
                self._seen.clear()
            found = self._seen[key] = self._loc.row_candidates(
                keep=self._keep, state=cells[0], city=cells[1], zip_code=cells[2]
            )
        return found


def keep_warning_counts(
    member_sources: Mapping[str, pd.Series],
    kept: Sequence[str],
    rows: Sequence[bool],
    memo: CandidateMemo | None = None,
) -> tuple[int, int]:
    """Counts for the two keep warnings over the rows that get a draw (`rows[i]` is True).

    First: rows whose kept state is null or unknown while a masked member is present. Second:
    rows with fewer than `LOCALITY_FLOOR` candidates. Both are counts of rows, never a value.
    Only a group that keeps `state` has either. The scope and block come from `row_candidates`,
    the same call the draw makes, so a count cannot disagree with what was drawn."""
    if "state" not in kept:
        return 0, 0
    loc = locality()
    memo = memo or CandidateMemo(loc, keep=True)
    n = len(rows)
    states, cities, zips = (supplied_cells(member_sources, c, n) for c in ("state", "city", "zip"))
    masked = [member_sources[c].isna().to_numpy() for c in member_sources if c not in kept]
    unknown = small = 0
    for i, drawn in enumerate(rows):
        if not drawn:
            continue
        if state_code(states[i], loc.state_aliases) is None and not all(m[i] for m in masked):
            unknown += 1
        small += memo.get(states[i], cities[i], zips[i]).size < LOCALITY_FLOOR
    return unknown, small
