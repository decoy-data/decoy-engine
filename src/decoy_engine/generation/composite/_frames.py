"""The keyed input of a composite draw: one frame per row, from a source series or framed bytes.

A masking handler frames each row's whole source tuple with `frame_members` and passes the bytes as
`frames`, with the typed source of every output column. A direct caller of `generate_bundle(source=...)` passes
one scalar column, and each present value is keyed through `faker_key_bytes`, the one encoder of
value-keyed draws. The generator checks that exactly one of the two is given and that there is one
input per requested row, and raises its own coded, value-free errors. A null scalar or a `None`
frame is a null row.

The module also owns the one member draw over those frames: `RowLatents` holds each row's first
derive and `member_slots` turns it into a pool slot that is never the row's own source value. Both
read the same frames, and keeping them together adds no pandas importer.
"""

from __future__ import annotations

import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine.determinism import derive
from decoy_engine.generation.composite._errors import CompositeError
from decoy_engine.generation.pool import SlotSet, keyed_slots
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.internal.cell_codes import null_mask
from decoy_engine.providers_v2._adapter import ProviderSpec

__all__ = [
    "RowLatents",
    "frame_members",
    "member_inputs_complete",
    "member_slots",
    "row_frames",
]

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


_WORD = 8
_PARTS = 4


@dataclass(eq=False)
class RowLatents:
    """The first derive of every row, as four big-endian 64-bit words, plus the masking inputs.

    `masking` is `frames is not None` and is the only switch between the generation path and the
    masking path. A null frame is a null row: its words stay zero and `present` is false."""

    spec: ProviderSpec
    namespace: str
    frames: list[bytes | None]
    present: np.ndarray
    words: np.ndarray
    masking: bool
    member_sources: Mapping[str, pd.Series] | None
    redraws: dict[tuple[int, str], bytes] = field(default_factory=dict)

    @classmethod
    def build(
        cls,
        spec: ProviderSpec,
        namespace: str,
        *,
        source: pd.Series | None,
        frames: Sequence[bytes | None] | None,
        member_sources: Mapping[str, pd.Series] | None,
    ) -> RowLatents:
        rows = row_frames(source, frames)
        assert spec.seed is not None  # noqa: S101 -- generate_bundle resolves the seed first
        buf = bytearray(32 * len(rows))
        present = np.zeros(len(rows), dtype=np.bool_)
        for i, frame in enumerate(rows):
            if frame is not None:
                buf[32 * i : 32 * i + 32] = derive(spec.seed, namespace, frame)
                present[i] = True
        words = np.frombuffer(buf, dtype=">u8").reshape(len(rows), _PARTS)
        return cls(spec, namespace, rows, present, words, frames is not None, member_sources)

    def pick(self, part: int, size: int) -> np.ndarray:
        """`word[part] % size` for every row (null rows give 0)."""
        return (self.words[:, part] % np.uint64(size)).astype(np.int64)

    def pick_at(self, row: int, part: int, size: int) -> int:
        """`pick` for one row, with that row's own size."""
        return int(self.words[row, part] % np.uint64(size))

    def part_bytes(self, row: int, part: int) -> bytes:
        """The raw 8 bytes of one word of one row."""
        return int(self.words[row, part]).to_bytes(_WORD, "big")

    def latent(self, row: int, suffix: str) -> bytes:
        """The 32 derived bytes of a row under `namespace + suffix`, kept for the second member."""
        key = (row, suffix)
        got = self.redraws.get(key)
        if got is None:
            frame = self.frames[row]
            assert frame is not None  # noqa: S101 -- callers redraw present rows only
            assert self.spec.seed is not None  # noqa: S101 -- the resolved seed
            got = derive(self.spec.seed, self.namespace + suffix, frame)
            self.redraws[key] = got
        return got

    def member_source(self, column: str) -> pd.Series | None:
        """The typed source of a member column; None when not masking."""
        if not self.masking:
            return None
        if self.member_sources is None or column not in self.member_sources:
            raise CompositeError(
                code=reasons.plan.DETERMINISTIC_REQUIRES_SOURCE_AND_SEED,
                message="A masking draw needs the typed source of every member.",
            )
        return self.member_sources[column]


def member_slots(
    latents: RowLatents, part: int, values: Sequence[object] | np.ndarray, column: str
) -> np.ndarray:
    """One pool slot per row for a member: the first pick, and when masking never the cell's own value.

    A present, non-null source cell whose first pick equals it is redrawn by `keyed_slots`, keyed
    under `OWN_SUFFIX`. Every other row keeps its first pick, so an allowed pick keeps its bytes."""
    first = latents.pick(part, len(values))
    source = latents.member_source(column)
    if source is None:
        return first
    source = source.reset_index(drop=True)
    at = np.flatnonzero(latents.present & ~null_mask(source))
    if not at.size:
        return first

    def _draw(pos: np.ndarray, suffix: str, size: int) -> np.ndarray:
        if suffix == "":
            return latents.pick(part, size)[at[pos]]
        lo = _WORD * part
        return np.fromiter(
            (
                int.from_bytes(latents.latent(int(at[p]), suffix)[lo : lo + _WORD], "big") % size
                for p in pos
            ),
            dtype=np.int64,
            count=len(pos),
        )

    first[at] = keyed_slots(source.iloc[at], SlotSet.of(values), draw=_draw)
    return first
