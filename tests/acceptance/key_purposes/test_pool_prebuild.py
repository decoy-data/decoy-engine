"""A pool that a route builds ahead of the draw is built under the root the draw uses."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.determinism import strategy_root
from decoy_engine.generation.pool import PoolBuilder, _identity
from tests.acceptance.key_purposes._cases import CASES
from tests.acceptance.key_purposes._run import MASK_ROOT, ROUTE_KWARGS, run


@pytest.mark.xfail(strict=True, reason="faker derives on the mask root")
@pytest.mark.parametrize("route", ["chunked", "chunked native", "out_of_core"])
def test_a_pool_built_ahead_is_the_pool_the_draw_uses(
    route: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    faker_root = strategy_root(MASK_ROOT, "faker")
    assert faker_root != MASK_ROOT
    if route == "chunked native":
        pytest.importorskip("decoy_engine_native")
    keys: set[bytes] = set()
    builds: list[str] = []
    real_seed, real_build = _identity._build_seed, PoolBuilder.build

    def seed(key_box: Any, job_box: Any, deterministic: bool) -> bytes:
        keys.add(key_box.open()[0])
        return real_seed(key_box, job_box, deterministic)

    def build(self: PoolBuilder, *args: Any, **kwargs: Any) -> Any:
        builds.append(kwargs.get("provider", args[0] if args else None))
        return real_build(self, *args, **kwargs)

    monkeypatch.setattr(_identity, "_build_seed", seed)
    monkeypatch.setattr(PoolBuilder, "build", build)
    run(tmp_path, CASES["faker"].tables, **ROUTE_KWARGS[route.split()[0]])
    assert keys == {faker_root}
    assert builds == ["person_first_name"]
