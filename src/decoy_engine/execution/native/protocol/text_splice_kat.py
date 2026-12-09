"""The known-answer probes for the additive `text_span_splice` entry.

Split out of `native/_text_redact_kernel.py` to keep that module under its size goal. The loader runs
`additive_kat_ok` once per companion; an entry that fails it is never used.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pyarrow as pa

# The known-answer cells every probe runs. Synthetic: one match, one non-ASCII decline, one null.
KAT_CELLS = ["a@b.com", "café", None]
KAT_TOKEN = "<X>"  # noqa: S105 - a replacement literal, not a credential
TAILS_CELL = "555-867-5309 42 Oak Street"  # the street match starts inside the phone match


def additive_kat_ok(additive_fn: Callable[..., Any]) -> bool:
    """One call: the base cells, plus a phone and a street that overlap. With `keep_partial_tails`
    the street tail after the phone is kept, so an entry that ignores the keyword fails here.
    Without it the cell must be declined to the oracle: an entry that drops the street instead
    would leak it under text_mask."""
    result = additive_fn(
        pa.array([*KAT_CELLS, TAILS_CELL], type=pa.string()),
        detector_ids=["email", "us_phone", "street_address"],
        outs=[KAT_TOKEN, "<P>", "<S>"],
        gap_out=None,
        native_threads=None,
        keep_partial_tails=True,
    )
    if type(result) is not list or len(result) != 1:
        return False
    pair = result[0]
    if type(pair) is not tuple or len(pair) != 2:
        return False
    values, mask = pair
    if not isinstance(values, pa.Array) or not isinstance(mask, pa.Array):
        return False
    if values.type != pa.string() or mask.type != pa.bool_():
        return False
    if len(values) != 4 or len(mask) != 4 or mask.null_count != 0:
        return False
    if values.to_pylist() != [KAT_TOKEN, None, None, "<P><S>"] or mask.to_pylist() != [
        False,
        True,
        False,
        False,
    ]:
        return False
    return declines_partial_overlap(additive_fn)


def declines_partial_overlap(additive_fn: Callable[..., Any]) -> bool:
    """The flag off declines a partly overlapping cell, so `text_mask`'s oracle masks its tail."""
    result = additive_fn(
        pa.array([TAILS_CELL], type=pa.string()),
        detector_ids=["us_phone", "street_address"],
        outs=["<P>", "<S>"],
        gap_out=None,
        native_threads=None,
        keep_partial_tails=False,
    )
    if type(result) is not list or len(result) != 1 or type(result[0]) is not tuple:
        return False
    values, mask = result[0]
    return values.to_pylist() == [None] and mask.to_pylist() == [True]


def legacy_declines_partial_overlap(
    detect_splice: Callable[..., Any], catalog_version: int
) -> bool:
    """The legacy `text_mask_detect_splice` declines a partly overlapping cell (`None`)."""
    answer = detect_splice(
        [TAILS_CELL],
        ["us_phone", "street_address"],
        [False, False],
        KAT_TOKEN,
        True,
        catalog_version,
    )
    return answer == [None]
