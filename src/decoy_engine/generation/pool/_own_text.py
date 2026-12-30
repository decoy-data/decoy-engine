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
text". The keys of the drawn side come from `canonical_key` itself (`DomainKeys`), so the fold
of a pool value is never written a second time. Only the source side is folded here, by
`utf8_lower`, which equals `str.casefold` on the plain class.
`tests/unit/generation/pool/test_own_text.py` checks all 128 ASCII characters and a generated set of
pairs against `own_value_rows` on every run.
"""

from __future__ import annotations

import importlib
from typing import Any

import numpy as np
import pyarrow as pa

__all__ = ["own_text_rows", "plain_text_rows", "text_keys"]

pc: Any = importlib.import_module("pyarrow.compute")

_SHAPE = r"^[\x21-\x7e]+( [\x21-\x7e]+)*$"
_NOT_NUMERIC_CHAR = r"[^0-9+\-._eE]"
_NUMBER_WORDS = tuple(sign + word for word in ("inf", "infinity", "nan") for sign in ("", "+", "-"))


def text_keys(keys: tuple[object, ...]) -> pa.Array:
    """The text keys of a replacement set as one Arrow array, null where a key is a number.

    The position of a key is its index in `DomainKeys.keys`."""
    return pa.array([k if type(k) is str else None for k in keys], type=pa.string())


def _arrow_text(column: object) -> pa.Array | None:
    """The column as one Arrow text array with no null, or None for anything else. A chunked
    column is never combined (`internal/row_select.py`): it goes to `own_value_rows`."""
    if not isinstance(column, pa.Array) or column.null_count:
        return None
    if not (pa.types.is_string(column.type) or pa.types.is_large_string(column.type)):
        return None
    return column


def plain_text_rows(text: pa.Array, lowered: pa.Array) -> np.ndarray:
    """True per row where the text is plain (see the module text). `lowered` is `utf8_lower(text)`."""
    shaped = pc.match_substring_regex(text, _SHAPE)
    has_other = pc.match_substring_regex(text, _NOT_NUMERIC_CHAR)
    word = pc.is_in(lowered, value_set=pa.array(_NUMBER_WORDS, type=text.type))
    plain = pc.and_(pc.and_(shaped, has_other), pc.invert(word))
    return np.asarray(plain.to_numpy(zero_copy_only=False), dtype=bool)


def own_text_rows(
    source: object, keys: pa.Array, delivered_key: np.ndarray
) -> tuple[np.ndarray, np.ndarray] | None:
    """The rows of `own_value_rows` this module can prove, and the rows it cannot.

    `keys` is `text_keys` of the replacement set and `delivered_key[i]` the index in it of the key
    of the text drawn for row `i`. Returns `(own, rest)`: `own` is the answer for every row not
    in `rest` (False in `rest`), and `rest` lists the rows to ask `own_value_rows` about. Returns
    None when `source` is not a null-free Arrow text column; the caller then asks about all rows.
    """
    text = _arrow_text(source)
    if text is None:
        return None
    lowered = pc.utf8_lower(text)
    plain = plain_text_rows(text, lowered)
    found = pc.fill_null(pc.index_in(lowered, value_set=keys), -1)
    same = np.asarray(found.to_numpy(zero_copy_only=False), dtype=np.int64) == delivered_key
    return plain & same, np.flatnonzero(~plain)
