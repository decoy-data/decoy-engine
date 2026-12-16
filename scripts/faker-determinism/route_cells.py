"""The route-level cells of the Faker output lock: `route`, `mask_pool` and `composite`.

`route` cells call production `provider_generate` for every registry row (Faker or Mimesis backed)
whose draw path is `pool`, `batch` or `computed`, at `ROUTE_ROWS` rows. `composite` cells call production
`provider_table_values` for every output of every composite row, one cell per `<composite>.<field>`,
at `COMPOSITE_ROWS` rows. `mask_pool` cells digest the default masking pool of every allowlisted
Faker provider that masks from a pool, at the size production resolves. All three read the full
registry, the live allowlist and the `COMPOSITES` descriptors, so a new row or a widened locale
adds a cell with no list edit.

Only digests and exception class names leave this module. It imports no engine module at the top
(the worker starts its frozen clock first); the engine seams arrive as the `access` argument.
Plan: docs/plans/2026-11-18-faker-migrate.md, section 4.6.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from harness_locales import DEFAULT_LOCALES as ROUTE_LOCALES

# The row counts the deleted hand table pinned (1000 per scalar, 500 per composite field), so a
# value that moves after the eighth draw still moves a cell.
ROUTE_ROWS = 1000
COMPOSITE_ROWS = 500
MASK_JOB_SEED = b"decoyLCK"
MASK_POOL_BACKENDS = ("faker", "mimesis")
# Fields drawn beside a composite's optional slots: `sex` follows the first name, `age` the dob.
OPTIONAL_COMPANIONS = ("first_name", "dob")
OPTIONAL_GROUP = "optional"
_KEY_PREFIX = b"decoy-faker-output-lock:v1:"
_LOCK_TABLE = "lock"


def lock_derive_key(label: str) -> bytes:
    """A pure stand-in for the job's key derivation: no secret, the same bytes on every machine."""
    return hashlib.sha256(_KEY_PREFIX + label.encode("utf-8")).digest()


def _raises(exc: BaseException) -> str:
    cause = exc.__cause__
    return f"raises:{type(exc).__name__}/{'none' if cause is None else type(cause).__name__}"


def _cell(draw: Callable[[], list[Any]], digest: Callable[[list[Any]], str]) -> dict[str, str]:
    try:
        return {"draws": digest(draw())}
    except Exception as exc:
        return {"draws": _raises(exc)}


def scalar_providers(registry: Any, access: Any, locale: str) -> list[str]:
    """Providers the registry admits in `locale` whose generate column draws from a pool or batch.

    Read from the full registry, not `faker_providers()`: a Mimesis-backed poolable row takes the
    same `pool` path in production and must not escape the lock. `draw_path` is the production rule.
    """
    out: list[str] = []
    for name in sorted(registry.known_providers()):
        cap = registry.get_capabilities(name)
        if (
            access.draw_path(cap) in ("pool", "batch", "computed")
            and locale in cap.supported_locales
        ):
            out.append(name)
    return out


def mask_pool_providers(registry: Any, access: Any, locale: str) -> list[str]:
    """Allowlisted providers that are Faker or Mimesis backed and resolve to a masking `pool`.

    `supported_locales` is not a filter: it gates generation only. The masking path never reads it,
    so a default masking pool exists, and must be locked, in every harness locale.
    """
    out: list[str] = []
    for name in sorted(access.mask_allowlist()):
        cap = registry.get_capabilities(name)
        if cap.backend_type not in MASK_POOL_BACKENDS:
            continue
        if access.resolve_faker_variant(name, None, registry).kind == "pool":
            out.append(name)
    return out


def composite_fields(registry: Any, access: Any, locale: str) -> list[tuple[str, str]]:
    """`(composite, field)` for every output column of every composite row admitted in `locale`."""
    out: list[tuple[str, str]] = []
    for name in sorted(registry.known_providers()):
        cap = registry.get_capabilities(name)
        if cap.backend_type != access.COMPOSITE_BACKEND or locale not in cap.supported_locales:
            continue
        out.extend((name, f) for f in sorted(access.COMPOSITES[name].output_columns))
    return out


def optional_fields(registry: Any, access: Any, locale: str) -> list[tuple[str, list[str]]]:
    """`(composite, fields)` for each composite row with optional slots, admitted in `locale`.

    `fields` is the slots plus the companion outputs, which together make the `<composite>+` group.
    """
    out: list[tuple[str, list[str]]] = []
    for composite, _ in composite_fields(registry, access, locale):
        desc = access.COMPOSITES[composite]
        if not desc.optional_columns or any(composite == c for c, _f in out):
            continue
        companions = [f for f in OPTIONAL_COMPANIONS if f in desc.output_columns]
        out.append((composite, sorted({*desc.optional_columns, *companions})))
    return out


def scalar_cell(
    provider: str, locale: str, access: Any, registry: Any, digest: Callable[[list[Any]], str]
) -> dict[str, str]:
    """One scalar `route` cell: `ROUTE_ROWS` values of `provider` through production."""
    col = {"name": "c", "type": "provider", "provider": provider, access.TABLE_KEY: _LOCK_TABLE}

    def draw() -> list[Any]:
        ctx = access.GenDeriveContext.for_column(
            derive_key=lock_derive_key, column_config=col, fallback_seed=0
        )
        return access.provider_generate(col, ROUTE_ROWS, ctx, registry, locale)

    return _cell(draw, digest)


def route_cells(
    locale: str, access: Any, digest: Callable[[list[Any]], str]
) -> dict[str, dict[str, str]]:
    """The `route` cells of one locale: `{}` outside `ROUTE_LOCALES` (the adapter cells cover it)."""
    if locale not in ROUTE_LOCALES:
        return {}
    registry = access.default_registry()
    return {
        provider: scalar_cell(provider, locale, access, registry, digest)
        for provider in scalar_providers(registry, access, locale)
    }


def mask_pool_cell(
    provider: str, locale: str, access: Any, registry: Any, digest: Callable[[list[Any]], str]
) -> dict[str, str]:
    """One `mask_pool` cell: the whole default masking pool, at the size production resolves.

    The size is part of the digest input, so a changed default moves the cell and the diff names
    the provider.
    """

    def draw() -> list[Any]:
        builder = access.PoolBuilder(registry)
        # The default masking route is value-keyed: its pool builds from the mask key, so the
        # lock uses a fixed synthetic key and the build seed the resolver returns.
        size, loc, config, _identity, build_box = access.resolve_faker_pool_identity(
            builder=builder,
            provider=provider,
            plan_pool_size=None,
            namespace=None,
            job_seed=MASK_JOB_SEED,
            key_box=access.OpaqueBox(lock_derive_key("mask-pool")),
            deterministic=True,
            cfg={"locale": locale},
        )
        pool = builder.build(
            provider=provider,
            size=size,
            job_seed=build_box.open()[0],
            locale=loc,
            config=config,
            namespace=None,
        )
        return [size, *pool.values.tolist()]

    return _cell(draw, digest)


def mask_pool_cells(
    locale: str, access: Any, digest: Callable[[list[Any]], str]
) -> dict[str, dict[str, str]]:
    """The `mask_pool` cells of one locale: `{}` outside `ROUTE_LOCALES`."""
    if locale not in ROUTE_LOCALES:
        return {}
    registry = access.default_registry()
    return {
        provider: mask_pool_cell(provider, locale, access, registry, digest)
        for provider in mask_pool_providers(registry, access, locale)
    }


def composite_cells(
    locale: str, access: Any, digest: Callable[[list[Any]], str]
) -> dict[str, dict[str, str]]:
    """The `composite` cells of one locale: `{}` outside `ROUTE_LOCALES`."""
    if locale not in ROUTE_LOCALES:
        return {}
    registry = access.default_registry()
    cells: dict[str, dict[str, str]] = {}
    bundles: dict[str, dict[tuple[str, str], dict[str, list[Any]]]] = {}
    for composite, field in composite_fields(registry, access, locale):
        col = {
            "name": f"c_{field}",
            "type": "provider",
            "provider": composite,
            "field": field,
            "locale": locale,
            access.TABLE_KEY: _LOCK_TABLE,
        }
        cache = bundles.setdefault(composite, {})

        def group(col: dict[str, Any] = col, cache: Any = cache) -> list[Any]:
            return access.provider_table_values(
                col, COMPOSITE_ROWS, 0, lock_derive_key, None, cache
            )

        cells[f"{composite}.{field}"] = _cell(group, digest)
    for composite, fields in optional_fields(registry, access, locale):
        cols = [
            {
                "name": f"c_{f}",
                "type": "provider",
                "provider": composite,
                "field": f,
                "group": OPTIONAL_GROUP,
                "locale": locale,
                access.TABLE_KEY: _LOCK_TABLE,
            }
            for f in fields
        ]
        plus_cache: dict[tuple[str, str], dict[str, list[Any]]] = {}

        for col in cols:

            def plus(
                col: dict[str, Any] = col, cache: Any = plus_cache, cols: Any = cols
            ) -> list[Any]:
                return access.provider_table_values(
                    col, COMPOSITE_ROWS, 0, lock_derive_key, None, cache, cols
                )

            cells[f"{composite}+.{col['field']}"] = _cell(plus, digest)
    return cells
