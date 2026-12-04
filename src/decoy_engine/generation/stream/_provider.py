"""A `provider` column as one persistent stream (GEN-STREAM-ALL S2b).

`DRAW_STREAMS` is the table of draw paths that stream, keyed by `draw_path` (the capability rule
`kinds/_provider.py` owns). Each opener returns a function of the global row range, built once:

- `pool`: the pool is built once; picks come from one persistent `default_rng(selection_seed)`,
  `size` indices per call, which is the draw the whole-table sampler makes in one call;
- `computed`: one word stream per column (`_computed_draw.py`), a pure function of the row number;
- `keyed`: each row draws through the keyed adapter path with its global row number as the source
  value, so a batch needs no state.

`batch` has no row. The seeded batch call builds a fresh Faker per call, so two calls restart the
sequence and a split would repeat values; the whole-table draw stays the only route for it.

Every draw runs inside `guarded_values` and maps through `as_text`, the #778 error boundary, so a
failure carries the fixed text with no cause and no context.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np

from decoy_engine import reasons
from decoy_engine.determinism import seed_bytes_to_int
from decoy_engine.generation.kinds._provider import (
    as_text,
    draw_path,
    guarded_values,
    keyed_draw,
)
from decoy_engine.generation.pool import DEFAULT_POOL_SIZE, PoolBuilder, faker_pool_resident_bytes
from decoy_engine.generation.pool._value_pool import pool_pick
from decoy_engine.generation.stream._computed_draw import computed_provider_stream
from decoy_engine.generators.derivation import TABLE_KEY, GenDeriveContext, pool_seeds
from decoy_engine.internal.faker_locale import effective_locale
from decoy_engine.providers_v2 import ProviderError, get_default_registry
from decoy_engine.providers_v2._faker_adapter import custom_provider_names

if TYPE_CHECKING:
    from contextlib import ExitStack

    from decoy_engine.generation._budget_ledger import GenerationBudgetLedger
    from decoy_engine.providers_v2 import ProviderRegistry

RowDraw = Callable[[int, int], list[Any]]


class _Opener(Protocol):
    def __call__(
        self, col: dict[str, Any], ctx: GenDeriveContext, registry: ProviderRegistry, locale: str
    ) -> RowDraw: ...


def _open_pool(
    col: dict[str, Any], ctx: GenDeriveContext, registry: ProviderRegistry, locale: str
) -> RowDraw:
    build_seed, selection_seed = pool_seeds(ctx)
    pool = PoolBuilder(registry).build(
        str(col.get("provider")), size=DEFAULT_POOL_SIZE, job_seed=build_seed, locale=locale
    )
    rng = np.random.default_rng(seed_bytes_to_int(selection_seed))
    return lambda _offset, size: list(pool_pick(pool, rng.integers(0, pool.size, size=size)))


def _open_keyed(
    col: dict[str, Any], ctx: GenDeriveContext, registry: ProviderRegistry, locale: str
) -> RowDraw:
    provider = str(col.get("provider"))
    adapter: Any = registry.get_adapter(provider)
    namespace = f"gen-provider/{col.get(TABLE_KEY)}/{col.get('name')}"
    # The identifier adapters take the row ordinal as the source value; the protocol types it
    # narrower than they accept.
    return lambda offset, size: keyed_draw(
        ctx,
        locale,
        namespace,
        lambda spec: [
            adapter.generate(provider, spec=spec, source_value=i)
            for i in range(offset, offset + size)
        ],
    )


def _open_computed(
    col: dict[str, Any], ctx: GenDeriveContext, registry: ProviderRegistry, locale: str
) -> RowDraw:
    stream = computed_provider_stream(col, ctx)
    return stream.next_batch


DRAW_STREAMS: dict[str, _Opener] = {
    "pool": _open_pool,
    "keyed": _open_keyed,
    "computed": _open_computed,
}


def stream_decline(col: dict[str, Any]) -> str | None:
    """The reason a provider column keeps the whole-table route, or None when it streams."""
    if col.get("field") is not None:
        return "provider_composite_group"
    if str(col.get("provider")) in custom_provider_names():
        # A callback can return any type. The whole-table draw converts the picks through one
        # pandas Series, whose inference depends on the whole column, so a batch cannot match it.
        return "provider_custom_callback"
    try:
        path = draw_path(get_default_registry().get_capabilities(str(col.get("provider"))))
    except ProviderError:
        return "provider_unresolved"
    return None if path in DRAW_STREAMS else f"provider_draw_path_declined:{path}"


class ProviderStream:
    """One provider column: rows `[offset, offset+size)` from the draw built once."""

    def __init__(self, col: dict[str, Any], draw: RowDraw) -> None:
        self._col = col
        self._draw = draw

    def next_batch(self, offset: int, size: int) -> list[Any]:
        return guarded_values(self._col, lambda: [as_text(v) for v in self._draw(offset, size)])


def open_provider_stream(
    col: dict[str, Any],
    ctx: GenDeriveContext,
    instance_default_locale: str | None,
    *,
    label: str,
    ledger: GenerationBudgetLedger,
    stage: ExitStack,
) -> ProviderStream:
    """Resolve the draw path, reserve a pool's bytes, build the draw, all before the first batch."""
    registry = get_default_registry()
    locale = str(effective_locale(col.get("locale"), instance_default_locale))

    def resolve() -> str:
        caps = registry.get_capabilities(str(col.get("provider")))
        # The plan check ran earlier; a registry override can change the row since.
        if locale not in caps.supported_locales:
            raise ProviderError(code=reasons.provider.UNSUPPORTED_LOCALE)
        path = draw_path(caps)
        if path not in DRAW_STREAMS:
            raise ProviderError(code=reasons.provider.CAPABILITY_VIOLATION)
        return str(path)

    path = guarded_values(col, resolve)
    if path == "pool":
        # Reserve before the provider calls that build the pool allocate anything.
        reservation = ledger.reserve(
            f"faker_pool_build:{label}", faker_pool_resident_bytes(DEFAULT_POOL_SIZE, 0)
        )
        stage.callback(reservation.release)
    draw = guarded_values(col, lambda: DRAW_STREAMS[path](col, ctx, registry, locale))
    return ProviderStream(col, draw)


__all__ = ["DRAW_STREAMS", "ProviderStream", "open_provider_stream", "stream_decline"]
