"""The value-keyed faker's native key input (see `faker_key_bytes` for the key bytes)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pyarrow as pa


def native_key_array(source: pd.Series) -> pa.Array | None:
    """`source` as the one Arrow array the compiled kernel keys, or None for the reference.

    A float column whose values are all integers inside int64 goes native as int64: its keys equal
    the integer keys (`faker_key_bytes`). A fraction, an infinity or a naive timestamp has no
    native key, so the compiled kernel declines it and the reference keys the list instead.
    """
    try:
        if source.dtype.kind == "f":
            values = source.to_numpy(dtype="float64")
            if not (
                np.isfinite(values).all()
                and (values == np.floor(values)).all()
                and (np.abs(values) < 2.0**63).all()
            ):
                return None
            return pa.array(values.astype("int64"))
        return pa.Array.from_pandas(source)
    except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError, OverflowError):
        # A magnitude past int64 or a mixed-type object column cannot become one native
        # Arrow array; the reference handles it over raw values.
        return None


__all__ = ["native_key_array"]
