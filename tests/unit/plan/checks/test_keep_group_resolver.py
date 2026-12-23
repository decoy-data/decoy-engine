"""GEO-KEEP K3/K4: the keep check reads a composite group from the resolved provider bindings."""

from __future__ import annotations

from typing import Any

from decoy_engine.plan.checks import _composite_keep
from decoy_engine.plan.column_access import composite_group, resolve_provider_bindings
from decoy_engine.providers_v2 import get_default_registry

ENTRIES = {
    "city": {"name": "city", "provider": "composite_city_state_zip", "coherent_with": ["zip"]},
    "zip": {"name": "zip", "provider": "composite_city_state_zip", "coherent_with": ["city"]},
}


def _scalar_rebound() -> Any:
    base = get_default_registry()
    caps = base.get_capabilities("person_first_name").model_copy(
        update={"provider": "composite_city_state_zip"}
    )
    return base.override("composite_city_state_zip", base.get_adapter("person_first_name"), caps)


def _groups(registry: Any) -> set[tuple[str, ...]]:
    bindings = resolve_provider_bindings([("t", ENTRIES.values())], registry)
    return set(_composite_keep._groups("t", ENTRIES, bindings))


def test_the_groups_are_the_bindings_groups() -> None:
    assert _groups(get_default_registry()) == {composite_group(ENTRIES["city"])}
    assert composite_group(ENTRIES["city"]) == ("city", "zip")


def test_a_name_rebound_to_a_scalar_backend_forms_no_group() -> None:
    assert _groups(_scalar_rebound()) == set()
