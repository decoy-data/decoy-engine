"""The roles an admitted address group keeps, read once from a column seed.

`kept_roles` reads whatever list a column's `provider_config` holds, and any provider's seed may
carry one. Delivery, the determinism audit and the coherence audit must act only on a keep that
the plan admitted: a composite provider that can keep that role, with the kept column declared a
passthrough. This is the one place that decides it, so no consumer reads a stray `keep` list.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from decoy_engine.generation.composite._factory import COMPOSITES
from decoy_engine.generation.composite._locality import kept_roles


def admitted_kept_roles(
    provider: str | None,
    provider_config: Mapping[str, Any] | Iterable[tuple[str, Any]],
    strategies: Mapping[str, str],
) -> tuple[str, ...]:
    """The roles of one seed's group that are kept, or none when the seed is not such a group.

    `strategies` maps each column of the seed's table to its strategy."""
    descriptor = COMPOSITES.get(provider) if provider else None
    if descriptor is None:
        return ()
    return tuple(
        role
        for role in kept_roles(provider_config)
        if role in descriptor.keep_roles and strategies.get(role) == "passthrough"
    )
