"""Per-column persistent generators for the unified generation core.

Each stream is created once per column and advanced `size=batch` per call, never re-created per
batch and never drawn as a full-length array and sliced. A stream's output for rows
`[offset, offset+size)` is a pure function of the envelope and the global row offset, which is
what makes the output independent of how the rows are partitioned into batches. The draws are
the ones the whole-table generators in `synthesize.py` make (same `GenDeriveContext` roots, same
RNG families), consumed incrementally:

- sequence: no RNG, `start + step * global_i`;
- categorical and lookup: one `random.Random(base_int("py"))`, `choices(k=batch)` per call
  (`ChoiceStream`);
- per-row faker: `seed_instance(row_int("faker", global_i))` then the provider;
- computed faker (uuid4, random_int, random_element): one persistent word stream, row-addressed;
- pooled faker: pool built once, then one persistent `default_rng(selection_seed)`; its picks can
  also leave as an Arrow array (`next_array`), which `stream/_batches.py` uses when no consumer
  needs Python values;
- reference (no repair): parent key set materialized once, one persistent `random.Random`;
- constant: no draw, the one configured value;
- distribution: one persistent `default_rng(base_int("dist"))`, `size` draws per call;
- inherit: no RNG; probes the parent rows the parent's batches left in the run's registry;
- windowed_date: no RNG state; each row derives its own offset from the global row index and
  its own same-batch anchor value (`transforms/windowed_date.py`), so it needs the sibling batch;
- null mask: one `default_rng(base_int("np")).random(size)` per call.

Sequential draws from one generator equal one longer draw (CPython `random.Random`, NumPy
`Generator`); the route-independence tests assert that over irregular partitions.
"""

from __future__ import annotations

import random
from contextlib import ExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine.generation import _faker_pool
from decoy_engine.generation import stream as gen_stream
from decoy_engine.generation._numeric_typing import _fits, sequence_affixes
from decoy_engine.generation.kinds import (
    ConstantStream,
    ParametricStream,
    lookup_digests,
    replay_ok,
    replay_randbelow,
)
from decoy_engine.generation.pool import (
    DEFAULT_POOL_SIZE,
    faker_pool_resident_bytes,
    int_from_index,
)
from decoy_engine.generation.relational import check_reference_pool
from decoy_engine.generation.statistical._stream import (
    open_statistical_stream,
    statistical_mask_context,
)
from decoy_engine.generation.stream._computed_draw import open_faker_type_stream
from decoy_engine.generation.stream._provider import open_provider_stream
from decoy_engine.generators.derivation import (
    TABLE_KEY,
    GenDeriveContext,
    column_identity,
    with_table,
)
from decoy_engine.internal.faker_locale import open_column_faker, requested_locale
from decoy_engine.internal.faker_setup import get_faker_providers

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from faker import Faker

    from decoy_engine.generation._budget_ledger import GenerationBudgetLedger
    from decoy_engine.generation.kinds import LookupList
    from decoy_engine.generation.pool import QualityWarning
    from decoy_engine.generation.relational import ParentRowsRegistry
    from decoy_engine.generation.statistical._stream import StatisticalTableEnd
    from decoy_engine.generation.stream._inputs import ColumnInputs


class ColumnStream(Protocol):
    def next_batch(self, offset: int, size: int) -> list[Any]: ...


class WindowedDateStream:
    """A date within a window of a same-table anchor column emitted earlier in the same batch.

    The per-row offset RNG is re-derived from (job seed, column namespace, global row index), so
    the stream holds no draw state and a row's value cannot depend on how rows are batched. A
    null anchor propagates to null without a draw; an invalid one raises `WindowedDateError`
    (the shared `apply_windowed_date` owns both rules, so the legacy path behaves identically).
    """

    def __init__(self, col: dict[str, Any], seed: int) -> None:
        from decoy_engine.transforms.windowed_date import WindowedDateConfig

        cfg: dict[str, Any] = {"anchor": gen_stream.sibling_input(col, "windowed_date") or ""}
        for key in ("min_days", "max_days", "distribution", "preserve_values"):
            if key in col:
                cfg[key] = col[key]
        self._config = WindowedDateConfig.from_dict(cfg)
        self._seed = seed.to_bytes(8, "big")
        self._namespace = f"windowed_date/{column_identity(col)}"

    @property
    def anchor(self) -> str:
        return self._config.anchor

    def next_batch(self, offset: int, size: int) -> list[Any]:
        raise ValueError("windowed_date needs its anchor batch; call next_batch_from")

    def next_batch_from(
        self, offset: int, size: int, siblings: Mapping[str, list[Any]]
    ) -> list[Any]:
        from decoy_engine.transforms.windowed_date import apply_windowed_date

        # object dtype keeps every cell as the Python value the stream emitted (a str, a date,
        # or None); pandas inference would turn a null into NaN and an all-null batch into float.
        anchor = pd.Series(siblings[self._config.anchor], dtype=object)
        df = pd.DataFrame({self._config.anchor: anchor})
        return list(
            apply_windowed_date(self._config, df, self._seed, self._namespace, row_offset=offset)
        )


class KeyPool:
    """Insertion-order unique, None-dropped key set of one referenced parent column.

    Insertion order matters: `random.choice(ref_vals)` indexes into it, so a sorted or hashed
    order would change which parent a child row picks.
    """

    def __init__(self) -> None:
        self.keys: list[Any] = []
        self._seen: set[Any] = set()

    def add(self, values: list[Any]) -> None:
        for v in values:
            if v is None or v in self._seen:
                continue
            self._seen.add(v)
            self.keys.append(v)

    def seal(self) -> list[Any]:
        """Drop the membership set once the parent is complete; only the ordered keys remain."""
        self._seen = set()
        return self.keys


class SequenceStream:
    """`start + step * i` per global row, as ints (`numeric`) or as padded, affixed text.

    With `rows` given (the streamed route) and every planned value inside int64, the stream can
    also hand a batch over as an Arrow array. Without `rows` it cannot bound the values, so it
    keeps the list path.
    """

    def __init__(
        self, col: dict[str, Any], *, numeric: bool = False, rows: int | None = None
    ) -> None:
        self._start = int(col.get("start", 1))
        self._step = int(col.get("step", 1))
        self._prefix, self._suffix = sequence_affixes(col)
        self._pad = int(col.get("pad_length", 0))
        self._numeric = numeric
        self._rows = rows
        self._vector = rows is not None and _fits(
            self._start, self._start + max(rows - 1, 0) * self._step
        )

    @property
    def supports_array(self) -> bool:
        return self._vector

    def next_array(self, offset: int, size: int) -> pa.Array:
        # numpy wraps silently, so a read past the planned rows takes the exact Python loop.
        if self._rows is None or offset + size > self._rows:
            return pa.array(self.next_batch(offset, size), type=self._type())
        values = int_from_index(
            np.arange(offset, offset + size, dtype=np.int64), lo=self._start, step=self._step
        )
        if self._numeric:
            return values
        body = pc.cast(values, pa.string())
        if self._pad > 0:
            body = _zfill(body, self._pad)
        return pc.binary_join_element_wise(  # type: ignore[attr-defined, no-any-return, no-untyped-call, unused-ignore]
            pa.scalar(self._prefix), body, pa.scalar(self._suffix), ""
        )

    def _type(self) -> pa.DataType:
        return pa.int64() if self._numeric else pa.string()

    def next_batch(self, offset: int, size: int) -> list[Any]:
        if self._numeric:
            return [self._start + i * self._step for i in range(offset, offset + size)]
        out: list[Any] = []
        for i in range(offset, offset + size):
            value = self._start + i * self._step
            body = str(value).zfill(self._pad) if self._pad > 0 else str(value)
            out.append(f"{self._prefix}{body}{self._suffix}")
        return out


def _zfill(text: pa.Array, width: int) -> pa.Array:
    """`str.zfill(width)` over int64 text: a leading sign stays in front of the zeros."""
    negative = pc.starts_with(text, "-")  # type: ignore[attr-defined, unused-ignore]
    digits = pc.if_else(negative, pc.utf8_slice_codeunits(text, 1), text)  # type: ignore[attr-defined, unused-ignore]
    padded = pc.utf8_lpad(digits, width=width, padding="0")  # type: ignore[attr-defined, unused-ignore]
    short = pc.utf8_lpad(digits, width=max(width - 1, 0), padding="0")  # type: ignore[attr-defined, unused-ignore]
    signed = pc.binary_join_element_wise(pa.scalar("-"), short, "")  # type: ignore[attr-defined, unused-ignore]
    return pc.if_else(negative, signed, padded)  # type: ignore[no-any-return, attr-defined, unused-ignore]


class ChoiceStream:
    """Weighted or uniform picks from a fixed list, one persistent `random.Random`.

    `choices` draws one `random()` per pick, so two calls of sizes b and c equal one call of
    size b + c. `categorical` and `lookup` both build one; they still seed differently because
    the seed fingerprint holds the column type.
    """

    def __init__(
        self, values: Sequence[Any], weights: Sequence[float] | None, ctx: GenDeriveContext
    ) -> None:
        self._values = values
        self._weights = weights
        # Instance-local Random: same Mersenne Twister state init as random.seed, thread-safe.
        self._rng = random.Random(ctx.base_int("py"))

    def next_batch(self, offset: int, size: int) -> list[Any]:
        return self._rng.choices(self._values, weights=self._weights, k=size)


class CategoricalStream(ChoiceStream):
    def __init__(self, col: dict[str, Any], ctx: GenDeriveContext) -> None:
        super().__init__(
            col.get("categories", ["Category A", "Category B"]), col.get("weights"), ctx
        )


class PerRowFakerStream:
    """Provider and Faker instance resolved once per column, then seeded per global row."""

    def __init__(
        self,
        col: dict[str, Any],
        ctx: GenDeriveContext,
        seed: int,
        instance_default_locale: str | None,
        provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
    ) -> None:
        from decoy_engine.generation.synthesize import _get_default_faker

        faker_type = col.get("faker_type", _faker_pool.DEFAULT_FAKER_TYPE)
        raw_kwargs = col.get("faker_kwargs") or {}
        self._kwargs: dict[str, Any] = raw_kwargs if isinstance(raw_kwargs, dict) else {}
        self._ctx = ctx
        self._inst, pre_seed = open_column_faker(
            col.get("locale"), instance_default_locale, seed, _get_default_faker
        )
        providers = get_faker_providers(self._inst, provider_snapshot=provider_snapshot)
        self._provider = providers.get(faker_type) or providers["word"]
        if pre_seed is not None:
            self._inst.seed_instance(pre_seed)

    def next_batch(self, offset: int, size: int) -> list[Any]:
        out: list[Any] = []
        for i in range(offset, offset + size):
            self._inst.seed_instance(self._ctx.row_int("faker", i))
            out.append(self._provider(**self._kwargs))
        return out


class PooledFakerStream:
    def __init__(self, selector: _faker_pool.PooledSelector) -> None:
        self._selector = selector

    @property
    def supports_array(self) -> bool:
        return self._selector.has_arrow

    def next_batch(self, offset: int, size: int) -> list[Any]:
        return self._selector.select(size)

    def next_array(self, offset: int, size: int) -> pa.Array:
        return self._selector.take(size)


# Indices drawn per replay call: scratch stays one chunk whatever the batch size.
_REPLAY_CHUNK = 4096
# `choice` over fewer keys than this reads one 32-bit word per try.
_REPLAY_POOL_LIMIT = 2**32


class ReferenceStream:
    """Reference column without cardinality repair, over an already-sealed parent key list.

    The pool check runs here, once per column stream and before the first batch, so the streamed
    route refuses and warns exactly as the whole-table draw does.
    """

    def __init__(
        self,
        col: dict[str, Any],
        ctx: GenDeriveContext,
        ref_vals: list[Any],
        *,
        rows: int,
        policy: str | None = None,
        on_warning: Callable[[QualityWarning], None] | None = None,
    ) -> None:
        check_reference_pool(col, ref_vals, rows, policy, col.get(TABLE_KEY), on_warning)
        self._vals = ref_vals
        self._distribution = col.get("distribution", "random")
        self._weights = col.get("weights") or None
        self._rng = random.Random(ctx.base_int("py"))
        # Decided once per stream: only `random` over a non-empty pool that `getrandbits` serves
        # in one word replays `choice`. Every other shape keeps the per-row draw below.
        self._replay = (
            self._distribution == "random"
            and 0 < len(ref_vals) < _REPLAY_POOL_LIMIT
            and replay_ok()
        )

    def next_batch(self, offset: int, size: int) -> list[Any]:
        if not self._vals:
            return [None] * size
        if self._replay:
            return self._replayed(size)
        out: list[Any] = []
        for i in range(offset, offset + size):
            if self._distribution == "sequential":
                out.append(self._vals[i % len(self._vals)])
            elif self._distribution == "weighted":
                out.append(self._rng.choices(self._vals, weights=self._weights, k=1)[0])
            else:
                out.append(self._rng.choice(self._vals))
        return out

    def _replayed(self, size: int) -> list[Any]:
        """`choice` per row, with the indices drawn in chunks and the keys gathered from the list."""
        vals = self._vals
        out: list[Any] = []
        for start in range(0, size, _REPLAY_CHUNK):
            idx = replay_randbelow(self._rng, len(vals), min(_REPLAY_CHUNK, size - start))
            out.extend([vals[i] for i in idx.tolist()])
        return out


class NullMaskedStream:
    """Wraps a stream with the V1 `null_probability` mask: one persistent `default_rng` draw."""

    def __init__(self, inner: ColumnStream, ctx: GenDeriveContext, probability: float) -> None:
        self._inner = inner
        self._p = probability
        self._rng = np.random.default_rng(ctx.base_int("np"))

    @property
    def supports_array(self) -> bool:
        # A masked string constant stays on the list path at any width: a large batch of
        # repeated bytes can pass the 2 GiB string offset limit before the mask runs.
        if getattr(self._inner, "repeats_string", False):
            return False
        return supports_array(self._inner)

    def next_array(self, offset: int, size: int) -> pa.Array:
        """The inner array with the same mask positions nulled.

        A take whose index is null gives a null slot with no value bytes, as `pa.array` does for
        a `None` cell on the list path, so the written buffers match that path. `if_else` would
        keep the generated value's bytes under each null.
        """
        arr: pa.Array = self._inner.next_array(offset, size)  # type: ignore[attr-defined]
        masked = self._rng.random(size) < self._p
        positions = pa.array(np.arange(size, dtype=np.int64), mask=masked)
        return pc.take(arr, positions)  # type: ignore[no-untyped-call, unused-ignore]

    def next_batch(self, offset: int, size: int) -> list[Any]:
        return self.next_batch_from(offset, size, {})

    def next_batch_from(
        self, offset: int, size: int, siblings: Mapping[str, list[Any]]
    ) -> list[Any]:
        values = draw_batch(self._inner, offset, size, siblings)
        for idx in np.flatnonzero(self._rng.random(size) < self._p):
            values[int(idx)] = None
        return values


def supports_array(stream: object) -> bool:
    """True when the stream can hand a batch over as an Arrow array (`next_array`)."""
    return getattr(stream, "supports_array", False) is True


def draw_batch(
    stream: ColumnStream, offset: int, size: int, siblings: Mapping[str, list[Any]]
) -> list[Any]:
    """Draw one batch, handing the already-emitted sibling batches to a stream that reads them."""
    from_siblings = getattr(stream, "next_batch_from", None)
    if from_siblings is not None:
        return from_siblings(offset, size, siblings)
    return stream.next_batch(offset, size)


def make_column_stream(
    col: dict[str, Any],
    *,
    table: str,
    rows: int,
    seed: int,
    derive_key: Any,
    instance_default_locale: str | None,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
    key_pools: Mapping[tuple[str, str], list[Any]],
    key_columns: frozenset[tuple[str, str]],
    ledger: GenerationBudgetLedger,
    stage: ExitStack,
    faker_payload: int | None,
    numeric: bool = False,
    reference_policy: str | None = None,
    on_warning: Callable[[QualityWarning], None] | None = None,
    inputs: ColumnInputs | None = None,
    table_end: StatisticalTableEnd | None = None,
    parent_rows: ParentRowsRegistry | None = None,
) -> ColumnStream:
    """Build one column's stream. Reservations taken here live until `stage` closes."""
    col = with_table(col, table)
    kind = col.get("type")
    if kind == "statistical":
        # Before the generic ctx: with no digests it would hash `snapshot_file` off disk.
        spec = inputs.statistical_specs.get((table, str(col["name"]))) if inputs else None
        if spec is None:
            raise ValueError(f"statistical column {col.get('name')!r} has no pinned spec")
        stream = open_statistical_stream(col, spec, derive_key, seed)
        if table_end is not None:
            table_end.register(str(col["name"]), stream)
        p = float(col.get("null_probability") or 0.0)
        # The mask seed follows legacy, not the pinned digest (`statistical_mask_context`).
        return (
            NullMaskedStream(
                stream, statistical_mask_context(col, table, derive_key, seed, inputs), p
            )
            if p > 0 and inputs is not None
            else stream
        )
    lookup = _lookup_list(col, table, inputs) if kind == "lookup" else None
    ctx = GenDeriveContext.for_column(
        derive_key=derive_key,
        column_config=col,
        fallback_seed=seed,
        content_digests=lookup_digests(col, lookup),
    )
    inner: ColumnStream
    if kind == "sequence":
        inner = SequenceStream(col, numeric=numeric, rows=rows)
    elif kind == "categorical":
        inner = CategoricalStream(col, ctx)
    elif kind == "lookup":
        found = _lookup_list(col, table, inputs)
        inner = ChoiceStream(found.values, found.weights, ctx)
    elif kind == "provider":
        inner = open_provider_stream(
            col,
            ctx,
            instance_default_locale,
            label=f"{table}.{col['name']}",
            ledger=ledger,
            stage=stage,
        )
    elif kind == "faker":
        inner = faker_column_stream(
            col,
            ctx,
            seed,
            instance_default_locale,
            provider_snapshot,
            numeric=numeric,
            pool=_PoolAdmission(
                f"{table}.{col['name']}", rows, key_columns, ledger, stage, faker_payload
            ),
        )
    elif kind == "reference":
        inner = ReferenceStream(
            col,
            ctx,
            key_pools[(col["reference_table"], col["reference_column"])],
            rows=rows,
            policy=reference_policy,
            on_warning=on_warning,
        )
    elif kind == "windowed_date":
        inner = WindowedDateStream(col, seed)
    elif kind == "inherit":
        if parent_rows is None:
            raise ValueError(f"inherit column {col.get('name')!r} has no parent rows")
        inner = parent_rows.open_stream(table, str(col["name"]))
    elif kind == "constant":
        inner = ConstantStream(col)
    elif kind == "distribution":
        inner = ParametricStream(col, ctx)
    else:
        raise ValueError(f"column {col.get('name')!r}: type {kind!r} has no streamed generator")
    null_prob = float(col.get("null_probability") or 0.0)
    return NullMaskedStream(inner, ctx, null_prob) if null_prob > 0 else inner


def _lookup_list(col: dict[str, Any], table: str, inputs: ColumnInputs | None) -> LookupList:
    """The list the plan pinned for a `lookup` column; a missing entry raises as the resident draw."""
    found = inputs.lookup_lists.get((table, str(col.get("name")))) if inputs else None
    if found is None:
        raise ValueError(f"lookup column {col.get('name')!r} has no pinned lookup list")
    return found


def faker_column_stream(
    col: dict[str, Any],
    ctx: GenDeriveContext,
    seed: int,
    instance_default_locale: str | None,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
    *,
    numeric: bool,
    pool: _PoolAdmission | None,
) -> ColumnStream:
    """The one place a `faker` column picks its draw: computed, pooled or per row.

    A computed draw (uuid4, random_int, random_element) wins unless a custom provider claims the
    name. `pool` carries what pool admission and its byte reservation need; a caller with no
    table row count (the window read) passes `None` and so never pools.
    """
    computed = open_faker_type_stream(
        col, ctx, numeric=numeric, provider_snapshot=provider_snapshot
    )
    if computed is not None:
        return computed
    if pool is not None:
        pooled = _pooled_faker_stream(col, ctx, instance_default_locale, provider_snapshot, pool)
        if pooled is not None:
            return pooled
    return PerRowFakerStream(col, ctx, seed, instance_default_locale, provider_snapshot)


@dataclass(frozen=True)
class _PoolAdmission:
    label: str
    rows: int
    key_columns: frozenset[tuple[str, str]]
    ledger: GenerationBudgetLedger
    stage: ExitStack
    faker_payload: int | None


def _pooled_faker_stream(
    col: dict[str, Any],
    ctx: GenDeriveContext,
    instance_default_locale: str | None,
    provider_snapshot: Mapping[str, Callable[[Faker], Any]] | None,
    pool: _PoolAdmission,
) -> PooledFakerStream | None:
    faker_type = col.get("faker_type", _faker_pool.DEFAULT_FAKER_TYPE)
    requested = requested_locale(col.get("locale"), instance_default_locale)
    # Pool admission is the TABLE row count, fixed for the column before the first batch.
    opted_out = _faker_pool.pool_opted_out(col, table=col[TABLE_KEY], key_columns=pool.key_columns)
    if not _faker_pool.pool_eligible(faker_type, requested, pool.rows, opted_out=opted_out):
        return None
    raw_kwargs = col.get("faker_kwargs") or {}
    # Reserve before the provider calls that build the pool allocate anything.
    reservation = pool.ledger.reserve(
        f"faker_pool_build:{pool.label}",
        faker_pool_resident_bytes(
            DEFAULT_POOL_SIZE, pool.faker_payload if pool.faker_payload is not None else 0
        ),
    )
    selector = _faker_pool.open_pooled_selector(
        faker_type=faker_type,
        faker_kwargs=raw_kwargs if isinstance(raw_kwargs, dict) else {},
        gen_ctx=ctx,
        effective_locale=requested,
        provider_snapshot=provider_snapshot,
    )
    if selector is None:
        reservation.release()
        return None
    pool.stage.callback(reservation.release)
    return PooledFakerStream(selector)


__all__ = [
    "CategoricalStream",
    "ChoiceStream",
    "ColumnStream",
    "KeyPool",
    "NullMaskedStream",
    "PerRowFakerStream",
    "PooledFakerStream",
    "ReferenceStream",
    "SequenceStream",
    "WindowedDateStream",
    "draw_batch",
    "faker_column_stream",
    "make_column_stream",
    "supports_array",
]
