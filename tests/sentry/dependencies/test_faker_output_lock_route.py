"""Sentry: the `route` cells of the Faker output lock (FAKER-MIGRATE, AT-L22 to AT-L25, AT-L29).

The route surface is what a `type: provider` generate column draws: one cell per Faker-backed
registry row in `pool` or `batch` mode, and one cell per output of every composite row, in the
harness locales. Every expected set here is derived from the public registry and the composite
descriptors, never from a list in this module. Digests and class names only: no value reaches a
message. The cells that spawn workers carry `faker_output_lock` (the required CI job).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.sentry.dependencies._faker_lock_lists import EXPECTED_RAISES, EXPECTED_UNSTABLE
from tests.sentry.dependencies._faker_output_lock_support import (
    TOOL_DIR,
    _expand,
    _load_lock,
    _stub,
    output_lock,
)

if str(TOOL_DIR) not in sys.path:
    sys.path.insert(0, str(TOOL_DIR))

import route_cells

DIGEST = re.compile(r"[0-9a-f]{64}")
EN_US = ["en_US"]

# Per-instance counter, reset by that instance's `seed_instance`: from the ninth draw after a seed
# `first_name` returns a different value. The 8-draw adapter cell cannot see it; a pool can.
_FIRST_NAME_AFTER_EIGHT = (
    "import faker.generator as g\n"
    "from faker.providers.person.en_US import Provider as P\n"
    "_seed, _first, _n = g.Generator.seed_instance, P.first_name, {}\n"
    "def seed_instance(self, seed=None):\n"
    "    _n[id(self)] = 0\n"
    "    return _seed(self, seed)\n"
    "def first_name(self):\n"
    "    k = id(self.generator)\n"
    "    c = _n.get(k, 0)\n"
    "    _n[k] = c + 1\n"
    "    return _first(self) + ('x' if c >= 8 else '')\n"
    "g.Generator.seed_instance = seed_instance\n"
    "P.first_name = first_name\n"
)


def _expected_route_keys(registry: Any, locale: str) -> set[str]:
    """The route keys the registry admits in `locale`, derived without `route_cells`."""
    from decoy_engine.generation.composite import COMPOSITE_BACKEND, COMPOSITES
    from decoy_engine.generation.kinds._provider import draw_path

    keys = {
        cap.provider
        for cap in registry.faker_providers()
        if draw_path(cap) in ("pool", "batch") and locale in cap.supported_locales
    }
    for name in registry.known_providers():
        cap = registry.get_capabilities(name)
        if cap.backend_type == COMPOSITE_BACKEND and locale in cap.supported_locales:
            keys |= {f"{name}.{f}" for f in COMPOSITES[name].output_columns}
            # A composite with optional slots also gets the `<name>+` group: the slots and the
            # fields they follow (sex follows first_name, age follows dob).
            optional = COMPOSITES[name].optional_columns
            if optional:
                keys |= {f"{name}+.{f}" for f in (*optional, "first_name", "dob")}
    return keys


def _check_route(locales: dict[str, Any], registry: Any, route_locales: tuple[str, ...]) -> None:
    """AT-L22: route keys equal the registry-derived set, and every cell is a digest."""
    for loc, entry in sorted(locales.items()):
        route = entry["route"]
        want = _expected_route_keys(registry, loc) if loc in route_locales else set()
        assert set(route) == want, f"{loc}: route keys differ from the registry"
        for key, cell in sorted(route.items()):
            assert DIGEST.fullmatch(cell["draws"]), f"{loc} route {key}: not a digest"


def test_route_cells_cover_admitted_pairs() -> None:
    from decoy_engine.providers_v2 import get_default_registry

    lock = _load_lock()
    assert lock["lock_version"] == 3
    registry = get_default_registry()
    _check_route(lock["locales"], registry, route_cells.ROUTE_LOCALES)
    en_us = set(lock["locales"]["en_US"]["route"])
    assert {"composite_person.email", "composite_name_email.first_name"} <= en_us
    assert {f"composite_person+.{f}" for f in ("age", "dob", "first_name", "sex")} <= en_us
    assert any("." not in key for key in en_us), "no scalar route cell"
    for table in (EXPECTED_UNSTABLE, EXPECTED_RAISES):
        assert not [k for k in table if k[0] == "route"], "a route cell is on a reviewed list"


def test_route_cells_build_the_optional_group_cells() -> None:
    """The builder emits the `<composite>+` cells, so dropping that variant fails here (AT-L29)."""
    import _engine_access as access

    registry = access.default_registry()
    built = route_cells.route_cells("en_US", access, lambda draws: "digest")
    assert set(built) == _expected_route_keys(registry, "en_US")
    plus = {key for key in built if "+." in key}
    assert plus == {f"composite_person+.{f}" for f in ("age", "dob", "first_name", "sex")}


def _patched_registry(locale: str) -> Any:
    """A registry that admits `locale` for `address_state`, whose adapter has no such locale."""
    from decoy_engine.providers_v2 import get_default_registry

    registry = get_default_registry()
    caps = registry.get_capabilities("address_state")
    wide = caps.model_copy(update={"supported_locales": (*caps.supported_locales, locale)})
    return registry.override("address_state", registry.get_adapter("address_state"), wide)


def test_a_route_cell_that_raises_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    import _engine_access as access

    registry = _patched_registry("fr_FR")
    shim = SimpleNamespace(**{n: getattr(access, n) for n in access.__all__})
    shim.default_registry = lambda: registry
    monkeypatch.setattr(route_cells, "ROUTE_LOCALES", ("fr_FR",))
    cells = route_cells.route_cells("fr_FR", shim, output_lock._digest)
    assert cells == {"address_state": {"draws": "raises:GenerationError/none"}}
    doc = {"fr_FR": {"route": cells}}
    # The key set matches, so only the digest check can refuse it.
    assert set(cells) == _expected_route_keys(registry, "fr_FR")
    with pytest.raises(AssertionError, match="fr_FR route address_state: not a digest"):
        _check_route(doc, registry, ("fr_FR",))


def _check_admitted_adapter_cells(locales: dict[str, Any], registry: Any) -> None:
    """AT-L24: an admitted Faker-backed pair has an adapter digest or a reviewed unstable reason."""
    reviewed = _expand(locales, EXPECTED_UNSTABLE)
    for loc, entry in sorted(locales.items()):
        for cap in registry.faker_providers():
            if loc not in cap.supported_locales:
                continue
            value = entry["adapter"][cap.provider]["batch"]
            if not DIGEST.fullmatch(value):
                assert (loc, "adapter", cap.provider) in reviewed, (
                    f"{loc} adapter {cap.provider}: admitted but not a digest"
                )


def test_admitted_pairs_have_adapter_digests() -> None:
    from decoy_engine.providers_v2 import get_default_registry

    _check_admitted_adapter_cells(_load_lock()["locales"], get_default_registry())


def test_an_admitted_pair_whose_adapter_raises_is_refused() -> None:
    registry = _patched_registry("fr_FR")
    with pytest.raises(AssertionError, match="fr_FR adapter address_state"):
        _check_admitted_adapter_cells(_load_lock()["locales"], registry)


def test_identifier_locales_are_the_lock_locales() -> None:
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.providers_v2.identifiers._locale import ENGINE_LOCALES

    lock_locales = sorted(_load_lock()["locales"])
    registry = get_default_registry()
    # Identifiers that take every engine locale; the ones with a short fixed list are not in play.
    wide = {
        name: registry.get_capabilities(name).supported_locales
        for name in registry.known_providers()
        if registry.get_capabilities(name).backend_type == "decoy_native"
        and len(registry.get_capabilities(name).supported_locales) > 2
    }
    assert {"synthetic_iban", "synthetic_icd10", "synthetic_mrn", "synthetic_pan"} <= set(wide)
    assert list(ENGINE_LOCALES) == lock_locales
    assert all(list(v) == lock_locales for v in wide.values())


def _route_digest_in_this_process(provider: str, locale: str) -> str:
    from datetime import datetime

    import _engine_access as access
    import time_machine

    when = datetime.fromisoformat(output_lock.CLOCK_A.replace("Z", "+00:00"))
    with time_machine.travel(when, tick=False):
        cell = route_cells.scalar_cell(
            provider, locale, access, access.default_registry(), output_lock._digest
        )
    return cell["draws"]


@pytest.mark.faker_output_lock
@pytest.mark.timeout(180)
def test_route_change_is_named(tmp_path: Path) -> None:
    lock = _load_lock()["locales"]
    baseline = {"en_US": lock["en_US"]}
    diff = _small_diff_en_us(baseline, _stub(tmp_path, _FIRST_NAME_AFTER_EIGHT))
    assert "en_US route person_first_name draws" in diff["changed"]
    assert "en_US adapter person_first_name batch" not in diff["changed"]
    assert not [n for n in diff["changed"] if " route " in n and not n.endswith(" draws")]
    # The worker's clock-A route digest is what production draws in this process at clock A.
    locked = lock["en_US"]["route"]["person_first_name"]
    assert locked["draws"] == _route_digest_in_this_process("person_first_name", "en_US")


def _small_diff_en_us(baseline: dict[str, Any], stub: str) -> dict[str, list[str]]:
    observed = output_lock.capture(locales=EN_US, stub=stub)
    return output_lock.diff_locales(baseline, observed)


@pytest.mark.faker_output_lock
@pytest.mark.timeout(180)
def test_composite_route_change_is_named(tmp_path: Path) -> None:
    baseline = {"en_US": _load_lock()["locales"]["en_US"]}
    diff = _small_diff_en_us(baseline, _stub(tmp_path, _FIRST_NAME_AFTER_EIGHT))
    changed = set(diff["changed"])
    for cell in (
        "composite_person.first_name",
        "composite_person.email",
        "composite_name_email.first_name",
        "composite_name_email.email",
    ):
        assert f"en_US route {cell} draws" in changed, cell
    untouched = [
        n
        for n in changed
        if " route composite_city_state_zip." in n
        or n.endswith("route composite_provider.npi draws")
    ]
    assert untouched == []
