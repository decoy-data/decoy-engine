"""`same_rule` compares what two entries do, not how they are written."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.contracts.value_keyed import default_namespace
from decoy_engine.plan.checks._same_rule import same_rule


def rule(strategy: str, options: dict[str, Any] | None = None, **fields: Any) -> dict[str, Any]:
    return {"name": "k", "strategy": strategy, "provider_config": options or {}, **fields}


def same(child: dict[str, Any], parent: dict[str, Any], link: str | None = "n") -> bool:
    return same_rule(("b", child), ("a", parent), link=link)


def bundle(*columns: str) -> dict[str, Any]:
    """A `composite_custom` member. Its roles are the providers, whatever the columns are named."""
    roles = zip(columns, ("person_first_name", "person_last_name"), strict=False)
    options = {"bundle": [{"column": c, "provider": p} for c, p in roles]}
    return rule("faker", options, provider="composite_custom", coherent_with=list(columns))


FPE = {"charset": "digits"}
MAIL = {"provider": "person_email"}


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (rule("hash"), {"name": "k", "strategy": "hash"}),
        (rule("hash", {"truncate": None}), rule("hash")),
        (rule("hash", deterministic=True), rule("hash", deterministic=False)),
        (rule("hash", vault=True, dtype="string"), rule("hash")),
        (rule("fpe", FPE), rule("fpe", {"charset": "0123456789", "preserve_separators": True})),
        (rule("redact"), rule("redact", {"redact_with": "REDACTED"})),
        (rule("truncate", {"length": 3}), rule("truncate", {"length": 3, "keep": "head"})),
        (
            rule("truncate", {"length": 3, "from_end": True}),
            rule("truncate", {"length": 3, "keep": "tail"}),
        ),
        (
            rule("date_shift", {"jitter_days": 9}),
            rule("date_shift", {"min_days": -9, "max_days": 9}),
        ),
        (rule("date_shift"), rule("date_shift", {"min_days": 365, "max_days": -365})),
        (rule("faker", **MAIL), rule("faker", {"pool_size": 10_000}, **MAIL)),
        (rule("faker", **MAIL), rule("faker", pool_size=10_000, cardinality_mode="reuse", **MAIL)),
        (rule("faker", allow_collisions=True, **MAIL), rule("faker", **MAIL)),
        (rule("shuffle", deterministic=True), rule("shuffle", deterministic="yes")),
        # The parent key alone may list these dates, and the child inherits them.
        (rule("date_shift"), rule("date_shift", {"preserve_values": ["9999-12-31"]})),
        (bundle("a", "b"), bundle("x", "y")),
    ],
)
def test_the_same_rule_in_other_words(one: dict[str, Any], other: dict[str, Any]) -> None:
    assert same(one, other) and same(other, one)


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (rule("hash"), rule("redact")),
        (rule("hash", {"truncate": 8}), rule("hash")),
        (rule("fpe", FPE), rule("fpe", {"charset": "alphanumeric"})),
        (rule("fpe", {**FPE, "fpe_join_group": "g"}), rule("fpe", FPE)),
        (rule("redact", {"redact_with": None}), rule("redact")),
        (rule("truncate", {"length": 3, "keep": "tail"}), rule("truncate", {"length": 3})),
        (rule("date_shift", {"jitter_days": 9}), rule("date_shift")),
        (rule("date_shift", {"date_format": "%Y"}), rule("date_shift")),
        (rule("text_redact", {"label_token": True}), rule("text_redact")),
        (rule("faker", **MAIL), rule("faker", provider="person_full_name")),
        (rule("faker", pool_size=50, **MAIL), rule("faker", **MAIL)),
        (rule("faker", cardinality_mode="unique", **MAIL), rule("faker", **MAIL)),
        (
            rule("faker", cardinality_mode="scale_source_cardinality", scale=3.0, **MAIL),
            rule("faker", cardinality_mode="scale_source_cardinality", scale=2.0, **MAIL),
        ),
        (rule("hash", provider="composite_name_email"), rule("hash")),
        (rule("shuffle", deterministic=True), rule("shuffle")),
        (bundle("a", "b"), bundle("a")),
        (rule("hash", namespace="m"), rule("hash", namespace="n")),
    ],
)
def test_another_rule(one: dict[str, Any], other: dict[str, Any]) -> None:
    assert not same(one, other) and not same(other, one)


def test_a_namespace_counts_when_both_sides_have_one() -> None:
    assert same(rule("hash"), rule("hash", namespace="m"))
    # The parent key that writes none has the namespace of the relationship.
    assert same(rule("hash", namespace="n"), rule("hash"))
    assert not same(rule("hash", namespace="m"), rule("hash"))
    assert same(rule("hash", namespace="m"), rule("hash"), link=None)
    assert same(rule("redact", namespace="m"), rule("redact", namespace="n"))


def test_a_namespace_the_engine_filled_in_is_not_a_written_one() -> None:
    filled = rule("faker", deterministic=True, **MAIL)
    filled["namespace"] = default_namespace("b", filled)
    assert same(filled, rule("faker", namespace="n", **MAIL))
    assert same(rule("faker", namespace="n", **MAIL), filled)
    assert not same(rule("faker", namespace="m", **MAIL), filled)
