"""GEO-KEEP K3/K4: the keep check reads a composite group through the one column-access resolver."""

from __future__ import annotations

import pytest

from decoy_engine.plan.checks import _composite_keep
from decoy_engine.plan.column_access import composite_group

ENTRIES = {
    "city": {"name": "city", "provider": "composite_city_state_zip", "coherent_with": ["zip"]},
    "zip": {"name": "zip", "provider": "composite_city_state_zip", "coherent_with": ["city"]},
}


def test_the_groups_are_the_resolvers_groups() -> None:
    assert set(_composite_keep._groups(ENTRIES)) == {composite_group(ENTRIES["city"])}
    assert composite_group(ENTRIES["city"]) == ("city", "zip")


def test_the_check_asks_the_shared_resolver(monkeypatch: pytest.MonkeyPatch) -> None:
    """A group built here by hand would not follow the resolver: the stub shows who answers."""
    seen: list[str] = []

    def stub(entry: object) -> tuple[str, ...]:
        seen.append(str(entry["name"]))  # type: ignore[index]
        return ("a", "b")

    monkeypatch.setattr(_composite_keep, "composite_group", stub)
    assert set(_composite_keep._groups(ENTRIES)) == {("a", "b")}
    assert seen == ["city", "zip"]
