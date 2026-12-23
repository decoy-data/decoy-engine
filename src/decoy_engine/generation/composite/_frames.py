"""The keyed input of a composite draw: one frame per row, from a source series or framed bytes.

A masking handler frames each row's whole source tuple with `frame_members` and passes the bytes as
`frames`, with the typed source of every output column. A direct caller of `generate_bundle(source=...)` passes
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
    required: Sequence[str],
    *,
    deterministic: bool,
) -> bool:
    """Whether a call carries the inputs of its path, and no inputs of the other.

    Masking is chosen by `frames`, never by whether a member source happens to be there. A framed
    call is deterministic, gives a typed source for every role in `required` (the generator's
    output columns, so every picked member and every kept role), and gives one value per row for
    each source. A call without frames (the `source=` path or the pool path) gives no member
    sources, so a stray map cannot switch a generator onto the masking branch."""
    if frames is None:
        return member_sources is None
    return (
        deterministic
        and member_sources is not None
        and all(role in member_sources for role in required)
        and all(len(s) == count for s in member_sources.values())
    )
