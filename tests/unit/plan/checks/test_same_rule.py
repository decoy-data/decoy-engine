"""`same_rule` compares two entries as they are written, by value and type."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.contracts.value_keyed import default_namespace
from decoy_engine.plan.checks._same_rule import Namespaces, same_options, same_rule

BARE = {"name": "k", "strategy": "hash"}
MAIL = {"name": "k", "strategy": "faker", "provider": "person_email", "deterministic": True}


def rule(**fields: Any) -> dict[str, Any]:
    return {**BARE, **fields}


def options(**config: Any) -> dict[str, Any]:
    return rule(provider_config=config)


def config(link: str | None = "n", **blocks: list[str]) -> dict[str, Any]:
    """`a.k` is the parent of `b.k`; `blocks` is the `namespaces` block."""
    ends = {
        "parent": {"table": "a", "columns": ["k"]},
        "children": [{"table": "b", "columns": ["k"]}],
    }
    return {
        "relationships": [{**ends, "namespace": link}],
        "namespaces": {name: {"declared_by": columns} for name, columns in blocks.items()},
    }


def same(child: dict[str, Any], parent: dict[str, Any], cfg: dict[str, Any] | None = None) -> bool:
    return same_rule(("b", child), ("a", parent), Namespaces(cfg or config()))


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (BARE, rule(provider_config={}, provider=None, deterministic=False, coherent_with=[])),
        (options(a=1, b=[{"c": 2.0}]), options(b=[{"c": 2.0}], a=1)),
        (rule(vault=True, dtype="string", logical_type="text"), BARE),
        (MAIL, dict(MAIL)),
    ],
)
def test_the_same_rule(one: dict[str, Any], other: dict[str, Any]) -> None:
    assert same(one, other) and same(other, one)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (BARE, rule(strategy="redact")),
        (options(truncate=8), BARE),
        (options(truncate=None), BARE),
        (options(a=True), options(a=1)),
        (options(a=1), options(a=1.0)),
        (options(a=[1]), options(a=[True])),
        (options(a=[1, 2]), options(a=[1])),
        (options(a={"b": 1}), options(a={"b": True})),
        (rule(provider="uuid"), BARE),
        (rule(deterministic=True), BARE),
        (rule(cardinality_mode="reuse"), BARE),
        (rule(scale=2.0), BARE),
        (rule(pool_size=10_000), BARE),
        (rule(allow_collisions=True), BARE),
        (rule(backend_type="pool"), BARE),
        (rule(backend_version="1"), BARE),
        (rule(coherent_with=["x"]), BARE),
        (rule(namespace="m"), rule(namespace="n")),
    ],
)
def test_another_rule(one: dict[str, Any], other: dict[str, Any]) -> None:
    assert not same(one, other) and not same(other, one)


def test_only_strategy_and_options_count_as_options() -> None:
    assert same_options(rule(namespace="m", provider="uuid"), BARE)
    assert not same_options(options(a=True), options(a=1))


def test_a_child_that_claims_no_namespace_has_its_parents() -> None:
    assert same(BARE, rule(namespace="m"))
    assert same(rule(namespace="n"), BARE)  # the relationship gives the parent `n`
    assert not same(rule(namespace="m"), BARE)
    assert not same(rule(namespace="m"), BARE, config(link=None))


def test_the_namespaces_block_is_a_claim() -> None:
    two = config(None, one=["a.k"], two=["b.k"])
    assert not same(MAIL, MAIL, two)
    assert same(MAIL, MAIL, config(None, one=["a.k", "b.k"]))
    assert same(MAIL, MAIL, config(None, one=["a.k"]))
    assert not same(MAIL, MAIL, config(None, two=["b.k"]))
    # A hash column masks under what it writes, whatever the block says.
    assert same(rule(namespace="x"), rule(namespace="x"), two)


def test_a_key_of_several_columns_binds_each_column_of_a_group_only() -> None:
    claim = {**MAIL, "namespace": "one"}
    parent, both = config(None, one=["a.j__k"]), config(None, one=["a.j__k"], two=["b.k__j"])
    assert not same(claim, MAIL, parent)
    assert same(MAIL, MAIL, both)
    group = [{"name": "j"}, {"name": "k", "coherent_with": ["j"]}]
    tables = [{"name": name, "columns": group} for name in ("a", "b")]
    assert same(claim, MAIL, {**parent, "tables": tables})
    assert not same(MAIL, MAIL, {**both, "tables": tables})
    wider = [{"name": "a", "columns": [{"name": "k", "coherent_with": ["j", "x"]}]}]
    assert not same(claim, MAIL, {**parent, "tables": wider})


def test_a_namespace_the_engine_filled_in_is_not_a_claim() -> None:
    filled = {**MAIL, "namespace": default_namespace("b", MAIL)}
    written = {**MAIL, "namespace": "n"}
    assert same(filled, written) and same(written, filled) and same(filled, filled)
    assert not same({**MAIL, "namespace": "m"}, filled)
    assert not same(filled, filled, config(None, one=["a.k"], two=["b.k"]))
