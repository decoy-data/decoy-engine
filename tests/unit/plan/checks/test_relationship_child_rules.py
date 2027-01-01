"""A relationship child key column that declares a mask gets one, or the plan is refused.

Both sites that check a config (`run_config_only_checks`, `compile_plan`) give the same verdict,
with the code and the position asserted apart. What a run publishes for these shapes is in
`tests/integration/test_relationship_child_routes.py`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from decoy_engine import run_config_only_checks
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import PlanCompileError, compile_plan
from decoy_engine.plan.checks._relationship_child_rules import (
    MASKS_EVERY_VALUE,
    MAY_KEEP_A_VALUE,
    check_relationship_child_rules,
)
from decoy_engine.plan.column_access import SURFACE_DECLARATIONS
from tests._refusal_text import assert_summary_text
from tests.unit._dps_helpers import empty_profile

RULE = "relationship_child_rule_mismatch"
DIFFERS = "relationship_child_rule_differs"
POLICY = "relationship_orphan_policy_unmasked"
ORDER = "relationship_key_order_unsupported"
ROOT = Path(__file__).resolve().parents[4]
MARKER = "marker7731"

PASS = {"strategy": "passthrough"}
FOLLOW = {"strategy": "from_parent"}
HASH = {"strategy": "hash", "namespace": "n"}
REDACT = {"strategy": "redact"}
FAKER = {"strategy": "faker", "provider": "person_email", "namespace": "n"}
SHUFFLE = {"strategy": "shuffle", "namespace": "n", "deterministic": True}
SHORT = {"strategy": "truncate", "provider_config": {"length": 2}}
LONG = {"strategy": "truncate", "provider_config": {"length": 9}}
GATED = {**HASH, "when": "g == 'x'"}

Rule = dict[str, Any] | None


def col(name: str, rule: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, **rule}


def table(name: str, **rules: Rule) -> dict[str, Any]:
    """A table with one column per rule; `None` leaves the column out of `columns`."""
    return {"name": name, "columns": [col(k, r) for k, r in rules.items() if r is not None]}


def edge(parent: str, child: str, policy: Any = "fail") -> dict[str, Any]:
    """`"a.k,j"` is table `a`, columns `k` and `j`."""

    def end(text: str) -> dict[str, Any]:
        name, columns = text.split(".")
        return {"table": name, "columns": columns.split(",")}

    return {
        "parent": end(parent),
        "children": [end(child)],
        "orphan_policy": policy,
        "namespace": "n",
    }


def config(tables: list[dict[str, Any]], *edges: dict[str, Any]) -> dict[str, Any]:
    return {"global_settings": {"seed": 1}, "tables": tables, "relationships": list(edges)}


def pair(parent: Rule, child: Rule, policy: str = "fail") -> dict[str, Any]:
    return config([table("a", k=parent), table("b", k=child)], edge("a.k", "b.k", policy))


def chain(a: Rule, b: Rule, c: Rule, upper: str = "fail", lower: str = "fail") -> dict[str, Any]:
    tables = [table("a", k=a), table("b", k=b), table("c", k=c)]
    return config(tables, edge("a.k", "b.k", upper), edge("b.k", "c.k", lower))


def refused(cfg: dict[str, Any], code: str, path: str) -> None:
    with pytest.raises(PlanCompileError) as err:
        check_relationship_child_rules(cfg)
    assert (err.value.code, err.value.path) == (code, path)


# --- one relationship --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("parent", "child"),
    [
        (HASH, HASH),
        (HASH, FOLLOW),
        (PASS, PASS),
        (PASS, FOLLOW),
        (None, FOLLOW),
        (None, PASS),
        (PASS, None),
        (GATED, FOLLOW),
        (SHORT, SHORT),
        (LONG, FOLLOW),
        (SHUFFLE, SHUFFLE),
    ],
)
@pytest.mark.parametrize("policy", ["fail", "preserve", "warn"])
def test_a_child_that_declares_what_it_receives_is_accepted(
    parent: Rule, child: Rule, policy: str
) -> None:
    check_relationship_child_rules(pair(parent, child, policy))


@pytest.mark.parametrize(
    ("parent", "child"),
    [
        (HASH, PASS),
        (HASH, REDACT),
        (HASH, {**HASH, "namespace": "m"}),
        (HASH, GATED),
        (HASH, {**FOLLOW, "when": "g == 'x'"}),
        (FAKER, HASH),
        (GATED, PASS),
        (SHUFFLE, PASS),
        ({"strategy": "date_shift", "provider_config": {"preserve_values": ["9999-12-31"]}}, HASH),
    ],
)
@pytest.mark.parametrize("policy", ["fail", "preserve", "warn", "remap"])
def test_a_child_that_declares_something_else_than_its_masked_key_is_refused(
    parent: Rule, child: Rule, policy: str
) -> None:
    refused(pair(parent, child, policy), DIFFERS, "tables.b.columns.k.strategy")


def test_a_when_has_nothing_to_contradict_over_an_unmasked_key() -> None:
    for child in (PASS, FOLLOW):
        check_relationship_child_rules(pair(PASS, {**child, "when": "g == 'x'"}))


@pytest.mark.parametrize(
    ("parent", "child"),
    [
        (PASS, HASH),
        (PASS, REDACT),
        (None, HASH),
        (GATED, HASH),
        (GATED, GATED),
        (LONG, HASH),
        (LONG, SHORT),
        (LONG, {"strategy": "truncate", "provider_config": {"length": 9, "keep": "head"}}),
        (SHORT, FAKER),
        (SHUFFLE, HASH),
        ({"strategy": "formula", "provider_config": {"formula": "value"}}, HASH),
        ({"strategy": "text_redact"}, HASH),
        ({"strategy": "not_placed_yet"}, HASH),
    ],
)
@pytest.mark.parametrize("policy", ["fail", "preserve", "warn", "remap"])
def test_a_child_that_declares_a_mask_over_a_key_that_can_stay_unmasked_is_refused(
    parent: Rule, child: Rule, policy: str
) -> None:
    refused(pair(parent, child, policy), RULE, "tables.b.columns.k.strategy")


def test_a_blank_when_is_no_gate() -> None:
    check_relationship_child_rules(pair({**HASH, "when": "  "}, HASH))


def test_an_empty_options_block_equals_none() -> None:
    bare = {"strategy": "text_redact"}
    check_relationship_child_rules(pair(bare, {**bare, "provider_config": {}}))


# --- other shapes ------------------------------------------------------------------------


def test_a_composite_key_is_judged_per_member() -> None:
    tables = [table("a", k=HASH, j=PASS), table("b", k=HASH, j=HASH)]
    refused(config(tables, edge("a.k,j", "b.k,j")), RULE, "tables.b.columns.j.strategy")
    tables[1] = table("b", k=HASH, j=PASS)
    check_relationship_child_rules(config(tables, edge("a.k,j", "b.k,j")))


def test_a_self_reference_is_judged_like_two_tables() -> None:
    refused(
        config([table("e", id=PASS, boss=HASH)], edge("e.id", "e.boss")),
        RULE,
        "tables.e.columns.boss.strategy",
    )
    check_relationship_child_rules(config([table("e", id=HASH, boss=HASH)], edge("e.id", "e.boss")))


@pytest.mark.parametrize(
    ("parent", "child"), [("e.org,id", "e.org,boss"), ("e.org,alt,id", "e.alt,org,boss")]
)
@pytest.mark.parametrize("tenant", [HASH, PASS])
def test_a_masked_member_on_both_ends_of_a_self_reference_is_refused(
    parent: str, child: str, tenant: Rule
) -> None:
    cfg = config([table("e", org=tenant, alt=tenant, id=HASH, boss=HASH)], edge(parent, child))
    if tenant is PASS:
        check_relationship_child_rules(cfg)
    else:
        refused(cfg, ORDER, "relationships[0]")


@pytest.mark.parametrize("tenant", [HASH, PASS])
def test_a_masked_tenant_id_of_two_tables_that_reference_each_other_is_refused(
    tenant: Rule,
) -> None:
    tables = [table(n, org=tenant, id=HASH, ref=HASH) for n in ("a", "b")]
    cfg = config(tables, edge("a.org,id", "b.org,ref"), edge("b.org,id", "a.org,ref"))
    if tenant is PASS:
        check_relationship_child_rules(cfg)
    else:
        refused(cfg, ORDER, "relationships[0]")


@pytest.mark.parametrize("member", [HASH, FOLLOW, PASS, None])
@pytest.mark.parametrize("child", [HASH, FOLLOW, PASS])
def test_a_member_of_a_composite_key_read_in_its_own_table_is_refused(
    member: Rule, child: Rule
) -> None:
    def cfg(last: str, name: str = "x") -> dict[str, Any]:
        tables = [table("a", k=HASH, j=HASH), table("m", k=member, j=FOLLOW, x=child)]
        tables.append(table("c", x=child))
        return config(tables, edge("a.k,j", "m.k,j"), edge("m.k", f"{last}.{name}"))

    refused(cfg("m"), ORDER, "relationships[1]")
    later = cfg("c")
    if PASS in (member, child):  # the values are masked, whatever these two say
        refused(
            later, DIFFERS, f"tables.{'m.columns.k' if member is PASS else 'c.columns.x'}.strategy"
        )
    else:
        check_relationship_child_rules(later)


def test_a_ring_through_a_third_table_is_seen() -> None:
    tables = [table(n, k=HASH, j=HASH, r=HASH, s=HASH) for n in ("a", "m", "c", "d")]
    links = [edge("a.k,j", "m.k,j"), edge("m.k", "c.k"), edge("c.r", "d.r")]
    check_relationship_child_rules(config(tables, *links))
    refused(config(tables, *links, edge("d.s", "m.s")), ORDER, "relationships[1]")


def test_a_whole_composite_key_as_a_parent_key_is_ordered() -> None:
    tables = [table("a", k=HASH, j=HASH), table("m", k=HASH, j=HASH, x=HASH, y=HASH)]
    check_relationship_child_rules(config(tables, edge("a.k,j", "m.k,j"), edge("m.k,j", "m.x,y")))


def test_an_unlisted_column_ends_a_chain() -> None:
    refused(chain(HASH, None, HASH), RULE, "tables.c.columns.k.strategy")


def test_an_unlisted_member_of_a_composite_key_in_the_middle_is_masked_with_the_key() -> None:
    tables = [table("a", k=HASH, j=HASH), table("b", j=FOLLOW), table("c", k=HASH, j=HASH)]
    links = (edge("a.k,j", "b.k,j"), edge("b.k,j", "c.k,j"))
    check_relationship_child_rules(config(tables, *links))
    tables[0] = table("a", k=PASS, j=HASH)
    refused(config(tables, *links), RULE, "tables.c.columns.k.strategy")


def test_every_parent_of_a_child_is_judged() -> None:
    tables = [table("a", k=HASH), table("z", k=PASS), table("b", k=HASH)]
    links = (edge("a.k", "b.k"), edge("z.k", "b.k"))
    for order in (links, links[::-1]):
        refused(config(tables, *order), RULE, "tables.b.columns.k.strategy")


def test_a_chain_is_judged_by_the_rule_at_its_top() -> None:
    for middle in (FOLLOW, HASH):
        check_relationship_child_rules(chain(HASH, middle, HASH))
        refused(chain(HASH, middle, REDACT), DIFFERS, "tables.c.columns.k.strategy")
    for middle in (PASS, LONG):
        refused(chain(HASH, middle, HASH), DIFFERS, "tables.b.columns.k.strategy")
    for middle in (PASS, FOLLOW):
        refused(chain(PASS, middle, HASH), RULE, "tables.c.columns.k.strategy")


def test_an_orphan_is_judged_by_the_rule_of_the_immediate_parent() -> None:
    refused(chain(HASH, PASS, HASH, "fail", "remap"), RULE, "tables.c.columns.k.strategy")
    refused(chain(HASH, PASS, FOLLOW, "fail", "remap"), POLICY, "relationships[1].orphan_policy")
    # The unmasked orphan minted in `c` reaches `d` as a key `c` holds.
    longer = chain(HASH, PASS, PASS, "fail", "remap")
    longer["tables"].append(table("d", k=HASH))
    longer["relationships"].append(edge("c.k", "d.k"))
    refused(longer, RULE, "tables.d.columns.k.strategy")
    # The rule of `b` masks the orphans of `c`, so it may differ from the rule of `a`. Its `when`
    # may not, and `c` can match only one of the two rules its keys come from.
    check_relationship_child_rules(chain(HASH, REDACT, FOLLOW, "fail", "remap"))
    check_relationship_child_rules(chain(HASH, HASH, HASH, "fail", "remap"))
    unmasked = chain(HASH, PASS, None, "fail", "remap")  # `passthrough` masks no orphan
    refused(unmasked, DIFFERS, "tables.b.columns.k.strategy")
    refused(chain(HASH, REDACT, FOLLOW), DIFFERS, "tables.b.columns.k.strategy")
    for policy in ("fail", "remap"):
        for last in (HASH, FOLLOW):
            refused(
                chain(HASH, GATED, last, "fail", policy), DIFFERS, "tables.b.columns.k.strategy"
            )
    for last in (HASH, REDACT):
        cfg = chain(HASH, REDACT, last, "fail", "remap")
        refused(cfg, DIFFERS, "tables.c.columns.k.strategy")
        cfg["tables"].append(table("d", k=HASH))  # the redacted orphan is a key of `c`
        cfg["tables"][2] = table("c", k=FOLLOW)
        cfg["relationships"].append(edge("c.k", "d.k"))
        refused(cfg, DIFFERS, "tables.d.columns.k.strategy")


@pytest.mark.parametrize("child", [PASS, FOLLOW])
def test_a_chain_with_no_mask_at_all_is_accepted_under_remap(child: Rule) -> None:
    check_relationship_child_rules(chain(PASS, PASS, child, "remap", "remap"))


def test_a_generated_parent_leaves_the_child_unmasked() -> None:
    parent = {
        "name": "a",
        "row_count": 3,
        "generate_columns": [{"name": "k", "type": "sequence", "start": 1}],
    }
    for child, ok in ((PASS, True), (FOLLOW, True), (HASH, False)):
        cfg = config([parent, table("b", k=child)], edge("a.k", "b.k"))
        if ok:
            check_relationship_child_rules(cfg)
        else:
            refused(cfg, RULE, "tables.b.columns.k.strategy")


def test_a_cycle_ends_the_walk() -> None:
    tables = [table("a", k=HASH), table("b", k=HASH)]
    check_relationship_child_rules(config(tables, edge("a.k", "b.k"), edge("b.k", "a.k")))


# --- orphan policies ---------------------------------------------------------------------


@pytest.mark.parametrize("upper", ["preserve", "warn"])
@pytest.mark.parametrize(
    ("child", "lower", "ok"),
    [
        (HASH, "remap", False),
        (HASH, "fail", False),
        (FOLLOW, "remap", False),
        (FOLLOW, "fail", True),
        (HASH, "preserve", True),
        (HASH, "warn", True),
    ],
)
def test_an_orphan_kept_above_meets_the_policy_below(
    upper: str, child: Rule, lower: str, ok: bool
) -> None:
    cfg = chain(HASH, HASH, child, upper, lower)
    if ok:
        check_relationship_child_rules(cfg)
    else:
        refused(cfg, POLICY, "relationships[1].orphan_policy")


def test_a_child_declared_unmasked_below_a_kept_orphan_differs_from_its_key() -> None:
    cfg = chain(HASH, HASH, PASS, "preserve", "remap")
    refused(cfg, DIFFERS, "tables.c.columns.k.strategy")


def test_two_parent_keys_with_different_rules_leave_only_from_parent() -> None:
    tables = [table("a", k=HASH), table("q", k=REDACT)]
    links = (edge("a.k", "b.k"), edge("q.k", "b.k"))
    for child in (HASH, REDACT):
        cfg = config([*tables, table("b", k=child)], *links)
        refused(cfg, DIFFERS, "tables.b.columns.k.strategy")
    check_relationship_child_rules(config([*tables, table("b", k=FOLLOW)], *links))


def test_a_composite_or_self_referencing_key_is_compared_by_column() -> None:
    tables = [table("a", k=HASH, j=FAKER), table("b", k=HASH, j=HASH)]
    refused(config(tables, edge("a.k,j", "b.k,j")), DIFFERS, "tables.b.columns.j.strategy")
    own = config([table("e", id=HASH, boss=REDACT)], edge("e.id", "e.boss"))
    refused(own, DIFFERS, "tables.e.columns.boss.strategy")


def test_an_orphan_kept_two_relationships_above_is_seen() -> None:
    cfg = chain(HASH, FOLLOW, FOLLOW, "preserve", "fail")
    cfg["tables"].append(table("d", k=HASH))
    cfg["relationships"].append(edge("c.k", "d.k"))
    refused(cfg, POLICY, "relationships[2].orphan_policy")


@pytest.mark.parametrize("upper", ["remap", "fail"])
@pytest.mark.parametrize("lower", ["remap", "fail", "preserve", "warn"])
def test_a_chain_that_keeps_no_orphan_above_is_accepted(upper: str, lower: str) -> None:
    check_relationship_child_rules(chain(HASH, HASH, HASH, upper, lower))


@pytest.mark.parametrize("child", [SHUFFLE, FOLLOW])
def test_shuffle_cannot_mask_an_orphan(child: Rule) -> None:
    refused(pair(SHUFFLE, child, "remap"), POLICY, "relationships[0].orphan_policy")
    # A child declared unmasked makes no such promise. It is refused for its rule.
    refused(pair(SHUFFLE, PASS, "remap"), DIFFERS, "tables.b.columns.k.strategy")


def test_an_orphan_shuffled_alone_above_is_seen_below() -> None:
    cfg = chain(SHUFFLE, PASS, SHUFFLE, "remap", "fail")
    refused(cfg, POLICY, "relationships[1].orphan_policy")


def test_keys_of_different_length_are_left_to_the_config_model() -> None:
    tables = [table("a", k=PASS, j=PASS), table("b", k=HASH)]
    check_relationship_child_rules(config(tables, edge("a.k,j", "b.k")))


@pytest.mark.parametrize("one", ["preserve", "warn", "fail", "remap"])
@pytest.mark.parametrize("two", ["preserve", "warn", "fail", "remap"])
@pytest.mark.parametrize("child", [HASH, FOLLOW])
def test_composite_keys_that_share_a_masked_column_need_policies_that_agree(
    one: str, two: str, child: Rule
) -> None:
    def cfg(tenant: Rule, member: Rule) -> dict[str, Any]:
        tables = [table(n, org=tenant, id=HASH) for n in ("p", "q")]
        tables.append(table("c", org=member, r=child, s=child))
        return config(tables, edge("p.org,id", "c.org,r", one), edge("q.id,org", "c.s,org", two))

    kept = {"preserve", "warn"}
    if (one in kept) == (two in kept):
        check_relationship_child_rules(cfg(HASH, child))
    else:
        refused(cfg(HASH, child), POLICY, "relationships[1].orphan_policy")
    check_relationship_child_rules(cfg(PASS, PASS))


@pytest.mark.parametrize(("one", "two"), [("fail", "preserve"), ("warn", "remap")])
@pytest.mark.parametrize("composite_first", [True, False])
def test_a_key_of_its_own_and_a_composite_key_need_policies_that_agree(
    one: str, two: str, composite_first: bool
) -> None:
    def cfg(first: str, second: str, tenant: Rule = HASH) -> dict[str, Any]:
        tables = [table("tenants", id=tenant), table("users", org=tenant, id=HASH)]
        tables.append(table("orders", org=tenant, user=HASH))
        links = [edge("tenants.id", "orders.org"), edge("users.org,id", "orders.org,user")]
        links = links[::-1] if composite_first else links
        links[0]["orphan_policy"], links[1]["orphan_policy"] = first, second
        return config(tables, *links)

    refused(cfg(one, two), POLICY, "relationships[1].orphan_policy")
    refused(cfg(two, one), POLICY, "relationships[1].orphan_policy")
    check_relationship_child_rules(cfg(one, one))
    check_relationship_child_rules(cfg(one, two, PASS))


def test_two_single_column_keys_may_mix_policies() -> None:
    tables = [table("a", k=HASH), table("b", k=HASH), table("c", k=HASH)]
    check_relationship_child_rules(
        config(tables, edge("a.k", "c.k", "fail"), edge("b.k", "c.k", "preserve"))
    )


@pytest.mark.parametrize("policy", [None, "bogus", ["remap"]])
def test_a_policy_the_config_model_refuses_is_not_judged_here(policy: Any) -> None:
    cfg = chain(HASH, HASH, HASH, "preserve")
    cfg["relationships"][1]["orphan_policy"] = policy
    check_relationship_child_rules(cfg)


@pytest.mark.parametrize(
    "relationships",
    [None, "x", [None], [{"parent": None, "children": None}], [{"parent": {"table": 1}}]],
)
def test_a_block_of_another_shape_is_left_to_the_config_model(relationships: Any) -> None:
    check_relationship_child_rules({"tables": [table("a", k=HASH)], "relationships": relationships})
    check_relationship_child_rules({"tables": None, "relationships": relationships})


# --- the entries, the text and the lists ---------------------------------------------------


def _compile(cfg: dict[str, Any]) -> Any:
    return compile_plan(
        cfg,
        empty_profile(),
        decoy_engine_version="test",
        instance_default_locale=None,
        sources=NO_SOURCES,
    )


@pytest.mark.parametrize("site", [run_config_only_checks, _compile])
def test_both_config_sites_refuse_with_the_summary_alone(site: Any) -> None:
    marked = {"strategy": "truncate", "provider_config": {"length": 9, "mask_char": "#"}}
    for cfg, code, path in (
        (pair(marked, {**HASH, "namespace": MARKER}), RULE, "tables.b.columns.k.strategy"),
        (pair(HASH, {**HASH, "namespace": MARKER}), DIFFERS, "tables.b.columns.k.strategy"),
        (
            chain(HASH, HASH, HASH, "preserve", "remap"),
            POLICY,
            "relationships[1].orphan_policy",
        ),
        (
            config([table("e", org=HASH, id=HASH, boss=HASH)], edge("e.org,id", "e.org,boss")),
            ORDER,
            "relationships[0]",
        ),
    ):
        with pytest.raises(PlanCompileError) as err:
            site(cfg)
        assert (err.value.code, err.value.path) == (code, path)
        assert_summary_text(err.value)
        assert MARKER not in str(err.value) and "#" not in str(err.value)


@pytest.mark.parametrize("site", [run_config_only_checks, _compile])
def test_an_option_a_strategy_cannot_use_keeps_its_own_code(site: Any) -> None:
    broken = {"strategy": "truncate", "provider_config": {"length": 0}}
    with pytest.raises(PlanCompileError) as err:
        site(pair(PASS, broken))
    assert err.value.code == "truncate_length_invalid"


def test_every_mask_strategy_is_in_one_list() -> None:
    scalar = {n.removeprefix("scalar:") for n in SURFACE_DECLARATIONS if n.startswith("scalar:")}
    assert not MASKS_EVERY_VALUE & MAY_KEEP_A_VALUE
    # `from_parent` is no rule of its own, as `passthrough` is none.
    assert scalar - {"passthrough", "from_parent"} == MASKS_EVERY_VALUE | MAY_KEEP_A_VALUE


def _shipped() -> list[Any]:
    found: list[Any] = []
    for folder in ("examples", "testflight/jobs", "tests/fixtures/golden"):
        for path in sorted((ROOT / folder).rglob("*.y*ml")):
            found.append(pytest.param(path.read_text(), id=str(path.relative_to(ROOT))))
    for path in sorted((ROOT / "docs").glob("*.md")):
        for n, block in enumerate(re.findall(r"```yaml\n(.*?)```", path.read_text(), re.S)):
            if "relationships:" in block and "tables:" in block:
                found.append(pytest.param(block, id=f"{path.name}-{n}"))
    return found


@pytest.mark.parametrize("text", _shipped())
def test_shipped_configs_are_accepted(text: str) -> None:
    loaded = yaml.safe_load(text)
    for cfg in (loaded, loaded.get("config") if isinstance(loaded, dict) else None):
        if isinstance(cfg, dict):
            check_relationship_child_rules(cfg)
