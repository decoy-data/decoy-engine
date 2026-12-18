"""The keyed input of a composite draw: one key per row, from a source series or framed bytes.

A masking handler frames each row's whole source tuple itself (`frame_row_keys` in the execution
layer) and passes the bytes as `keys`. A direct caller of `generate_bundle(source=...)` passes one
scalar column, and each present value is keyed through `faker_key_bytes`, the one encoder of
value-keyed draws. The generator checks that exactly one of the two is given and that there is one
input per requested row, and raises its own coded, value-free errors. A null scalar or a `None`
frame is a null row.
"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from decoy_engine.generation.pool._canonicalize import faker_key_bytes

__all__ = ["row_keys"]


def row_keys(source: pd.Series | None, keys: Sequence[bytes | None] | None) -> list[bytes | None]:
    """One key per row: `None` for a null row, else the bytes the draw derives from.

    The caller has checked that exactly one of `source` and `keys` is given.
    """
    if keys is not None:
        return list(keys)
    assert source is not None  # noqa: S101 -- the generator's guard
    is_null = source.isna().to_numpy()
    values = source.tolist()
    return [None if null else faker_key_bytes(v) for v, null in zip(values, is_null, strict=True)]
