"""The keyed input of a composite draw: one frame per row, from a source series or framed bytes.

A masking handler frames each row's whole source tuple with `frame_members` and passes the bytes as `frames`. A direct caller of `generate_bundle(source=...)` passes
one scalar column, and each present value is keyed through `faker_key_bytes`, the one encoder of
value-keyed draws. The generator checks that exactly one of the two is given and that there is one
input per requested row, and raises its own coded, value-free errors. A null scalar or a `None`
frame is a null row.
"""

from __future__ import annotations

import struct
from collections.abc import Mapping, Sequence
from typing import Any

import pandas as pd

from decoy_engine.generation.pool._canonicalize import faker_key_bytes

__all__ = ["frame_members", "member_inputs_complete", "row_frames"]

_ABSENT = b"\x00"
_PRESENT = b"\x01"


def frame_members(members: Sequence[pd.Series[Any]]) -> list[bytes | None]:
    """One framed key per row from the source members, in role order; `None` for an all-null row."""
    nulls = [m.isna().to_numpy() for m in members]
    values = [m.tolist() for m in members]
    framed: list[bytes | None] = []
    for row in range(len(members[0]) if members else 0):
        parts: list[bytes] = []
        for member_nulls, member_values in zip(nulls, values, strict=True):
            if member_nulls[row]:
                parts.append(_ABSENT)
                continue
            body = faker_key_bytes(member_values[row])
            parts += [_PRESENT, struct.pack(">I", len(body)), body]
        framed.append(None if all(n[row] for n in nulls) else b"".join(parts))
    return framed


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


def member_inputs_complete(
    frames: Sequence[bytes | None] | None,
    member_sources: Mapping[str, pd.Series] | None,
    count: int,
    kept: Sequence[str] = (),
) -> bool:
    """Whether a framed call carries its typed member inputs: one value per row for each source.

    A keyed draw that excludes the row's own city, zip or street reads the typed source of each
    declared role it is given, never the opaque frame bytes, and leaves out nothing for a role it
    is not given. A role in `kept` must be given: an absent one would read as null and the draw
    could leave the kept value. A call with `frames` and no sources cannot draw; a call with
    `source` (one scalar column) has no frames and is not asked."""
    if frames is None:
        return True
    return (
        member_sources is not None
        and all(role in member_sources for role in kept)
        and all(len(s) == count for s in member_sources.values())
    )
