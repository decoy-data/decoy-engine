"""Generate-side computed draws: uuid, bounded integer and element choice from one word stream.

A column owns one `PCG64` seeded from its `GenDeriveContext`. Each value takes a fixed number of
raw 64-bit words (uuid two, the others one), so a value is a pure function of its row number:
`next_array(offset, size)` restarts from the saved state and advances `offset * words`. Batch
layout, call order and the whole-table draw cannot change a column; `next_batch` draws in
bounded physical batches so no Arrow string offset can pass 32 bits. `Generator.integers` is not
used: it buffers 32-bit halves inside one call, so two calls would not equal one long call.

Bits become values through the shared formatter in `generation.pool` (the masking side uses the
same one), under the exact type the compiled `ComputedDrawSpec` pins.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine.generation.pool import (
    ComputedDrawSpec,
    computed_draw_spec,
    int_from_index,
    uuid_from_bits,
)
from decoy_engine.generators.derivation import GenDeriveContext
from decoy_engine.internal.faker_setup import has_custom_faker_override
from decoy_engine.providers_v2 import FAMILY_INT, FAMILY_UUID

__all__ = [
    "ComputedDrawStream",
    "computed_provider_stream",
    "faker_type_draw_spec",
    "open_faker_type_stream",
]

_UUID_WORDS = 2
# Arrow strings use 32-bit offsets; a uuid is 36 bytes, so one formatter call overflows at
# 59,652,324 rows. 2**24 rows keeps every batch far below that.
_DRAW_BATCH_ROWS = 1 << 24


class ComputedDrawStream:
    """One computed column: rows `[offset, offset + size)` from the column's word stream."""

    supports_array = True

    def __init__(self, spec: ComputedDrawSpec, ctx: GenDeriveContext) -> None:
        self._spec = spec
        self._per_value = _UUID_WORDS if spec.family == FAMILY_UUID else 1
        self._start = np.random.PCG64(ctx.base_int("draw")).state
        # Every choice leaves as text, as the reflected provider str-coerces its result.
        self._texts = pa.array([str(e) for e in spec.elements], type=pa.string())

    def _words(self, offset: int, size: int) -> np.ndarray[Any, Any]:
        bit_generator = np.random.PCG64()
        bit_generator.state = self._start
        bit_generator.advance(offset * self._per_value)
        words: np.ndarray[Any, Any] = bit_generator.random_raw(size * self._per_value)
        return words

    def next_array(self, offset: int, size: int) -> pa.Array:
        words = self._words(offset, size)
        spec = self._spec
        arr: pa.Array
        if spec.family == FAMILY_UUID:
            raw = words.astype("<u8", copy=False).view(np.uint8).reshape(size, 16)
            arr = uuid_from_bits(raw)
        elif spec.family == FAMILY_INT:
            arr = int_from_index(words % np.uint64(spec.count), lo=spec.lo, step=spec.step)
        else:
            index = pa.array(words % np.uint64(spec.count), type=pa.uint64())
            arr = pc.take(self._texts, index)  # type: ignore[no-untyped-call, unused-ignore]
        return arr if arr.type == spec.output_type else pc.cast(arr, spec.output_type)

    def next_batch(self, offset: int, size: int) -> list[Any]:
        """The values as text, which is what the per-row path returns."""
        values: list[Any] = []
        for start in range(0, size, _DRAW_BATCH_ROWS):
            arr = self.next_array(offset + start, min(_DRAW_BATCH_ROWS, size - start))
            if arr.type != pa.string():
                arr = pc.cast(arr, pa.string())
            values.extend(arr.to_pylist())
        return values


def faker_type_draw_spec(
    col: Mapping[str, Any], *, numeric: bool, provider_snapshot: Mapping[str, Any] | None
) -> ComputedDrawSpec | None:
    """The spec for a `faker_type` column on a computed draw, or `None` to stay per row.

    `numeric` says numeric typing made the column int64; every other computed column is text,
    which is what the reflected providers return. A shape outside the contract, a unique column
    or a custom provider that claims the name keeps the per-row path.
    """
    name = col.get("faker_type")
    if not isinstance(name, str) or col.get("unique") is True:
        return None
    raw = col.get("faker_kwargs") or {}
    spec = computed_draw_spec(
        "faker_type",
        name,
        raw if isinstance(raw, dict) else {},
        planned_output_type=pa.int64() if numeric else pa.string(),
    )
    # `uuid` and `random_int_range` are registry aliases, not Faker methods.
    if spec is None or spec.contract.faker_type != name:
        return None
    if has_custom_faker_override(name, provider_snapshot):
        return None
    return spec


def open_faker_type_stream(
    col: Mapping[str, Any],
    ctx: GenDeriveContext,
    *,
    numeric: bool,
    provider_snapshot: Mapping[str, Any] | None,
) -> ComputedDrawStream | None:
    """The stream for a `faker_type` column on a computed draw, or `None` to stay per row."""
    spec = faker_type_draw_spec(col, numeric=numeric, provider_snapshot=provider_snapshot)
    return None if spec is None else ComputedDrawStream(spec, ctx)


def computed_provider_stream(col: Mapping[str, Any], ctx: GenDeriveContext) -> ComputedDrawStream:
    """The stream for a `provider` column on a computed draw (text, every non-null value)."""
    spec = computed_draw_spec("provider", str(col.get("provider")), None)
    if spec is None:
        raise ValueError("provider is not a computed draw")
    return ComputedDrawStream(spec, ctx)
