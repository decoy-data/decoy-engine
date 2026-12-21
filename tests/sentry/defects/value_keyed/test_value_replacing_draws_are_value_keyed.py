"""MASK-VALUE-KEYED S6 sentry: a value-replacing mask draw keys on the source value.

A rule that replaces a source value must draw from that value under the mask key, so equal values
give equal outputs in any table, order or batch. Four checks, over the one scan scope the encoder
sentry shares (`_modules.py`):

1. The draw-site catalogue says so: every mask site of those modules, plus the faker, categorical,
   code_set and formula sites of the strategy map, has `source_value` identity, except the
   positional sites derived from `POSITIONAL_SITES` (and the legacy uuid position digest).
2. That exception set is derived, not hand kept, and each member is evaluated and positional.
3. No key call of those modules takes a row identity in any argument, and no draw site seeds a
   `default_rng` or calls `resolve_seed` (a pool build of `gen.composite_build_pool` may).
4. The registered acceptance cases cover each strategy, and each child of a nested column.

Composite masking has no catalogue entry of its own (its pool build is `gen.composite_build_pool`,
identity none): its `derive(seed, ns, frame)` functions are checked by 3, the encoder sentry and
AT-12. Indirect or deliberately renamed dataflow is out of scope for the scan.
"""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path

import pytest

from decoy_engine._nested_json import nested_children
from decoy_engine.determinism import POSITIONAL_SITES
from decoy_engine.execution.native import DRAW_SITES, MASK_STRATEGY_TO_SITE, DrawSite
from tests.acceptance.mask_value_keyed._cases import CASES
from tests.sentry.defects.value_keyed._call_site import parse_call_site
from tests.sentry.defects.value_keyed._modules import (
    ROOT,
    VALUE_REPLACING_DRAW_MODULES,
    named_calls,
)

KEY_CALLS = frozenset(
    {
        "derive_index",
        "derive_index_batch",
        "derive_pool_indices",
        "value_seeds",
        "derive",
        "derive_source",
        "derive_sources",
    }
)
# Names that carry a row's identity. `r` is the row variable of the retired per-row seed
# (`r.to_bytes(8, "big")`). `row_numbers` is legal as an argument of an error-only call, but never
# of a key call.
ROW_IDENTITIES = frozenset({"row_index", "row_offset", "row_numbers", "positions", "r"})
FORBIDDEN_AT_A_DRAW_SITE = frozenset({"default_rng", "resolve_seed"})

# The mask sites keyed on a row on purpose: the three positional PRF lanes, and the uuid lane that
# digests the row number instead (kept for parity, unreachable from a supported value-replacing
# config since S2).
LEGACY_POSITION_DIGEST = "mask.faker_computed_uuid_position"
POSITIONAL_ALLOWLIST = frozenset(POSITIONAL_SITES) | {LEGACY_POSITION_DIGEST}
POSITIONAL_IDENTITIES = frozenset({"row_index", "global_row_number"})
MAPPED_STRATEGIES = ("faker", "categorical", "code_set", "formula")


def _sites() -> dict[str, DrawSite]:
    return {site.draw_site_id: site for site in DRAW_SITES}


def evaluated_sites() -> dict[str, DrawSite]:
    """Mask sites whose primary or mirror path is a shared module, plus the mapped strategies."""
    shared = set(VALUE_REPLACING_DRAW_MODULES)
    by_id = _sites()
    picked: dict[str, DrawSite] = {}
    for site_id, site in by_id.items():
        references = (site.call_site, *site.mirror_call_sites)
        if site_id.startswith("mask.") and {parse_call_site(r).path for r in references} & shared:
            picked[site_id] = site
    for strategy in MAPPED_STRATEGIES:
        site_id = MASK_STRATEGY_TO_SITE[strategy]
        picked[site_id] = by_id[site_id]
    return picked


def identity_problems(
    sites: dict[str, DrawSite], allowlist: frozenset[str] = POSITIONAL_ALLOWLIST
) -> list[str]:
    return [
        f"{site_id}: identity {site.identity!r}, not source_value"
        for site_id, site in sorted(sites.items())
        if site.identity != "source_value" and site_id not in allowlist
    ]


# --- check 1 ---------------------------------------------------------------------------------


def test_every_value_replacing_mask_site_is_keyed_on_the_source_value():
    assert identity_problems(evaluated_sites()) == []


def test_the_computed_and_positional_faker_variants_are_evaluated():
    picked = evaluated_sites()
    for site_id in (
        "mask.faker",
        "mask.faker_computed_value",
        "mask.faker_computed_uuid_value",
        "mask.faker_nondeterministic",
        "mask.faker_computed_position",
        "mask.categorical_deterministic",
        "mask.categorical_nondeterministic",
        "mask.code_set",
        "mask.formula",
    ):
        assert site_id in picked, site_id


def test_a_site_keyed_on_a_row_outside_the_allowlist_is_reported():
    site = _sites()["mask.formula"]
    row_keyed = dataclasses.replace(site, identity="row_index")
    assert identity_problems({"mask.formula": row_keyed}) != []
    assert identity_problems({"mask.formula": site}) == []


def test_generation_pool_construction_is_not_a_mask_site():
    # `gen.composite_build_pool` has identity none: a different operation from a value draw.
    assert "gen.composite_build_pool" not in evaluated_sites()
    assert _sites()["gen.composite_build_pool"].identity == "none"


# --- check 2 ---------------------------------------------------------------------------------


def test_the_allowlist_is_derived_from_the_positional_sites():
    assert set(POSITIONAL_SITES) | {LEGACY_POSITION_DIGEST} == POSITIONAL_ALLOWLIST


def test_every_allowlist_member_is_evaluated_and_positional():
    picked = evaluated_sites()
    for site_id in POSITIONAL_ALLOWLIST:
        assert site_id in picked, f"{site_id} is not among the evaluated sites"
        assert picked[site_id].identity in POSITIONAL_IDENTITIES, site_id


# --- check 3 ---------------------------------------------------------------------------------


def row_identity_findings(source: str) -> list[tuple[int, str]]:
    """`(line, name)` for each row identity found anywhere in the arguments of a key call."""
    found: list[tuple[int, str]] = []
    for call in named_calls(source, KEY_CALLS):
        for arg in (*call.node.args, *call.node.keywords):
            for node in ast.walk(arg):
                name = (
                    node.id
                    if isinstance(node, ast.Name)
                    else node.attr
                    if isinstance(node, ast.Attribute)
                    else node.arg
                    if isinstance(node, ast.keyword)
                    else None
                )
                if name in ROW_IDENTITIES:
                    found.append((call.line, name))
    return found


def _pool_build_functions() -> set[tuple[str, str]]:
    """`(path, qualified function)` of each `gen.composite_build_pool` call site: the only
    place a seeded generator is legal in a shared module."""
    site = _sites()["gen.composite_build_pool"]
    parsed = [parse_call_site(r) for r in (site.call_site, *site.mirror_call_sites)]
    return {(p.path, p.qualified) for p in parsed}


def forbidden_draw_calls(rel: str, source: str) -> list[tuple[int, str]]:
    allowed = _pool_build_functions()
    return [
        (call.line, call.name)
        for call in named_calls(source, FORBIDDEN_AT_A_DRAW_SITE)
        if (rel, call.function) not in allowed
    ]


@pytest.mark.parametrize(
    "source",
    [
        "derive_index(k, ns, row_index)",
        "from x import derive_index as di\ndi(k, ns, self.row_offset)",
        "m.derive(seed, ns, positions[0])",
        "derive_index_batch(k, namespace=ns, row_numbers=n)",
        'derive_source(label, r.to_bytes(8, "big"))',
        "value_seeds(key, ns, [encode(i) for i in row_index])",
        # An assigned alias of a key call is still that call.
        "pick = module.derive_index\npick(k, ns, row_index)",
    ],
)
def test_the_scan_sees_a_row_identity_in_every_spelling(source: str):
    assert row_identity_findings(source) != []


def test_the_scan_leaves_a_source_keyed_call_alone():
    assert row_identity_findings("derive_index(k, ns, faker_key_bytes(v), pool_size=n)") == []
    # An error-only argument of a call that is not a key call is legal.
    assert row_identity_findings("apply(col, rule, row_numbers=numbers)") == []


@pytest.mark.parametrize("rel", VALUE_REPLACING_DRAW_MODULES)
def test_no_key_call_takes_a_row_identity(rel: str):
    found = row_identity_findings((ROOT / rel).read_text(encoding="utf-8"))
    assert not found, f"{rel}: key the draw on the source value: {found}"


@pytest.mark.parametrize("rel", VALUE_REPLACING_DRAW_MODULES)
def test_no_draw_site_seeds_a_generator_or_resolves_a_job_seed(rel: str):
    found = forbidden_draw_calls(rel, (ROOT / rel).read_text(encoding="utf-8"))
    assert not found, f"{rel}: a value draw must not use {found}"


def test_only_the_pool_build_functions_may_seed_a_generator():
    path = "generation/composite/_provider.py"
    source = (
        "class CompositeProvider:\n"
        "    def build_pool(self):\n"
        "        return default_rng(1)\n"
        "    def derive(self):\n"
        "        return default_rng(2)\n"
    )
    assert forbidden_draw_calls(path, source) == [(5, "default_rng")]


def test_every_pool_build_exemption_names_a_real_function():
    for rel, qualified in _pool_build_functions():
        calls = named_calls((ROOT / rel).read_text(encoding="utf-8"), {"default_rng"})
        assert any(c.function == qualified for c in calls), f"stale exemption {rel}::{qualified}"


# --- check 4 ---------------------------------------------------------------------------------


def _strategies(columns: list[dict]) -> set[str]:
    found: set[str] = set()
    for column in columns:
        found.add(column["strategy"])
        provider = column.get("provider") or ""
        if provider.startswith("composite_"):
            found.add("composite")
        if column["strategy"] == "nested":
            # The one reader of a nested column's children, so the single and indexed forms agree.
            for child in nested_children(column.get("provider_config", {})):
                found.add(f"nested:{child.strategy}")
    return found


_CHILD = {"target": "$.a", "strategy": "faker", "strategy_config": {"provider": "x"}}


def test_nested_coverage_is_the_same_for_the_single_and_the_indexed_form():
    single = {"name": "p", "strategy": "nested", "provider_config": dict(_CHILD)}
    indexed = {"name": "p", "strategy": "nested", "provider_config": {"rules": [dict(_CHILD)]}}
    assert _strategies([single]) == _strategies([indexed]) == {"nested", "nested:faker"}


def test_a_rules_key_on_a_column_that_is_not_nested_covers_nothing():
    column = {"name": "p", "strategy": "faker", "provider_config": {"rules": [dict(_CHILD)]}}
    assert _strategies([column]) == {"faker"}


def test_the_registered_acceptance_cases_cover_every_value_replacing_strategy(tmp_path: Path):
    covered: set[str] = set()
    for case in CASES.values():
        covered |= _strategies(case.build(tmp_path))
    wanted = {*MAPPED_STRATEGIES, "composite", "nested"}
    wanted |= {f"nested:{s}" for s in MAPPED_STRATEGIES}
    assert wanted <= covered, f"no acceptance case for {sorted(wanted - covered)}"
