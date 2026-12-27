"""The value-keyed faker's native key input (see `faker_key_bytes` for the key bytes)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.internal.key_domain import column_key_domain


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
        array = pa.Array.from_pandas(source)
        # An object column carries no unit, so Arrow picks one and can merge two instants a
        # nanosecond apart; the reference keys the raw scalars and keeps them apart.
        if source.dtype.kind == "O" and pa.types.is_temporal(array.type):
            return None
        return array
    except (
        pa.ArrowInvalid,
        pa.ArrowTypeError,
        pa.ArrowNotImplementedError,
        OverflowError,
        UnicodeEncodeError,
    ):
        # A magnitude past int64, a mixed-type object column or a lone surrogate cannot become
        # one native Arrow array; the reference handles it over raw values, and refuses the
        # surrogate with the coded, value-free error.
        return None


def refuse_mixed_key_column(source: pd.Series) -> None:
    """One class per key column: an Arrow array of mixed classes would key by its first value."""
    if column_key_domain(source) is None:
        raise GenerationError(
            code=reasons.runtime.KEY_COLUMN_MIXED_TYPES,
            message="a key column holds values of more than one key class",
        )


__all__ = ["native_key_array", "refuse_mixed_key_column"]
