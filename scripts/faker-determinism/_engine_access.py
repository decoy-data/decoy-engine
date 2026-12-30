"""The one place `scripts/faker-determinism/` reaches engine-internal names.

The pool harness and the output lock both need production-private seams (the Faker pool builder,
the reflected provider set, the raw text-mask and date-of-birth call shapes). This module is the accepted same-repo dev-tool exception to the
public-import rule, not a public API; AT-L15 fails if another file here imports
`decoy_engine.internal` directly.
"""

from __future__ import annotations

import functools
import random
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable


def _pool_names() -> dict[str, Any]:
    """What a pool draw needs. A pool worker takes only these, so its start stays cheap."""
    from decoy_engine.generation import _faker_pool
    from decoy_engine.generators.derivation import TABLE_KEY, GenDeriveContext
    from decoy_engine.internal.faker_setup import make_faker

    return {
        "TABLE_KEY": TABLE_KEY,
        "GenDeriveContext": GenDeriveContext,
        "_faker_pool": _faker_pool,
        "make_faker": make_faker,
    }


def _lock_names() -> dict[str, Any]:
    """What only the output lock needs: the other production routes that call Faker."""
    from decoy_engine._opaque import OpaqueBox
    from decoy_engine.execution.native._provider_class import resolve_faker_variant
    from decoy_engine.generation._dob_anchor import anchored_date_of_birth
    from decoy_engine.generation.composite import COMPOSITE_BACKEND, COMPOSITES
    from decoy_engine.generation.kinds._provider import (
        draw_path,
        provider_generate,
        provider_table_values,
    )
    from decoy_engine.generation.pool import PoolBuilder
    from decoy_engine.generation.pool._identity import resolve_faker_pool_identity
    from decoy_engine.internal.faker_setup import get_faker_providers, reflected_kwargs
    from decoy_engine.providers_v2 import _faker_adapter, get_default_registry
    from decoy_engine.transforms.text_mask import _mask_faker

    return {
        "COMPOSITES": COMPOSITES,
        "COMPOSITE_BACKEND": COMPOSITE_BACKEND,
        "OpaqueBox": OpaqueBox,
        "PoolBuilder": PoolBuilder,
        "anchored_date_of_birth": anchored_date_of_birth,
        "default_registry": get_default_registry,
        "draw_path": draw_path,
        "faker_method_map": _faker_adapter._FAKER_METHOD_MAP,
        "get_faker_providers": get_faker_providers,
        "mask_faker_span": _mask_faker,
        "provider_generate": provider_generate,
        "provider_table_values": provider_table_values,
        "reflected_kwargs": reflected_kwargs,
        "resolve_faker_pool_identity": resolve_faker_pool_identity,
        "resolve_faker_variant": resolve_faker_variant,
    }


_LOADERS: tuple[Callable[[], dict[str, Any]], ...] = (_pool_names, _lock_names)


def __getattr__(name: str) -> Any:
    """Load the group that holds `name` on first use, and keep it."""
    for load in () if name.startswith("__") else _LOADERS:
        names = load()
        globals().update(names)
        if name in names:
            return names[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def mask_allowlist():
    """The live masking `faker` operator's provider allowlist (read, never copied)."""
    from decoy_engine.execution._operator_registry import OPERATORS

    return OPERATORS["faker"].provider_allowlist or frozenset()


def dob_method(fake):
    """The anchored date-of-birth helper bound to `fake`, as the reflected wrapper binds it."""
    from decoy_engine.generation._dob_anchor import anchored_date_of_birth

    return functools.partial(anchored_date_of_birth, fake)


def formula_scope(fake):
    """The production formula callable table over a controlled Faker-backed object."""
    from decoy_engine.generators._formula import _FormulaMixin

    owner = SimpleNamespace(faker=fake, _reference_date=None)
    return _FormulaMixin._formula_scope(owner, 0, rng=random.Random(0))  # type: ignore[arg-type]


__all__ = [  # noqa: F822 -- `__getattr__` gives most of them
    "COMPOSITES",
    "COMPOSITE_BACKEND",
    "TABLE_KEY",
    "GenDeriveContext",
    "OpaqueBox",
    "PoolBuilder",
    "_faker_pool",
    "anchored_date_of_birth",
    "default_registry",
    "dob_method",
    "draw_path",
    "faker_method_map",
    "formula_scope",
    "get_faker_providers",
    "make_faker",
    "mask_allowlist",
    "mask_faker_span",
    "provider_generate",
    "provider_table_values",
    "reflected_kwargs",
    "resolve_faker_pool_identity",
    "resolve_faker_variant",
]
