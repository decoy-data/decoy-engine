"""`pool_picks`: the values a pool sampler picked, as one exact frame column array."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np

from decoy_engine.internal.exact_values._frame import column_array, frame_values


def pool_picks(
    pool_values: np.ndarray[Any, Any],
    sample: Callable[[np.ndarray[Any, Any]], Any],
    na_mask: np.ndarray[Any, Any] | None = None,
) -> Any:
    """The picked values as the array to assign to a frame column (stub)."""
    picks = sample(pool_values)
    out = picks.tolist() if hasattr(picks, "tolist") else list(picks)
    if na_mask is not None:
        for i in np.flatnonzero(na_mask).tolist():
            out[i] = None
    return column_array(frame_values(out))
