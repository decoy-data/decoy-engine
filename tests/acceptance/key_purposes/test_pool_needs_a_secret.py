"""A keyed column without a secret stops every route that builds a pool ahead of the draw."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution.physical._shadow_context import ShadowContext
from decoy_engine.generation.pool import PoolBuilder
from decoy_engine.keyprovider import KeyedStrategyRequiresSecret
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from tests.acceptance.key_purposes._cases import CASES
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, build_config, run

pytestmark = pytest.mark.no_default_secret


def _no_pool_is_built(monkeypatch: pytest.MonkeyPatch) -> None:
    def build(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a pool was built for a keyed column with no secret")

    monkeypatch.setattr(PoolBuilder, "build", build)


def check_the_route_refuses(route: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _no_pool_is_built(monkeypatch)
    with pytest.raises(KeyedStrategyRequiresSecret):
        run(tmp_path, CASES["faker"].tables, key_provider=None, **ROUTE_KWARGS[route])
    assert not list(tmp_path.glob("*.out.parquet"))


@pytest.mark.parametrize("route", ["chunked", "out_of_core"])
def test_the_route_refuses_before_a_pool_or_an_output(
    route: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    check_the_route_refuses(route, monkeypatch, tmp_path)


def test_the_physical_shadow_context_refuses_before_a_pool(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _no_pool_is_built(monkeypatch)
    config = build_config(tmp_path, CASES["faker"].tables)
    plan = compile_plan(
        config,
        profile_source(config, seed=7),
        decoy_engine_version="key-purposes",
        sources=NO_SOURCES,
    )
    with pytest.raises(KeyedStrategyRequiresSecret):
        ShadowContext.from_key_provider(plan=plan, key_provider=None)
