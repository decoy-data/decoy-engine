"""The child-key check and `ValueOrigins` walk the relationships twice; they must not drift.

Both answer "does a masking rule write this child key". The check reads it from its own parse of
the raw config (`_Keys.rules_of`); `unmask` and the run check read it from `ValueOrigins`, built on
the normalised edges. They share only the decision whether an unlisted key is written
(`copies_into`). Until one parser gives both the same edges, this test runs the two over the same
shapes: chains, composite keys, an unlisted middle column, `remap` and several parents.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.plan.checks._relationship_child_rules import _edges, _keys, _pairs
from decoy_engine.plan.column_access import ValueOrigins
from decoy_engine.providers_v2 import get_default_registry

_FPE = {"strategy": "fpe", "namespace": "ids"}
_HASH = {"strategy": "hash", "namespace": "ids"}
_KEEP = {"strategy": "passthrough"}
_CHILD = {"strategy": "from_parent"}


def _col(name: str, rule: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, **rule}


def _rel(parent: str, pcols: list[str], child: str, ccols: list[str], policy: str) -> dict:
    return {
        "parent": {"table": parent, "columns": pcols},
        "children": [{"table": child, "columns": ccols}],
        "orphan_policy": policy,
    }


def _shapes(policy: str, top: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Each shape as a config, for one orphan policy and one rule at the top of the chain."""
    a = {"name": "a", "columns": [_col("id", top), _col("x", top), _col("y", top)]}
    other = {"name": "z", "columns": [_col("id", top)]}
    return {
        "one edge": {
            "tables": [a, {"name": "b", "columns": [_col("aid", _CHILD)]}],
            "relationships": [_rel("a", ["id"], "b", ["aid"], policy)],
        },
        "chain": {
            "tables": [
                a,
                {"name": "b", "columns": [_col("aid", _CHILD)]},
                {"name": "c", "columns": [_col("bid", _CHILD)]},
            ],
            "relationships": [
                _rel("a", ["id"], "b", ["aid"], policy),
                _rel("b", ["aid"], "c", ["bid"], policy),
            ],
        },
        "composite key": {
            "tables": [
                a,
                {"name": "b", "columns": [_col("ax", _CHILD), _col("ay", _CHILD)]},
            ],
            "relationships": [_rel("a", ["x", "y"], "b", ["ax", "ay"], policy)],
        },
        "composite then single": {
            "tables": [
                a,
                {"name": "b", "columns": [_col("ax", _CHILD), _col("ay", _CHILD)]},
                {"name": "c", "columns": [_col("bx", _CHILD)]},
            ],
            "relationships": [
                _rel("a", ["x", "y"], "b", ["ax", "ay"], policy),
                _rel("b", ["ax"], "c", ["bx"], policy),
            ],
        },
        "several parents": {
            "tables": [a, other, {"name": "c", "columns": [_col("k", _CHILD)]}],
            "relationships": [
                _rel("a", ["id"], "c", ["k"], policy),
                _rel("z", ["id"], "c", ["k"], policy),
            ],
        },
    }


# A `from_parent` key that is the parent of a `remap` edge cannot mint an orphan: the run refuses it
# (`tests/acceptance/unlisted_middle_key/test_refusals.py`), so the two walks are not asked about it. A key
# column with no entry is refused by the run as an undeclared column, for the same reason.
_FROM_PARENT_PARENTS = ("chain", "composite then single")
_CASES = [
    (name, policy, rule_name)
    for name in _shapes("fail", _FPE)
    for policy in ("preserve", "warn", "remap", "fail")
    for rule_name in ("fpe", "hash", "keep")
    if not (policy == "remap" and name in _FROM_PARENT_PARENTS)
]


@pytest.mark.parametrize(("shape", "policy", "rule_name"), _CASES)
def test_both_walks_say_whether_a_rule_writes_a_listed_child_key(
    shape: str, policy: str, rule_name: str
) -> None:
    top = {"fpe": _FPE, "hash": _HASH, "keep": _KEEP}[rule_name]
    config = _shapes(policy, top)[shape]
    keys = _keys(config, _pairs(list(_edges(config))))
    origins = ValueOrigins.from_config(config, get_default_registry())
    listed = [column for column in keys.by_child if column in keys.entries]
    assert listed
    for column in listed:
        written_by_a_rule = bool(list(keys.rules_of(column)))
        assert written_by_a_rule == (not origins.of(*column).kept), (shape, policy, column)
