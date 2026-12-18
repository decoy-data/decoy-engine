"""The keyed input of a composite draw: one frame per row, from a source series or framed bytes.

A masking handler frames each row's whole source tuple itself (`frame_members` in the execution
layer) and passes the bytes as `frames`. A direct caller of `generate_bundle(source=...)` passes
one scalar column, and each present value is keyed through `faker_key_bytes`, the one encoder of
value-keyed draws. The generator checks that exactly one of the two is given and that there is one
input per requested row, and raises its own coded, value-free errors. A null scalar or a `None`
frame is a null row.
"""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from decoy_engine.generation.pool._canonicalize import faker_key_bytes

__all__ = ["row_frames"]


def row_frames(
    source: pd.Series | None, frames: Sequence[bytes | None] | None
) -> list[bytes | None]:
    """One frame per row: `None` for a null row, else the bytes the draw derives from.

    The caller has checked that exactly one of `source` and `frames` is given.
    """
    if frames is not None:
        return list(frames)
    assert source is not None  # noqa: S101 -- the generator's guard
    is_null = source.isna().to_numpy()
    values = source.tolist()
    return [None if null else faker_key_bytes(v) for v, null in zip(values, is_null, strict=True)]
