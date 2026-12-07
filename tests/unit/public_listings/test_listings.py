"""BD-E4: public name listings for mask strategies, checksum schemes and validators.

Each accessor returns the names of its registry, sorted, so a caller (the CLI `list` commands)
no longer reaches into a private registry. The compatibility contract records the three names
as additive.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
CONTRACT = (ROOT / "docs" / "compatibility-contract.md").read_text(encoding="utf-8")


def test_list_mask_strategies_matches_registry() -> None:
    from decoy_engine.execution import list_mask_strategies
    from decoy_engine.execution._strategies import SCALAR_HANDLERS

    names = list_mask_strategies()
    assert names == sorted(SCALAR_HANDLERS)
    assert names


def test_list_schemes_matches_registry() -> None:
    from decoy_engine import checksums

    names = checksums.list_schemes()
    assert names == sorted(checksums._VALIDATORS)
    assert names == checksums.recognized_schemes()


def test_list_validators_matches_registry() -> None:
    from decoy_engine.validators import _registry, list_validators

    names = list_validators()
    assert names == sorted(_registry._REGISTRY)
    assert names


def test_listings_return_fresh_lists() -> None:
    from decoy_engine import checksums
    from decoy_engine.execution import list_mask_strategies
    from decoy_engine.validators import list_validators

    for fn in (list_mask_strategies, checksums.list_schemes, list_validators):
        first = fn()
        first.append("zzz")
        assert "zzz" not in fn()


@pytest.mark.parametrize("name", ["list_mask_strategies", "list_schemes", "list_validators"])
def test_contract_lists_the_name_as_additive(name: str) -> None:
    assert f".{name}() -> list[str]`" in CONTRACT


def test_names_are_in_package_all() -> None:
    import decoy_engine.execution as execution
    import decoy_engine.validators as validators

    assert "list_mask_strategies" in execution.__all__
    assert "list_validators" in validators.__all__


def test_describe_mask_strategies_has_class_module_summary() -> None:
    from decoy_engine.execution import (
        MaskStrategyListing,
        describe_mask_strategies,
        list_mask_strategies,
    )
    from decoy_engine.execution._strategies import SCALAR_HANDLERS

    rows = describe_mask_strategies()
    assert [r.name for r in rows] == list_mask_strategies()
    for r in rows:
        assert isinstance(r, MaskStrategyListing)
        cls = type(SCALAR_HANDLERS[r.name])
        assert (r.class_name, r.module) == (cls.__name__, cls.__module__)
        doc = (cls.__doc__ or "").strip()
        assert r.summary == (doc.splitlines()[0].strip() if doc else "")
    with pytest.raises(Exception):
        rows[0].name = "x"  # type: ignore[misc]


def test_strategy_catalog_lacks_those_fields() -> None:
    from decoy_engine.execution import StrategyInfo

    assert not {"class_name", "module", "summary"} & set(StrategyInfo.__dataclass_fields__)
