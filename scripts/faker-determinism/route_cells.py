"""`route` cells of the Faker output lock: what a `type: provider` generate column draws.

Scalar cells call production `provider_generate` for every Faker-backed registry row whose draw
path is `pool` or `batch`. Composite cells call production `provider_table_values` for every
output of every composite row, one cell per `<composite>.<field>`. Both read the registry and the
`COMPOSITES` descriptors, so a new row or a widened locale adds a cell with no list edit.

Only digests and exception class names leave this module. It imports no engine module at the top
(the worker starts its frozen clock first); the engine seams arrive as the `access` argument.
Plan: docs/plans/2026-11-18-faker-migrate.md, section 4.6.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from harness_locales import DEFAULT_LOCALES as ROUTE_LOCALES

ROUTE_ROWS = 8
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
    """Faker-backed providers the registry admits in `locale` and that generation draws from Faker."""
    return sorted(
        cap.provider
        for cap in registry.faker_providers()
        if access.draw_path(cap) in ("pool", "batch") and locale in cap.supported_locales
    )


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
    cells: dict[str, dict[str, str]] = {}
    for provider in scalar_providers(registry, access, locale):
        cells[provider] = scalar_cell(provider, locale, access, registry, digest)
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
            return access.provider_table_values(col, ROUTE_ROWS, 0, lock_derive_key, None, cache)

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
                    col, ROUTE_ROWS, 0, lock_derive_key, None, cache, cols
                )

            cells[f"{composite}+.{col['field']}"] = _cell(plus, digest)
    return cells
