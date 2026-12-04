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

from collections.abc import Iterator, Mapping
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine.generation._budget_ledger import GenerationBudgetExceeded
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
# Row cap per formatter call, so the word buffers stay small whatever the value width.
_DRAW_BATCH_ROWS = 1 << 24
# Byte cap per formatter call: Arrow strings use 32-bit offsets, so half of 2 GiB leaves room.
_DRAW_BATCH_BYTES = 1 << 30
# The most string payload one Arrow `pa.string()` array can hold (32-bit offsets).
_STRING_LIMIT = 2**31 - 1
# Widest text a uuid (36) or an int (sign plus 19 digits) can format to.
_UUID_WIDTH = 36
_INT_WIDTH = 20


class ComputedDrawStream:
    """One computed column: rows `[offset, offset + size)` from the column's word stream."""

    supports_array = True

    def __init__(self, spec: ComputedDrawSpec, ctx: GenDeriveContext) -> None:
        self._spec = spec
        self._per_value = _UUID_WORDS if spec.family == FAMILY_UUID else 1
        self._start = np.random.PCG64(ctx.base_int("draw")).state
        # Every choice leaves as text, as the reflected provider str-coerces its result.
        self._texts = pa.array([str(e) for e in spec.elements], type=pa.string())
        self._text_bytes = np.array([len(str(e).encode("utf-8")) for e in spec.elements], np.int64)
        if spec.family == FAMILY_UUID:
            self._width = _UUID_WIDTH
        elif spec.family == FAMILY_INT:
            self._width = _INT_WIDTH
        else:
            self._width = max(1, int(self._text_bytes.max(initial=1)))

    def _words(self, offset: int, size: int) -> np.ndarray[Any, Any]:
        bit_generator = np.random.PCG64()
        bit_generator.state = self._start
        bit_generator.advance(offset * self._per_value)
        words: np.ndarray[Any, Any] = bit_generator.random_raw(size * self._per_value)
        return words

    def _rows_per_chunk(self) -> int:
        return max(1, min(_DRAW_BATCH_ROWS, _DRAW_BATCH_BYTES // self._width))

    def _chunks(self, offset: int, size: int) -> Iterator[pa.Array]:
        """The only place bits become values, so no formatter call can pass the byte bound."""
        spec = self._spec
        step = self._rows_per_chunk()
        # An empty batch still yields one empty array, as a zero-row draw always has.
        for start in range(0, max(size, 1), step):
            n = min(step, size - start)
            words = self._words(offset + start, n)
            arr: pa.Array
            if spec.family == FAMILY_UUID:
                raw = words.astype("<u8", copy=False).view(np.uint8).reshape(n, 16)
                arr = uuid_from_bits(raw)
            elif spec.family == FAMILY_INT:
                arr = int_from_index(words % np.uint64(spec.count), lo=spec.lo, step=spec.step)
            else:
                index = pa.array(words % np.uint64(spec.count), type=pa.uint64())
                arr = pc.take(self._texts, index)  # type: ignore[no-untyped-call, unused-ignore]
            yield arr if arr.type == spec.output_type else pc.cast(arr, spec.output_type)

    def _payload_bytes(self, offset: int, size: int) -> int | None:
        """Exact text bytes of the rows, from the indexes alone; `None` for a numeric draw."""
        if self._spec.family == FAMILY_UUID:
            return size * _UUID_WIDTH
        if self._spec.family == FAMILY_INT:
            return None
        step = self._rows_per_chunk()
        total = 0
        for start in range(0, size, step):
            words = self._words(offset + start, min(step, size - start))
            counts = np.bincount(
                (words % np.uint64(self._spec.count)).astype(np.int64),
                minlength=len(self._text_bytes),
            )
            total += int(counts @ self._text_bytes)
        return total

    def next_array(self, offset: int, size: int) -> pa.Array:
        if size <= self._rows_per_chunk():
            return next(self._chunks(offset, size))
        total = self._payload_bytes(offset, size)
        if total is not None and total > _STRING_LIMIT:
            raise GenerationBudgetExceeded(
                code=reasons.runtime.GENERATION_BUDGET_EXCEEDED,
                message=(
                    f"a computed draw of {size} rows needs {total} string bytes, over the "
                    f"{_STRING_LIMIT} one Arrow string array holds; draw it in smaller batches."
                ),
            )
        return pa.concat_arrays(list(self._chunks(offset, size)))

    def next_batch(self, offset: int, size: int) -> list[Any]:
        """The values as text, which is what the per-row path returns."""
        values: list[Any] = []
        for arr in self._chunks(offset, size):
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
