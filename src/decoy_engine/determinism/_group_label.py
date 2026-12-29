"""The text of one group value, and what a walk group derives its step stream from.

A leaf of `determinism`, so the frozen draw-site providers and the transforms share one rule
without a `transforms` import in the protocol.
"""

from __future__ import annotations

from typing import Any, Final

import numpy as np

from decoy_engine.determinism._purpose import purpose_source
from decoy_engine.internal.cell_atoms import is_null

_FLOAT_EXACT: Final = 2**53  # below it a whole float is exactly one integer
# The derive source of the walk of the rows with no group value: not the text of any value.
_NO_GROUP_SOURCE: Final = purpose_source("grouped_series/no-group/v1")


def group_text(value: Any) -> str:
    """The text a filled group value is keyed on: `str`, but a whole float is written as an integer.

    An id column with an empty cell is often stored as float, so 101.0 is the id 101. From 2**53 on
    a float no longer holds one integer, so it keeps its own text.
    """
    if isinstance(value, float | np.floating):
        number = float(value)
        if abs(number) < _FLOAT_EXACT and number == int(number):
            return str(int(number))
    return str(value)


def group_label_source(label: Any) -> bytes:
    """What the step stream of one walk group is derived from. Every missing label, in whatever
    form it arrives, is the missing group."""
    if is_null(label):
        return _NO_GROUP_SOURCE
    return group_text(label).encode("utf-8", errors="replace")
