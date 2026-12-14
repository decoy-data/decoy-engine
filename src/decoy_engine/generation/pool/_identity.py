"""Shared faker pool-identity resolution (Phase 3 Task 3.1, HIGH 1).

`FakerStrategyHandler.run` (the pandas oracle) and the native chunked route
(`execution.native._dispatch`) must build byte-identical pools for the same
column: two independently-typed pool_size/locale/build_config splits would
silently diverge the two routes onto different cache identities, and thus
different sampled values. This module is the ONE place that split lives, so
oracle and native can never drift apart on it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine._opaque import OpaqueBox
from decoy_engine.contracts.value_keyed import (
    POOL_BUILD_KNOBS,
    resolve_runtime_pool_size,
    split_pool_config,
)
from decoy_engine.determinism import derive
from decoy_engine.generation.pool._builder import PoolBuilder

# Faker's per-column scale factor, used only under SCALE_SOURCE_CARDINALITY;
# inert under REUSE (the sole C1-scoped mode). Shared so both call sites
# resolve an unset `scale` to the same default.
DEFAULT_POOL_SCALE = 2.0

# Derivation label of the pool build seed of a value-keyed rule (`derive(mask_key, label, b"")`).
POOL_BUILD_LABEL = "faker/pool-build"

PoolIdentity = tuple[str, str, str, bytes, int]


def effective_pool_size(plan_pool_size: int | None, cfg: Mapping[str, Any]) -> int:
    """The pool size a faker column builds: the compiled seed value, else the config value, else
    `DEFAULT_POOL_SIZE`.

    Compile keeps an omitted `pool_size` as `None` on the seed, so a consumer that needs the
    size resolves it here instead of reading the seed directly.
    """
    return plan_pool_size if plan_pool_size is not None else resolve_runtime_pool_size(cfg)


def pool_namespace(namespace: str | None, *, deterministic: bool) -> str | None:
    """The namespace a faker pool is built under.

    A value-keyed rule picks its fake from the pool by its key, the source value and its
    namespace, so the namespace already separates columns and the pool itself is shared: one build
    per provider, locale, config and size serves every namespace. A position rule has no key to
    separate columns with, so its pool keeps the per-namespace stream.
    """
    return None if deterministic else namespace


def _build_seed(key_box: OpaqueBox, job_box: OpaqueBox, deterministic: bool) -> bytes:
    """The seed a pool is built from: the mask key's pool-build derivation for a value-keyed
    rule, else the job seed. Holders in, bytes out through the return value only, so no frame
    keeps either secret in a local."""
    if deterministic:
        return derive(key_box.open()[0], POOL_BUILD_LABEL, b"")[:8]
    return job_box.item(0)


def resolve_faker_pool_identity(
    *,
    builder: PoolBuilder,
    provider: str,
    plan_pool_size: int | None,
    namespace: str | None,
    job_seed: bytes,
    key_box: OpaqueBox,
    deterministic: bool,
    cfg: dict[str, Any],
) -> tuple[int, str | None, dict[str, Any], PoolIdentity, OpaqueBox]:
    """Resolve `(pool_size, locale, build_config, identity, build_box)` for one faker column.

    `pool_size` prefers the compiled `ColumnSeed.pool_size` (DE-11), falling back to a raw-config
    read only for a hand-built `ColumnSeed` that bypassed `compile_plan`; `locale` and
    `build_config` come from `split_pool_config`, the split the kind scope also reads, since
    `pool_size`/`locale` are pool-BUILD knobs, not Faker provider-method kwargs, and must not
    leak into the config hash the other kwargs feed.

    `key_box` holds the mask key and `build_box` the seed the pool is built from, both in
    `OpaqueBox` holders so no frame keeps the bytes. Every caller passes `build_box.open()[0]` on
    to `PoolBuilder.build`. A value-keyed rule builds from the mask key
    (`derive(mask_key, "faker/pool-build", b"")[:8]`), so `global_settings.seed` never moves its
    output. Any other rule builds from `job_seed`, as before.
    """
    try:
        pool_size, locale, build_config = split_pool_config(cfg, plan_pool_size)
        identity = builder.identity_for(
            provider,
            size=pool_size,
            job_seed=_build_seed(key_box, OpaqueBox(job_seed), deterministic),
            locale=locale,
            config=build_config,
            namespace=namespace,
        )
        return (
            pool_size,
            locale,
            build_config,
            identity,
            OpaqueBox(_build_seed(key_box, OpaqueBox(job_seed), deterministic)),
        )
    except BaseException:
        del job_seed
        raise


__all__ = [
    "DEFAULT_POOL_SCALE",
    "POOL_BUILD_KNOBS",
    "POOL_BUILD_LABEL",
    "PoolIdentity",
    "effective_pool_size",
    "pool_namespace",
    "resolve_faker_pool_identity",
]
