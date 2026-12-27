"""PoolBuilder: one generate_batch call per pool.

Per S5 spec §3: PoolBuilder asks the registry for the adapter, validates
`CapabilityMatrix.poolable: True`, constructs a non-deterministic
`ProviderSpec` (deterministic=False always at build time, by design),
and calls `adapter.generate_batch(provider, spec=spec, count=size)`.
Single call. Result becomes `pool.values` after dtype normalization.

**Determinism at build time:** `deterministic=False`. Per S5 spec §3
and the S5 decision: determinism for the column happens at SAMPLE time
via `derive_index(...)`, not at BUILD time. A deterministic pool is
just a non-deterministic pool that the sampler indexes deterministically.

**Pool seed derivation** (S5 spec §3.1): the pool's `seed` field is NOT
the job seed. It's a per-pool derived seed from
`derive(job_seed, namespace="pool/{provider}/{locale}/{namespace}", source=config_hash)`
so two columns using the same provider + locale + config but in
different namespaces have different pools.
"""

from __future__ import annotations

import hashlib
import threading
import time
import weakref
from typing import Any

import numpy as np

from decoy_engine import reasons
from decoy_engine._canonical import seed_fingerprint_bytes
from decoy_engine._opaque import OpaqueBox
from decoy_engine.contracts.letter_case import apply_letter_case, split_letter_case
from decoy_engine.determinism import derive, purpose_source
from decoy_engine.generation.pool._errors import GenerationError, PoolCapacityError
from decoy_engine.generation.pool._value_pool import ValuePool, _freeze_array
from decoy_engine.providers_v2 import ProviderRegistry, ProviderSpec


def _config_hash(config: dict[str, Any] | None) -> str:
    """SHA-256 over canonical JSON of the ProviderSpec.extra dict."""
    return hashlib.sha256(seed_fingerprint_bytes(config or {})).hexdigest()


_ADAPTER_SERIAL: weakref.WeakKeyDictionary[Any, int] = weakref.WeakKeyDictionary()
_ADAPTER_SERIAL_PINNED: dict[int, tuple[Any, int]] = {}
_next_serial = 0
_SERIAL_LOCK = threading.Lock()


def _adapter_serial(adapter: Any) -> int:
    """A process-unique number for this adapter object, never reused.

    `id()` alone can be recycled after the adapter is collected, which would
    alias a rebound provider onto an older cached pool. A weak map keeps the
    number tied to the live object; an adapter that cannot be weakly referenced
    is pinned instead (rare, and a registry holds its adapters for its life).
    """
    global _next_serial
    with _SERIAL_LOCK:
        try:
            serial = _ADAPTER_SERIAL.get(adapter)
            if serial is None:
                _next_serial += 1
                serial = _next_serial
                _ADAPTER_SERIAL[adapter] = serial
            return serial
        except TypeError:
            pinned = _ADAPTER_SERIAL_PINNED.get(id(adapter))
            if pinned is None or pinned[0] is not adapter:
                _next_serial += 1
                pinned = (adapter, _next_serial)
                _ADAPTER_SERIAL_PINNED[id(adapter)] = pinned
            return pinned[1]


def _binding_token(registry: ProviderRegistry, provider: str) -> str:
    """Names the adapter the registry resolves for `provider`.

    The pool cache is process-local, so the adapter object's serial is a safe
    part of the key: a registry that rebinds the provider (a different adapter
    class, or a different instance) never reads a pool another binding built.
    An unresolvable provider gets a fixed token; `build` raises for it anyway.
    """
    try:
        adapter = registry.get_adapter(provider)
    except Exception:  # unknown provider: nothing was bound, nothing to alias
        return "unbound"
    cls = type(adapter)
    return f"{cls.__module__}.{cls.__qualname__}#{_adapter_serial(adapter)}"


def _cased(value: Any, word: str) -> Any:
    if value is None:
        return None
    if not isinstance(value, str):
        raise GenerationError(
            code=reasons.runtime.LETTER_CASE_REQUIRES_TEXT,
            message="A provider of a column with letter_case returned a value that is not text.",
        )
    return apply_letter_case(value, word)


def _derive_pool_seed(
    job_seed: bytes,
    provider: str,
    locale: str,
    namespace: str | None,
    config_hash: str,
) -> bytes:
    """Per S5 spec §3.1: pool_seed = first 8 bytes of derive(...).

    The `pool/{provider}/{locale}/{namespace}` namespace shape is canonical
    per S5 spec §3.1; any change is a SEED_PROTOCOL_VERSION bump.
    """
    try:
        pool_namespace = f"pool/{provider}/{locale or 'default'}/{namespace or '_default'}"
        return derive(
            seed=job_seed,
            namespace=pool_namespace,
            source=config_hash.encode("utf-8"),
        )[:8]
    except BaseException:
        del job_seed
        raise


# The namespace of the pool build seed of a value-keyed rule, and its source: a purpose source
# of the `faker` strategy root.
POOL_BUILD_LABEL = "faker/pool-build"
_POOL_BUILD_SOURCE = purpose_source("faker/pool-build/v1")


def mask_key_build_seed(key_box: OpaqueBox) -> bytes:
    """The 8-byte seed a value-keyed rule's pool is built from: derived from the mask key held in
    `key_box`, so `global_settings.seed` never moves a value-keyed output. Kept beside
    `PoolBuilder`, the one module that derives pool seeds."""
    return derive(key_box.item(0), POOL_BUILD_LABEL, _POOL_BUILD_SOURCE)[:8]


class PoolBuilder:
    """Build a ValuePool by delegating to the registry-resolved adapter.

    One `generate_batch` call per `build(...)` invocation. The builder
    does NOT call `derive(...)` itself for per-row determinism; that's
    the sampler's job. The builder uses the pool_seed only to seed the
    underlying RNG (via the adapter) for build-time reproducibility.
    """

    def __init__(self, registry: ProviderRegistry) -> None:
        self._registry = registry

    def identity_for(
        self,
        provider: str,
        *,
        size: int,
        job_seed: bytes,
        locale: str | None = None,
        config: dict[str, Any] | None = None,
        namespace: str | None = None,
    ) -> tuple[str, str, str, bytes, int]:
        """Compute the cache identity for a pool WITHOUT building it.

        Byte-identical to `build(...).identity` for the same inputs, but
        cheap (no generate_batch call). PoolAdapter calls this to consult
        the cache before paying for a build (S5 F1): the prior code built
        first and discarded the result on a cache hit, so every
        deterministic generate paid a full rebuild and the >90% cache-hit
        performance gate was structurally unreachable. The derivation reuses
        the same `_config_hash` + `_derive_pool_seed` helpers `build` uses,
        and the field order matches `ValuePool.identity`, so the two cannot
        drift.
        """
        try:
            effective_locale = locale or "default"
            config, letter_case = split_letter_case(config)
            cfg_hash = _config_hash(config)
            pool_seed = _derive_pool_seed(job_seed, provider, effective_locale, namespace, cfg_hash)
            # The binding token rides in the identity's config field only. The pool
            # seed above stays derived from the bare config hash, so pool values do
            # not depend on which adapter object served them.
            keyed_hash = self._identity_config(provider, cfg_hash, letter_case)
            return (provider, effective_locale, keyed_hash, pool_seed, size)
        except BaseException:
            del job_seed
            raise

    def _identity_config(self, provider: str, cfg_hash: str, letter_case: str | None) -> str:
        """The config field of a pool identity: the config hash, the adapter and, when the pool
        is cased, the word, so pools that differ in case alone never share a cache entry."""
        keyed = f"{cfg_hash}|{_binding_token(self._registry, provider)}"
        return keyed if letter_case is None else f"{keyed}|{letter_case}"

    def build(
        self,
        provider: str,
        *,
        size: int,
        job_seed: bytes,
        locale: str | None = None,
        config: dict[str, Any] | None = None,
        namespace: str | None = None,
    ) -> ValuePool:
        """Build a pool of `size` values for `provider`.

        Args:
            provider: semantic name resolved against the registry.
            size: pool capacity (number of values to generate).
            job_seed: 8-byte job seed (plan.seed_envelope.job_seed).
            locale: Faker locale; defaults to adapter's locale.
            config: ProviderSpec.extra dict; canonicalized + hashed.
            namespace: optional; participates in pool-seed derivation
                but NOT in identity tuple.

        Raises:
            PoolCapacityError(code='provider_not_poolable') when the
                provider's CapabilityMatrix declares `poolable: False`.
        """
        try:
            caps = self._registry.get_capabilities(provider)
            if not caps.poolable:
                raise PoolCapacityError(
                    code=reasons.runtime.PROVIDER_NOT_POOLABLE,
                    message=(
                        f"Provider {provider!r} declares `poolable: False`; "
                        "PoolBuilder cannot build a pool for it. Route through "
                        "the underlying adapter directly via generate(...) per row."
                    ),
                )
            adapter = self._registry.get_adapter(provider)
            effective_locale = locale or "default"
            config, letter_case = split_letter_case(config)
            cfg_hash = _config_hash(config)
            pool_seed = _derive_pool_seed(job_seed, provider, effective_locale, namespace, cfg_hash)

            # Build-time ProviderSpec is non-deterministic in the cardinality
            # sense (determinism for the column enters at sample-time via
            # derive_index), but it now carries `seed=pool_seed` so the adapter
            # can seed its RNG for build-time reproducibility (S5 F2). Without
            # this the pool_seed only entered the cache identity while the
            # underlying Faker batch stayed unseeded: two builds of the same
            # identity produced different values, making the identity a lie.
            # `deterministic=False` keeps the S4 contract (seeding is opt-in via
            # a non-None seed, not the cardinality-determinism axis).
            spec = ProviderSpec(
                locale=locale,
                deterministic=False,
                namespace=None,
                seed=pool_seed,
                extra=config,
            )

            start = time.monotonic()
            raw_values = adapter.generate_batch(provider, spec=spec, count=size)
            build_time_ms = (time.monotonic() - start) * 1000.0

            if letter_case is not None:
                # Cased before the pool is frozen and counted, so every draw and every
                # uniqueness mode works on the text that is delivered.
                raw_values = [_cased(value, letter_case) for value in raw_values]
            values = np.array(list(raw_values), dtype=object)
            values = _freeze_array(values)

            # Distinct count: use set for object dtype, np.unique for numeric.
            if values.dtype == object:
                distinct_count = len(set(values.tolist()))
            else:
                distinct_count = int(np.unique(values).size)

            return ValuePool(
                values=values,
                provider=provider,
                locale=effective_locale,
                config_hash=self._identity_config(provider, cfg_hash, letter_case),
                seed=pool_seed,
                size=size,
                build_time_ms=build_time_ms,
                backend_type=caps.backend_type,
                backend_version=caps.backend_version,
                distinct_count=distinct_count,
            )
        except BaseException:
            del job_seed
            raise
