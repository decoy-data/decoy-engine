"""The `provider` generate type: a column drawn from the masking provider registry.

The registry (`providers_v2.get_default_registry()`) is the only source of provider names,
adapters and capabilities, so a scalar provider that masking can use works here with no edit.
How a value is drawn follows from the provider's capability row, never from a name list:

- a poolable Faker or Mimesis provider builds one pool and samples it, as the faker pool bridge
  does, through the registry's pool seam;
- a `decoy_native` identifier draws each row through the adapter's keyed path with the row
  ordinal as the source value, the same pattern masking uses for a positional column;
- a computed Faker provider (uuid, bounded integer, element choice) reads one seeded word stream;
- a non-poolable Faker provider asks the adapter for one seeded batch.

The registry declares no output type, and some providers return an int or a date. Every value
leaves this module as text, like a faker column's, so the plan-time typing can claim one type
for the whole `provider` kind and a formula that reads the column sees what the plan said.

Every failure inside a draw is caught at one site and re-raised after the `except` block closes,
so the new error has no cause and no context. Adapter and pool messages can quote a provider
name or a value, so they are never forwarded.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, TypeVar, cast

from decoy_engine import reasons
from decoy_engine.generators.derivation import (
    TABLE_KEY,
    GenDeriveContext,
    pool_seeds,
)
from decoy_engine.internal.faker_locale import effective_locale

if TYPE_CHECKING:
    from decoy_engine.generation.kinds._provider_group import BundleCache
    from decoy_engine.providers_v2 import CapabilityMatrix, ProviderRegistry

__all__ = [
    "as_text",
    "draw_path",
    "guarded_values",
    "keyed_draw",
    "provider_column_values",
    "provider_generate",
    "provider_table_values",
]

DrawPath = Literal["pool", "keyed", "batch", "computed"]
_T = TypeVar("_T")

# A provider column is the registry-backed sibling of a faker column and draws from its family.
_VALUE_FAMILY = "faker"


def draw_path(caps: CapabilityMatrix) -> DrawPath | None:
    """How a provider's values are drawn, or None when generation has no path for its backend."""
    if caps.backend_type == "faker" and caps.draw == "computed":
        return "computed"
    if caps.backend_type in ("faker", "mimesis") and caps.poolable:
        return "pool"
    # The keyed path is for the identifier adapters. A poolable decoy_native provider (the
    # edge-case catalogues, which are masking-only) has no generate path, so plan compile refuses it.
    if caps.backend_type == "decoy_native":
        return None if caps.poolable else "keyed"
    if caps.backend_type == "faker":
        return "batch"
    return None


def provider_column_values(
    col: dict[str, Any],
    n: int,
    gen_ctx: GenDeriveContext,
    registry: ProviderRegistry,
    instance_default_locale: str | None,
) -> list[Any]:
    """``n`` values for a scalar ``provider`` generate column, in its locale or the instance default.

    The caller supplies the registry and the derivation context. A composite column, which needs
    its table's bundle cache, goes through `provider_table_values`.
    """
    locale = str(effective_locale(col.get("locale"), instance_default_locale))
    return provider_generate(col, n, gen_ctx, registry, locale)


def provider_table_values(
    col: dict[str, Any],
    n: int,
    seed: int,
    derive_key: Any,
    instance_default_locale: str | None,
    bundle_cache: BundleCache | None,
    siblings: Sequence[Mapping[str, Any]] = (),
) -> list[Any]:
    """``n`` values for a ``provider`` generate column, in its locale or the instance default.

    A column with a ``field`` takes its values from its group's bundle (see
    `_provider_group`); every other column draws on its own seed.
    """
    from decoy_engine.generation.kinds._provider_group import provider_group_values
    from decoy_engine.providers_v2 import get_default_registry

    registry = get_default_registry()
    locale = str(effective_locale(col.get("locale"), instance_default_locale))
    if col.get("field") is not None:
        return provider_group_values(
            col, n, seed, derive_key, registry, locale, bundle_cache, siblings
        )
    ctx = GenDeriveContext.for_column(derive_key=derive_key, column_config=col, fallback_seed=seed)
    return provider_generate(col, n, ctx, registry, locale)


def provider_generate(
    col: dict[str, Any],
    n: int,
    gen_ctx: GenDeriveContext,
    registry: ProviderRegistry,
    locale: str,
) -> list[Any]:
    """``n`` values of the provider ``col`` names, in the effective ``locale``."""
    return guarded_values(
        col, lambda: [as_text(v) for v in _draw(col, n, gen_ctx, registry, locale)]
    )


def guarded_values(col: dict[str, Any], produce: Callable[[], _T]) -> _T:
    """``produce()``, or one fixed-text error when it fails for any reason.

    The one translation site for provider and composite draws. The error is raised after the
    ``except`` block closes, so it has neither a cause nor a context.
    """
    # Imported here: the provider and pool packages import `generation` while it initializes.
    from decoy_engine.generation.pool import GenerationError

    failed = False
    result: _T | None = None
    try:
        result = produce()
    except Exception:
        # Any failure inside the provider, whatever its type, can quote a name or a value.
        failed = True
    if failed:
        raise GenerationError(
            code=reasons.runtime.GENERATION_PROVIDER_FAILED,
            message=(
                "A provider column could not be generated. "
                f"At table {col.get(TABLE_KEY)!r}, column {col.get('name')!r}."
            ),
        )
    return cast(_T, result)


def as_text(value: Any) -> str | None:
    """The value as text; a ``__str__`` that raises is a draw failure, caught by the caller."""
    return value if value is None or isinstance(value, str) else str(value)


def _draw(
    col: dict[str, Any],
    n: int,
    gen_ctx: GenDeriveContext,
    registry: ProviderRegistry,
    locale: str,
) -> list[Any]:
    from decoy_engine.generation.pool import (
        DEFAULT_POOL_SIZE,
        CardinalityMode,
        PoolBuilder,
        PoolSampler,
    )
    from decoy_engine.providers_v2 import ProviderError, ProviderSpec, faker_callback_reachable

    provider = str(col.get("provider"))
    caps = registry.get_capabilities(provider)
    # The plan check ran earlier; a registry override can change the row since.
    if locale not in caps.supported_locales:
        raise ProviderError(code=reasons.provider.UNSUPPORTED_LOCALE)
    path = draw_path(caps)
    adapter = registry.get_adapter(provider)
    if path == "computed" and faker_callback_reachable(provider, adapter, locale):
        # A callback registered for this provider owns its values; keep the seeded adapter call.
        path = "batch"
    namespace = f"gen-provider/{col.get(TABLE_KEY)}/{col.get('name')}"
    if path == "pool":
        build_seed, selection_seed = pool_seeds(gen_ctx)
        pool = PoolBuilder(registry).build(
            provider, size=DEFAULT_POOL_SIZE, job_seed=build_seed, locale=locale
        )
        sampled = PoolSampler().sample(
            pool, n, mode=CardinalityMode.REUSE, seed=selection_seed, deterministic=False
        )
        return list(sampled.tolist())
    if path == "keyed":
        return _draw_keyed(adapter, provider, n, gen_ctx, locale, namespace)
    if path == "computed":
        from decoy_engine.generation.stream._computed_draw import computed_provider_stream

        return computed_provider_stream(col, gen_ctx).next_batch(0, n)
    if path == "batch":
        spec = ProviderSpec(
            locale=locale, deterministic=False, namespace=namespace, seed=pool_seeds(gen_ctx)[0]
        )
        return list(adapter.generate_batch(provider, spec=spec, count=n))
    raise ProviderError(code=reasons.provider.CAPABILITY_VIOLATION)


def _draw_keyed(
    adapter: Any, provider: str, n: int, gen_ctx: GenDeriveContext, locale: str, namespace: str
) -> list[Any]:
    """``n`` identifiers, each drawn through the keyed adapter path with its row ordinal."""
    # The identifier adapters take the row ordinal as the source value; the protocol types it
    # narrower than they accept.
    return keyed_draw(
        gen_ctx,
        locale,
        namespace,
        lambda spec: [adapter.generate(provider, spec=spec, source_value=i) for i in range(n)],
    )


def keyed_draw(
    gen_ctx: GenDeriveContext, locale: str, namespace: str, draw: Callable[[Any], _T]
) -> _T:
    """``draw(spec)`` for a deterministic spec keyed by ``gen_ctx``'s value family.

    The one place a keyed `ProviderSpec` is built for a generate column, scalar or group. The
    family key is a 32-byte derived key, so it is dropped on failure before the traceback keeps
    this frame.
    """
    from decoy_engine.providers_v2 import ProviderSpec

    value_seed = gen_ctx.family_bytes(_VALUE_FAMILY)
    try:
        spec = ProviderSpec(locale=locale, deterministic=True, namespace=namespace, seed=value_seed)
        return draw(spec)
    except BaseException:
        del value_seed
        raise
