"""A fast answer to "is the drawn text the row's own source text" for plain text, by Arrow kernels.

`own_value_rows` (`internal/own_value.py`) is the one definition of "own value". It compares row
by row in Python, which costs about 5 microseconds a row. This module answers the common rows in
bulk and hands every other row back to that function. It never decides a row it cannot prove.

A source text is *plain* when all of these hold:

* It is printable ASCII (`!` to `~`), with single spaces between words and none at either end.
  `fold_text` then removes no space and `str.casefold` is `str.lower`.
* It has a character outside `0-9 + - . _ e E`. Python's `float()` accepts only those characters
  (plus `inf`, `infinity` and `nan`), so it raises for such a text.
* It is not `inf`, `infinity` or `nan`, with an optional sign, in any letter case.

For a plain source text and any drawn text, the union of the checks collapses to one test:

* The identity check compares two texts for equality.
* The `leak_check` validator tries `str` equality, then `float()` of both. `float()` raises for the
  source, so the number branch is false.
* The text-key rule asks whether `canonical_key` agrees. The key of a plain text is
  `fold_text(text)`, which is the text in lower case. The key of the drawn text is a number when
  it reads as one, which never equals a text key.

Equal texts have equal keys, so the answer is "the lower-case source equals the key of the drawn
text". The keys of the drawn side are the `canonical_key` values the slot set already holds, so the
fold of a pool value is never written a second time. Only the source side is folded here, by
`ascii_lower`, which equals `str.casefold` on the plain class.
`tests/unit/generation/pool/test_own_text.py` checks all 128 ASCII characters and a generated set
of pairs against `own_value_rows` on every run.

Nothing stays resident. Each call builds one Arrow array of the keys that the plain rows drew and
drops it. A key set or source that Arrow cannot hold gives None, and the caller asks
`own_value_rows` about every row, so the shortcut adds no new failure.
"""

from __future__ import annotations

import importlib
from typing import Any

import numpy as np
import pyarrow as pa

from decoy_engine.internal.row_select import take_rows

__all__ = ["own_text_rows", "plain_rows"]

pc: Any = importlib.import_module("pyarrow.compute")

_SHAPE = r"^[\x21-\x7e]+( [\x21-\x7e]+)*$"
_NOT_NUMERIC_CHAR = r"[^0-9+\-._eE]"
_NUMBER_WORDS = tuple(sign + word for word in ("inf", "infinity", "nan") for sign in ("", "+", "-"))
# What Arrow raises for text it cannot hold in one array: an unpaired surrogate, or more bytes
# than the offsets of the type allow.
_NOT_HELD = (pa.ArrowException, UnicodeError, OverflowError)


def _arrow_text(column: object) -> pa.Array | None:
    """The column as one Arrow text array with no null, or None for anything else. A chunked
    column is never combined (`internal/row_select.py`): it goes to `own_value_rows`."""
    if not isinstance(column, pa.Array) or column.null_count:
        return None
    if not (pa.types.is_string(column.type) or pa.types.is_large_string(column.type)):
        return None
    return column


def plain_rows(text: pa.Array) -> tuple[np.ndarray, pa.Array]:
    """The positions of the plain texts (see the module text) and those texts in lower case.

    The regular expressions run first and make no copy of the text. Only the rows that pass them
    are taken and lowered, byte for byte (`ascii_lower` keeps the size), so a valid column near the
    offset limit cannot overflow here."""
    candidate = pc.and_(
        pc.match_substring_regex(text, _SHAPE), pc.match_substring_regex(text, _NOT_NUMERIC_CHAR)
    )
    rows = np.flatnonzero(np.asarray(candidate.to_numpy(zero_copy_only=False), dtype=bool))
    if not rows.size:
        return rows, text.slice(0, 0)
    lowered = pc.ascii_lower(take_rows(text, rows))
    word = pc.is_in(lowered, value_set=pa.array(_NUMBER_WORDS, type=text.type))
    keep = pc.invert(word)
    mask = np.asarray(keep.to_numpy(zero_copy_only=False), dtype=bool)
    return rows[mask], lowered.filter(keep)


def _drawn_keys(keys: tuple[object, ...], key_ids: np.ndarray, kind: pa.DataType) -> pa.Array:
    """The text key of each drawn row as one Arrow array, null where the key is a number. Each
    distinct key is converted once. Raises what Arrow raises for text it cannot hold."""
    used, back = np.unique(key_ids, return_inverse=True)
    texts = [k if type(k) is str else None for k in (keys[i] for i in used.tolist())]
    return take_rows(pa.array(texts, type=kind), back.reshape(-1))


def own_text_rows(
    source: object, keys: tuple[object, ...], key_ids: np.ndarray
) -> tuple[np.ndarray, np.ndarray] | None:
    """The rows of `own_value_rows` this module can prove, and the rows it cannot.

    `keys` are the canonical keys of the replacement set and `key_ids[i]` the index in it of the key
    of the text drawn for row `i`. Returns `(own, rest)`: `own` is the answer for every row not in
    `rest` (False in `rest`), and `rest` lists the rows to ask `own_value_rows` about. Returns None
    when no row can be settled here: `source` is not a null-free Arrow text array, no row is plain,
    Arrow cannot hold the text, or this Arrow build has no regular expressions. The caller then asks
    about every row."""
    text = _arrow_text(source)
    if text is None or not hasattr(pc, "match_substring_regex"):
        return None
    try:
        rows, lowered = plain_rows(text)
        if not rows.size:
            return None
        drawn = _drawn_keys(keys, key_ids[rows], text.type)
        same = pc.fill_null(pc.equal(lowered, drawn), False)
        same = np.asarray(same.to_numpy(zero_copy_only=False), dtype=bool)
    except _NOT_HELD:
        return None
    own = np.zeros(len(text), dtype=bool)
    own[rows] = same
    settled = np.zeros(len(text), dtype=bool)
    settled[rows] = True
    return own, np.flatnonzero(~settled)
