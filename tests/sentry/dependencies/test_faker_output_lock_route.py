"""Sentry: the `route`, `mask_pool` and `composite` cells of the Faker output lock (FAKER-MIGRATE,
AT-L22 to AT-L25, AT-L29 to AT-L31).

The route surface is what a `type: provider` generate column draws: one cell per registry row in
`pool` or `batch` mode (Faker or Mimesis backed). `composite` holds one cell per composite output,
and `mask_pool` one cell per allowlisted pool provider, in the harness locales. Every expected set here is derived from the public registry and the composite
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

from decoy_engine._opaque import OpaqueBox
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
    """The scalar route keys the registry admits in `locale`, derived without `route_cells`.

    Every registered row counts, whichever backend serves it: `faker_providers()` would drop a
    Mimesis-backed poolable row that production draws from a pool all the same.
    """
    from decoy_engine.generation.kinds._provider import draw_path

    keys: set[str] = set()
    for name in registry.known_providers():
        cap = registry.get_capabilities(name)
        if draw_path(cap) in ("pool", "batch", "computed") and locale in cap.supported_locales:
            keys.add(name)
    return keys


def _expected_composite_keys(registry: Any, locale: str) -> set[str]:
    from decoy_engine.generation.composite import COMPOSITE_BACKEND, COMPOSITES

    keys: set[str] = set()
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


def _expected_mask_pool_keys(registry: Any, allowlist: Any, locale: str) -> set[str]:
    """Allowlisted providers that are Faker or Mimesis backed and mask from a pool."""
    from decoy_engine.execution.native._provider_class import resolve_faker_variant

    keys: set[str] = set()
    for name in allowlist:
        cap = registry.get_capabilities(name)
        # No `supported_locales` test: masking never reads it, so every harness locale has the pool.
        if cap.backend_type in ("faker", "mimesis"):
            if resolve_faker_variant(name, None, registry).kind == "pool":
                keys.add(name)
    return keys


def _live_allowlist() -> Any:
    from decoy_engine.execution._operator_registry import OPERATORS

    return OPERATORS["faker"].provider_allowlist


def _check_surface(
    locales: dict[str, Any],
    surface: str,
    want_for: Any,
    route_locales: tuple[str, ...],
) -> None:
    """Keys equal the derived set per locale, and every cell is a digest (AT-L22, AT-L30)."""
    for loc, entry in sorted(locales.items()):
        cells = entry[surface]
        want = want_for(loc) if loc in route_locales else set()
        assert set(cells) == want, f"{loc}: {surface} keys differ from the registry"
        for key, cell in sorted(cells.items()):
            # A masking pool that production refuses to build is a locked outcome, not a digest.
            locked_refusal = surface == "mask_pool" and cell["draws"].startswith("raises:")
            assert locked_refusal or DIGEST.fullmatch(cell["draws"]), (
                f"{loc} {surface} {key}: not a digest"
            )


def _check_route(locales: dict[str, Any], registry: Any, route_locales: tuple[str, ...]) -> None:
    _check_surface(locales, "route", lambda loc: _expected_route_keys(registry, loc), route_locales)


def test_route_cells_cover_admitted_pairs() -> None:
    from decoy_engine.providers_v2 import get_default_registry

    lock = _load_lock()
    assert lock["lock_version"] == 3
    registry = get_default_registry()
    _check_route(lock["locales"], registry, route_cells.ROUTE_LOCALES)
    _check_surface(
        lock["locales"],
        "composite",
        lambda loc: _expected_composite_keys(registry, loc),
        route_cells.ROUTE_LOCALES,
    )
    en_us = set(lock["locales"]["en_US"]["composite"])
    assert {"composite_person.email", "composite_name_email.first_name"} <= en_us
    assert {f"composite_person+.{f}" for f in ("age", "dob", "first_name", "sex")} <= en_us
    assert any("." not in key for key in lock["locales"]["en_US"]["route"]), "no scalar route cell"
    for table in (EXPECTED_UNSTABLE, EXPECTED_RAISES):
        for surface in ("route", "mask_pool", "composite"):
            reviewed = [k for k in table if k[0] == surface]
            if table is EXPECTED_RAISES and surface == "mask_pool":
                # Masking refuses to build address_state in two locales: the only reviewed pool cell.
                assert reviewed == [("mask_pool", "address_state")]
                continue
            assert not reviewed, f"a {surface} cell is reviewed"


def test_mask_pool_cells_cover_the_allowlist() -> None:
    """AT-L30: per locale, the `mask_pool` keys equal the derived set, read from the live allowlist."""
    from decoy_engine.providers_v2 import get_default_registry

    lock = _load_lock()
    registry = get_default_registry()
    allowlist = _live_allowlist()
    _check_surface(
        lock["locales"],
        "mask_pool",
        lambda loc: _expected_mask_pool_keys(registry, allowlist, loc),
        route_cells.ROUTE_LOCALES,
    )
    assert lock["locales"]["en_US"]["mask_pool"], "no mask_pool cell in en_US"


def test_an_allowlist_provider_without_a_mask_pool_cell_is_refused() -> None:
    """AT-L30: a provider added to the allowlist and not to the lock turns the check red, named."""
    from decoy_engine.providers_v2 import get_default_registry

    lock = _load_lock()
    registry = get_default_registry()
    outside = sorted(
        name
        for name in _expected_route_keys(registry, "en_US")
        if name not in _live_allowlist() and registry.get_capabilities(name).backend_type == "faker"
    )
    assert outside, "every Faker pool provider is already allowlisted"
    wider = frozenset({*_live_allowlist(), outside[0]})
    assert outside[0] not in lock["locales"]["en_US"]["mask_pool"]
    with pytest.raises(AssertionError, match="mask_pool keys differ from the registry"):
        _check_surface(
            lock["locales"],
            "mask_pool",
            lambda loc: _expected_mask_pool_keys(registry, wider, loc),
            route_cells.ROUTE_LOCALES,
        )
    assert outside[0] in _expected_mask_pool_keys(registry, wider, "en_US")


def test_computed_providers_have_no_mask_pool_cell() -> None:
    """AT-L31: the providers that resolve to `computed` are the draw contract rows, and no cell."""
    from decoy_engine.execution.native._provider_class import resolve_faker_variant
    from decoy_engine.providers_v2 import get_default_registry
    from decoy_engine.providers_v2._faker_draw_contracts import FAKER_DRAW_CONTRACTS

    registry = get_default_registry()
    computed = {
        name
        for name in registry.known_providers()
        if registry.get_capabilities(name).backend_type in ("faker", "mimesis")
        and resolve_faker_variant(name, None, registry).kind == "computed"
    }
    assert computed == {c.provider for c in FAKER_DRAW_CONTRACTS}
    for loc, entry in _load_lock()["locales"].items():
        assert not computed & set(entry["mask_pool"]), f"{loc}: a computed provider has a cell"


def test_the_default_mask_pool_is_ten_thousand_values() -> None:
    """The cells digest the pool at the size production resolves; this pins that size by name."""
    import _engine_access as access

    registry = access.default_registry()
    builder = access.PoolBuilder(registry)
    for provider in route_cells.mask_pool_providers(registry, access, "en_US"):
        size, _loc, _cfg, _identity, _seed = access.resolve_faker_pool_identity(
            builder=builder,
            provider=provider,
            plan_pool_size=None,
            namespace=None,
            job_seed=route_cells.MASK_JOB_SEED,
            key_box=OpaqueBox(route_cells.MASK_JOB_SEED),
            deterministic=False,
            cfg={"locale": "en_US"},
        )
        assert size == 10_000, f"{provider}: default masking pool is {size}"


def test_route_cells_use_the_deleted_tables_row_counts() -> None:
    """1000 rows per scalar and 500 per composite field: a move after row 8 must move a cell."""
    assert route_cells.ROUTE_ROWS == 1000
    assert route_cells.COMPOSITE_ROWS == 500


def test_route_cells_build_the_optional_group_cells() -> None:
    """The builder emits the `<composite>+` cells, so dropping that variant fails here (AT-L29)."""
    import _engine_access as access

    registry = access.default_registry()
    built = route_cells.composite_cells("en_US", access, lambda draws: "digest")
    assert set(built) == _expected_composite_keys(registry, "en_US")
    plus = {key for key in built if "+." in key}
    assert plus == {f"composite_person+.{f}" for f in ("age", "dob", "first_name", "sex")}


def _pool_provider_registry() -> Any:
    """A registry with a Mimesis-backed poolable provider that `faker_providers()` does not list."""
    from decoy_engine.providers_v2 import get_default_registry

    registry = get_default_registry()
    caps = registry.get_capabilities("address_state")
    extra = caps.model_copy(update={"backend_type": "mimesis", "poolable": True})
    return registry.override("lock_fake_pool", registry.get_adapter("address_state"), extra)


def test_a_pool_provider_outside_the_faker_list_gets_a_route_cell() -> None:
    import _engine_access as access

    registry = _pool_provider_registry()
    assert "lock_fake_pool" not in {c.provider for c in registry.faker_providers()}
    assert "lock_fake_pool" in route_cells.scalar_providers(registry, access, "en_US")
    assert "lock_fake_pool" in _expected_route_keys(registry, "en_US")
    lock = _load_lock()["locales"]
    with pytest.raises(AssertionError, match="en_US: route keys differ from the registry"):
        _check_route(lock, registry, ("en_US",))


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


@pytest.mark.serial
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
def test_route_change_is_named(first_name_after_eight_diff: dict[str, list[str]]) -> None:
    lock = _load_lock()["locales"]
    diff = first_name_after_eight_diff
    assert "en_US route person_first_name draws" in diff["changed"]
    assert "en_US adapter person_first_name batch" not in diff["changed"]
    assert not [n for n in diff["changed"] if " route " in n and not n.endswith(" draws")]
    # The worker's clock-A route digest is what production draws in this process at clock A.
    locked = lock["en_US"]["route"]["person_first_name"]
    assert locked["draws"] == _route_digest_in_this_process("person_first_name", "en_US")


def _small_diff_en_us(baseline: dict[str, Any], stub: str) -> dict[str, list[str]]:
    observed = output_lock.capture(locales=EN_US, stub=stub)
    return output_lock.diff_locales(baseline, observed)


@pytest.fixture(scope="module")
def first_name_after_eight_diff(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, list[str]]:
    """One en_US capture under the `first_name` stub: three cells read it, and each capture is
    nine workers that build every route pool, so it runs once per module."""
    stub = _stub(tmp_path_factory.mktemp("first_name_stub"), _FIRST_NAME_AFTER_EIGHT)
    baseline = {"en_US": _load_lock()["locales"]["en_US"]}
    return _small_diff_en_us(baseline, stub)


@pytest.mark.faker_output_lock
@pytest.mark.timeout(180)
def test_composite_route_change_is_named(first_name_after_eight_diff: dict[str, list[str]]) -> None:
    diff = first_name_after_eight_diff
    changed = set(diff["changed"])
    for cell in (
        "composite_person.first_name",
        "composite_person.email",
        "composite_name_email.first_name",
        "composite_name_email.email",
    ):
        assert f"en_US composite {cell} draws" in changed, cell
    untouched = [
        n
        for n in changed
        if " composite composite_city_state_zip." in n
        or n.endswith("composite composite_provider.npi draws")
    ]
    assert untouched == []


@pytest.mark.faker_output_lock
@pytest.mark.timeout(180)
def test_mask_pool_change_is_named(first_name_after_eight_diff: dict[str, list[str]]) -> None:
    """AT-L29: a value that moves after draw 8 changes the pool cell, not the 8-draw adapter cell."""
    diff = first_name_after_eight_diff
    assert "en_US mask_pool person_first_name draws" in diff["changed"]
    assert "en_US adapter person_first_name batch" not in diff["changed"]


_FR_PHONE_AFTER_EIGHT = (
    "import faker.generator as g\n"
    "from faker.providers.phone_number.fr_FR import Provider as P\n"
    "_seed, _phone, _n = g.Generator.seed_instance, P.phone_number, {}\n"
    "def seed_instance(self, seed=None):\n"
    "    _n[id(self)] = 0\n"
    "    return _seed(self, seed)\n"
    "def phone_number(self):\n"
    "    k = id(self.generator)\n"
    "    c = _n.get(k, 0)\n"
    "    _n[k] = c + 1\n"
    "    return _phone(self) + ('x' if c >= 8 else '')\n"
    "g.Generator.seed_instance = seed_instance\n"
    "P.phone_number = phone_number\n"
)


@pytest.mark.faker_output_lock
@pytest.mark.timeout(180)
def test_mask_pool_change_is_named_in_a_non_en_us_locale(tmp_path: Path) -> None:
    """`supported_locales` gates generation only, so fr_FR default masking pools are locked too."""
    baseline = {"fr_FR": _load_lock()["locales"]["fr_FR"]}
    observed = output_lock.capture(locales=["fr_FR"], stub=_stub(tmp_path, _FR_PHONE_AFTER_EIGHT))
    diff = output_lock.diff_locales(baseline, observed)
    assert "fr_FR mask_pool person_phone draws" in diff["changed"]


# The default masking pool size drops to 5,000: the keyword default is read at call time.
_POOL_SIZE_5000 = (
    "import decoy_engine.generation.pool._runtime_pool_size as m\n"
    "m.resolve_runtime_pool_size.__kwdefaults__ = {'default': 5000}\n"
)


@pytest.mark.faker_output_lock
@pytest.mark.timeout(180)
def test_a_changed_default_pool_size_is_named(tmp_path: Path) -> None:
    baseline = {"en_US": _load_lock()["locales"]["en_US"]}
    diff = _small_diff_en_us(baseline, _stub(tmp_path, _POOL_SIZE_5000))
    assert "en_US mask_pool person_first_name draws" in diff["changed"]
    assert "en_US route person_first_name draws" not in diff["changed"]
