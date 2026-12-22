"""GEO-KEEP: only an admitted address group keeps a role, and one function decides it."""

from __future__ import annotations

import pytest

from decoy_engine.generation.composite import admitted_kept_roles

STRATEGIES = {"state": "passthrough", "note": "passthrough", "city": "faker"}
KEEP = {"keep": ["state"]}


def test_a_composite_group_keeps_its_declared_passthrough_role() -> None:
    assert admitted_kept_roles("composite_city_state_zip", KEEP, STRATEGIES) == ("state",)
    assert admitted_kept_roles("composite_address", list(KEEP.items()), STRATEGIES) == ("state",)


@pytest.mark.parametrize(
    ("provider", "config", "strategies"),
    [
        ("first_name", KEEP, STRATEGIES),  # not a composite provider
        (None, KEEP, STRATEGIES),
        ("composite_city_state_zip", {"keep": ["note"]}, STRATEGIES),  # a role it cannot keep
        ("composite_city_state_zip", {"keep": ["city"]}, STRATEGIES),
        ("composite_city_state_zip", KEEP, {**STRATEGIES, "state": "faker"}),  # not passthrough
        ("composite_city_state_zip", KEEP, {"city": "faker"}),  # no such column
        ("composite_city_state_zip", {}, STRATEGIES),
    ],
)
def test_anything_else_keeps_nothing(
    provider: str | None, config: dict[str, object], strategies: dict[str, str]
) -> None:
    assert admitted_kept_roles(provider, config, strategies) == ()
