"""Every mask strategy has a native operator or a named reason it has none (E10).

A strategy with no native operator declines under a code that names its family
(`KERNEL_LESS_FAMILY`), or under `no_native_operator` while a later row builds its kernel.
`NO_NATIVE_OPERATOR` is that second list: it is registered in `scripts/dev/sentry_registry.toml`
and may only shrink. A strategy that gains an operator turns this red until it leaves the list,
so a stale entry cannot linger and a new strategy cannot ship without a decline name.
"""

from __future__ import annotations

import pytest

from decoy_engine.execution._chunked_fk_vocab import CHUNK_SAFE_STRATEGIES
from decoy_engine.execution._operator_registry import NATIVE_OPERATORS
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.execution.native._capabilities import capabilities_for
from decoy_engine.execution.native._route_decline_codes import (
    KERNEL_LESS_FAMILY,
    RouteDeclineCode,
    column_decline_code,
)

# strategy -> why it has no native operator yet. Each is a candidate for a later row, not a
# named exception; the row that builds the operator removes its entry.
NO_NATIVE_OPERATOR: dict[str, str] = {
    "code_set": "CODE-SET-NATIVE has not routed it",
    "windowed_date": "no native operator is planned yet",
}

_WHOLE_OR_EXPRESSION = {
    RouteDeclineCode.KERNEL_LESS_WHOLE_COLUMN,
    RouteDeclineCode.KERNEL_LESS_EXPRESSION,
}


def _mask_strategies() -> frozenset[str]:
    return frozenset(SCALAR_HANDLERS)


def test_every_mask_strategy_has_an_operator_or_a_decline_name() -> None:
    covered = set(NATIVE_OPERATORS) | set(KERNEL_LESS_FAMILY) | set(NO_NATIVE_OPERATOR)
    assert _mask_strategies() - covered == set(), "a strategy has no decline name"


def test_no_entry_names_a_strategy_that_does_not_exist() -> None:
    known = _mask_strategies()
    assert set(KERNEL_LESS_FAMILY) <= known
    assert set(NO_NATIVE_OPERATOR) <= known


def test_the_three_lists_are_disjoint() -> None:
    assert set(NATIVE_OPERATORS) & set(KERNEL_LESS_FAMILY) == set()
    assert set(NATIVE_OPERATORS) & set(NO_NATIVE_OPERATOR) == set()
    assert set(KERNEL_LESS_FAMILY) & set(NO_NATIVE_OPERATOR) == set()


def test_every_global_mask_strategy_is_a_whole_column_or_expression_family() -> None:
    for strategy in sorted(_mask_strategies()):
        if capabilities_for(strategy).is_global:
            assert KERNEL_LESS_FAMILY.get(strategy) in _WHOLE_OR_EXPRESSION, strategy


def test_no_chunk_safe_strategy_is_a_whole_column_family() -> None:
    for strategy in sorted(CHUNK_SAFE_STRATEGIES):
        assert KERNEL_LESS_FAMILY.get(strategy) is not RouteDeclineCode.KERNEL_LESS_WHOLE_COLUMN


def test_family_values_are_family_members() -> None:
    allowed = {
        RouteDeclineCode.KERNEL_LESS_WHOLE_COLUMN,
        RouteDeclineCode.KERNEL_LESS_EXPRESSION,
        RouteDeclineCode.KERNEL_LESS_MULTI_COLUMN,
        RouteDeclineCode.KERNEL_LESS_VAULT,
        RouteDeclineCode.KERNEL_LESS_PER_ROW_TEXT,
    }
    assert set(KERNEL_LESS_FAMILY.values()) <= allowed


@pytest.mark.parametrize(
    ("strategy", "code"),
    [
        ("shuffle", RouteDeclineCode.KERNEL_LESS_WHOLE_COLUMN),
        ("formula", RouteDeclineCode.KERNEL_LESS_EXPRESSION),
        ("nested", RouteDeclineCode.KERNEL_LESS_MULTI_COLUMN),
        ("tokenize", RouteDeclineCode.KERNEL_LESS_VAULT),
        ("ip_prefix", RouteDeclineCode.KERNEL_LESS_PER_ROW_TEXT),
        ("<composite>", RouteDeclineCode.KERNEL_LESS_PER_ROW_FAKER),
        ("windowed_date", RouteDeclineCode.NO_NATIVE_OPERATOR),
        ("bucketize", RouteDeclineCode.NO_NATIVE_OPERATOR),
    ],
)
def test_column_decline_code(strategy: str, code: RouteDeclineCode) -> None:
    assert column_decline_code(strategy) is code


@pytest.mark.parametrize(
    ("provider_class", "code"),
    [
        ("python_only", RouteDeclineCode.KERNEL_LESS_PER_ROW_FAKER),
        ("reject_large", RouteDeclineCode.KERNEL_LESS_PER_ROW_FAKER),
        ("pool_native", RouteDeclineCode.FAKER_PROVIDER_NOT_NATIVE),
        ("computed_native", RouteDeclineCode.FAKER_PROVIDER_NOT_NATIVE),
    ],
)
def test_faker_code_reads_the_provider_class(provider_class: str, code: RouteDeclineCode) -> None:
    assert column_decline_code("faker", provider_class=provider_class) is code
