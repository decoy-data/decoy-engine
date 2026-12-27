"""One meaning of "the row's own value" for a masking draw (NO-OWN-VALUE).

A drawn value is the row's own value when either leak check would count the pair as identical:
the post-run scan (`identical_rows`, the cell-identity authority) or the `leak_check` validator
(`validator_identical`), or when both cells are one text under `fold_text`. `own_value_rows` is
that union, so a draw that avoids it passes both checks and differs in more than letter case.

`canonical_key` maps a cell to a hashable key and `canonical_domain` groups the slots of a
replacement set by key. Key equality is transitive. The union is not, so a small set must
agree with the keys before it is drawn from (a later slice owns that pass).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any, TypeAlias

import numpy as np
import pandas as pd
import pyarrow as pa
import unicodedata2

from decoy_engine.internal.cell_codes import exact_pairs, lane_column
from decoy_engine.internal.cell_text import UnreadableCellError
from decoy_engine.internal.identical_rows import identical_rows, row_of
from decoy_engine.internal.pandas_compat import unwidened
from decoy_engine.internal.row_select import take_rows

__all__ = [
    "SMALL_DOMAIN_MAX",
    "CanonicalKey",
    "DomainKeys",
    "canonical_domain",
    "canonical_key",
    "fold_text",
    "own_value_rows",
    "validator_cells",
    "validator_identical",
]

Column: TypeAlias = pd.Series | pa.Array | pa.ChunkedArray
CanonicalKey: TypeAlias = float | str
_UNREAD = object()
# At or below this many canonical keys a replacement set is checked against the pair rules in full.
SMALL_DOMAIN_MAX = 64
_WHITESPACE = re.compile(r"\s+")
_DOTTED_I = re.compile("i\u0307+")
_DOTLESS_I = "\u0131"


def fold_text(value: str) -> str:
    """The one text fold: two spellings of a value in letter case or spacing fold alike.

    Outer spaces are removed and inner runs made one space. Then the canonical caseless match of
    the Unicode Standard, section 3.13.5, D145 (`NFD`, `str.casefold`, a normal form; `NFC`
    compares the same as `NFD`), with the pinned Unicode data that keys a text cell. The dotted
    and the dotless i are one letter, which joins the default and the Turkic (status T) mappings
    of `CaseFolding.txt`. Accents and punctuation are kept. Never written to an output."""
    text = _WHITESPACE.sub(" ", value.strip())
    if text.isascii():  # no other normal form and no i rule can apply
        return text.casefold()
    folded = unicodedata2.normalize("NFD", text).casefold().replace(_DOTLESS_I, "i")
    return unicodedata2.normalize("NFC", _DOTTED_I.sub("i", folded))


def validator_identical(src: Any, out: Any) -> bool:
    """Canonical cell-identity compare (D3). Caller guarantees `src is not None`."""
    if out is None:
        return False  # value -> null is redaction, not a leak
    if str(src) == str(out):
        return True
    try:
        return float(src) == float(out)
    except (TypeError, ValueError):
        return False


def canonical_key(cell: object) -> CanonicalKey:
    """The key of a non-null cell: its number when its text reads as one, else its folded text.

    Bytes decode as strict UTF-8 first, so an ASCII endpoint keys like its integer label. NaN
    and unparsable text key as `fold_text` of the text. Equal keys are an equivalence, unlike the
    pair rules.

    Raises:
        UnreadableCellError: Bytes that are not UTF-8. The text is fixed, so no cell reaches it."""
    unreadable = False
    text = ""
    if isinstance(cell, (bytes, bytearray, memoryview)):
        try:
            text = bytes(cell).decode("utf-8")
        except UnicodeDecodeError:
            unreadable = True
    else:
        text = str(cell)
    if unreadable:
        raise UnreadableCellError
    try:
        number = float(text)
    except ValueError:
        return fold_text(text)
    return fold_text(text) if number != number else number


@dataclass(frozen=True)
class DomainKeys:
    """A replacement set grouped by canonical key.

    `keys`: the distinct keys in first-seen order. `slots`: for each key the sorted slot positions
    that hold it, with every duplicate slot kept as one draw weight. `size` is the slot count.
    The typed labels are not kept here: merging them by Python equality is wrong for zones and
    decimal scale (`row_codes` in `cell_codes` lists them)."""

    keys: tuple[CanonicalKey, ...]
    slots: dict[CanonicalKey, np.ndarray]
    size: int

    @property
    def distinct(self) -> int:
        return len(self.keys)


def canonical_domain(values: Iterable[object]) -> DomainKeys:
    """Group the slots of `values` by `canonical_key`. Raises as `canonical_key`."""
    by_key: dict[CanonicalKey, list[int]] = {}
    size = 0
    for position, value in enumerate(values):
        by_key.setdefault(canonical_key(value), []).append(position)
        size = position + 1
    slots = {key: np.asarray(found, dtype=np.int64) for key, found in by_key.items()}
    return DomainKeys(tuple(by_key), slots, size)


def validator_cells(column: pa.Array | pa.ChunkedArray) -> list[object]:
    """The cells of an Arrow column as the `leak_check` validator reads them: the one reader."""
    return column.to_pylist()


def _listed(column: Column) -> list[object]:
    """Arrow passes through. A pandas Series goes through `pa.Array.from_pandas` first, the null
    rule the pipeline's own pandas-to-Arrow step uses, so the validator sees what it would see."""
    column = unwidened(column)
    if isinstance(column, pd.Series):
        column = pa.Array.from_pandas(column)
    return validator_cells(column)


def _validator_cells(column: Column) -> list[object]:
    try:
        return _listed(column)
    except (OverflowError, ValueError, pa.ArrowException):
        pass
    cells: list[object] = []
    for i in range(len(column)):  # one unreadable cell must not decide the others
        try:
            cells.extend(_listed(row_of(column, i)))
        except (OverflowError, ValueError, pa.ArrowException):
            cells.append(_UNREAD)
    return cells


def _same_text(src: object, out: object, seen: dict[str, CanonicalKey]) -> bool:
    """Whether two cells share a text key: one value in two spellings. Numbers keep the pair rules.

    `seen` keeps the key of each drawn text: a pool repeats its few values over many rows."""
    try:
        key = canonical_key(src)
        if not isinstance(key, str):
            return False
        if type(out) is not str:
            return key == canonical_key(out)
        drawn = seen.get(out)
        if drawn is None:
            drawn = seen[out] = canonical_key(out)
        return key == drawn
    except UnreadableCellError:
        return False


def _validator_rows(source: Column, drawn: Column) -> np.ndarray:
    mask = np.zeros(len(source), dtype=bool)
    pairs = zip(_validator_cells(source), _validator_cells(drawn), strict=True)
    seen: dict[str, CanonicalKey] = {}
    for i, (src, out) in enumerate(pairs):
        if src is _UNREAD or out is _UNREAD or src is None or out is None:
            continue
        try:
            mask[i] = validator_identical(src, out) or _same_text(src, out, seen)
        except OverflowError:  # a huge integer with no float form is not equal to another
            mask[i] = False
    return mask


def _whole(source: Column, drawn: Column) -> np.ndarray:
    """The answer for the two columns as given, row by row, both checks."""
    return identical_rows(source, drawn) | _validator_rows(source, drawn)


def own_value_rows(source: Column, drawn: Column) -> np.ndarray:
    """True per row where `drawn` is that row's own `source` value: under either leak check, or as
    the same text key.

    Nulls are never own. A pair the identity authority refuses is judged by the validator rule
    and the text key alone. Neither refusal escapes. A row's answer can depend on the other rows of an object
    column: the validator reads such a column through Arrow, which infers one type for the whole
    column. Ask about the two real columns, in delivery order.

    When both columns have one declared element type (`exact_pairs`), each distinct pair of
    cells is asked once and the answer is spread back to its rows. That is the same answer.

    A pandas missing value (NaN, pd.NA, None) counts as null, as it does once the pipeline has
    converted the column to Arrow. A caller that needs a valid NaN kept as a value must pass the
    Arrow column.

    Raises:
        ValueError: The columns differ in length."""
    if len(source) != len(drawn):
        raise ValueError("own_value_rows: the columns differ in length")
    pairs = exact_pairs(source, drawn)
    if pairs is None:
        return _whole(source, drawn)
    return _whole(pairs.source, pairs.drawn)[pairs.back]


def object_series(cells: Sequence[object]) -> pd.Series:
    """The cells as an object column, each kept as the Python object it is."""
    arr = np.empty(len(cells), dtype=object)
    for i, cell in enumerate(cells):
        arr[i] = cell
    return pd.Series(arr, dtype=object)


def own_value_spellings(groups: Sequence[Sequence[object]], drawn: Column) -> np.ndarray:
    """True per row where `drawn`, the real delivered column, is own for any spelling in the
    row's group.

    A column on the lane allowlist has a declared type, so a row selection reads as the whole
    does. Any other column is asked whole: one spelling column per group position, the same
    length as `drawn`, so its zone and type are inferred exactly as the validator will infer
    them. A missing spelling is None, which is a null and never own.

    Raises:
        ValueError: There is not one group per row."""
    n = len(drawn)
    if len(groups) != n:
        raise ValueError("own_value_spellings: one group per row")
    own = np.zeros(n, dtype=bool)
    sizes = [len(g) for g in groups]
    if not any(sizes):
        return own
    if lane_column(drawn) is not None:
        rows = np.repeat(np.arange(n), sizes)
        cells = object_series([c for g in groups for c in g])
        np.logical_or.at(own, rows, own_value_rows(cells, take_rows(drawn, rows)))
        return own
    for j in range(max(sizes)):
        column = object_series([g[j] if j < len(g) else None for g in groups])
        own |= _whole(column, drawn)
    return own
