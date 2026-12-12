"""INIT-RULES E1: `pick_rule` and `expand_policy` share one ranking (IR-E15)."""

from __future__ import annotations

from itertools import combinations_with_replacement
from typing import Any

import pytest

from decoy_engine.config.policy import (
    ColumnDecision,
    FieldFacts,
    PolicyRule,
    PrecedenceLevel,
    pick_rule,
    selector_level,
)
from tests.unit.config.policy._helpers import codes, col, expand, raw_config, refusal, table

KIND = "decoy-rules/v1"
_FACTS = FieldFacts(table="orders", column="customer_id", classification="email")


def _rule(rule_id: str, select: dict[str, Any], **decision: Any) -> dict[str, Any]:
    return {"id": rule_id, "select": select, "strategy": "hash", **decision}


# -- IR-E15: pick_rule and expand_policy share one ranking ---------------------------------------

_SELECTS = [
    {"table": "orders", "column": "customer_id"},
    {"classification": "email"},
    {"table": "orders"},
    {"column": "*_id"},
    {"column": "customer_id"},
    {"table": "ord*"},
]
_DECISIONS = [{"strategy": "hash", "namespace": "a"}, {"strategy": "redact"}]


def _rules(first: int, second: int, other: int) -> list[dict[str, Any]]:
    return [
        {"id": "r0", "select": _SELECTS[first], **_DECISIONS[0]},
        {"id": "r1", "select": _SELECTS[second], **_DECISIONS[other]},
    ]


GRID = [
    (i, j, other)
    for i, j in combinations_with_replacement(range(len(_SELECTS)), 2)
    for other in range(len(_DECISIONS))
]


@pytest.mark.parametrize(("first", "second", "other"), GRID)
def test_pick_rule_and_expand_policy_agree(first: int, second: int, other: int) -> None:
    rules = _rules(first, second, other)
    parsed = [PolicyRule.model_validate(r) for r in rules]
    pick = pick_rule(parsed, _FACTS)
    raw = raw_config([table("orders", col("customer_id", classification="email"))])
    assert pick.matched == ("r0", "r1")
    # Independent of the ranking: a clash needs one level and two different decisions.
    same_level = selector_level(parsed[0].select) == selector_level(parsed[1].select)
    assert (pick.conflict is not None) == (same_level and other == 1)
    if pick.conflict is None:
        _, expansion = expand(raw, {"rules": rules})
        (field,) = expansion.fields
        assert pick.decision == field.decision
        assert pick.level == field.level
        assert pick.agreeing == tuple(s.id for s in field.sources)
        assert pick.decision is not None
        return
    exc = refusal(raw, {"rules": rules})
    assert codes(exc) == ["policy_rule_conflict"]
    first_id, second_id = pick.conflict
    assert pick.decision is None
    assert pick.level is not None
    text = exc.errors()[0]["msg"]
    assert f"rule {first_id} and rule {second_id}" in text
    assert f"level {pick.level.label}" in text


def test_pick_rule_reports_every_match_before_it_ranks() -> None:
    rules = [
        PolicyRule.model_validate(_rule("exact", _SELECTS[0], namespace="a")),
        PolicyRule.model_validate(_rule("glob", _SELECTS[3], namespace="b")),
        PolicyRule.model_validate(_rule("miss", {"column": "other"})),
    ]
    pick = pick_rule(rules, _FACTS)
    assert pick.matched == ("exact", "glob")
    assert pick.agreeing == ("exact",)
    assert pick.level is PrecedenceLevel.EXACT_FIELD
    assert pick.decision == ColumnDecision(strategy="hash", namespace="a")


def test_pick_rule_with_no_match_has_no_pick() -> None:
    rules = [PolicyRule.model_validate(_rule("miss", {"column": "other"}))]
    pick = pick_rule(rules, _FACTS)
    assert (pick.matched, pick.decision, pick.level, pick.agreeing, pick.conflict) == (
        (),
        None,
        None,
        (),
        None,
    )


def test_the_levels_pick_rule_ranks_by_come_from_selector_level() -> None:
    selectors = [PolicyRule.model_validate(_rule("r", s)).select for s in _SELECTS]
    levels = [selector_level(s) for s in selectors]
    assert levels == [
        PrecedenceLevel.EXACT_FIELD,
        PrecedenceLevel.EXACT_OBJECT_OR_CLASSIFICATION,
        PrecedenceLevel.EXACT_OBJECT_OR_CLASSIFICATION,
        PrecedenceLevel.SCOPED_PATTERN,
        PrecedenceLevel.SCOPED_PATTERN,
        PrecedenceLevel.SCOPED_PATTERN,
    ]
