"""A position-keyed `categorical` draws under the `categorical` root; a position-keyed faker
draws from the job seed, so the mask key does not reach it (compatibility contract 3.3).

Validating a config stamps every `categorical` rule keyed, so the position draw is reached by a
config passed as a plain mapping."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine.determinism import derive_positional_indices, strategy_root
from decoy_engine.execution import run_pipeline
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import MASK_ROOT, ROUTE_KWARGS, build_config, with_an_edge
from tests.unit.execution.test_faker_positional_nondet import (
    KAT_DEFAULT,
    MASK,
    _ctx,
    _pool,
    _run,
    _seed,
)

NAMESPACE = "probe/categorical"
CATEGORIES = ["x", "y", "z"]
ROWS = 12
VECTOR = ["x", "x", "y", "x", "y", "y", "z", "y", "x", "z", "x", "z"]


@pytest.mark.parametrize("route", ["default", "full_frame", "sequential", "chunked"])
def test_a_position_keyed_categorical_draws_under_its_own_root(route: str, tmp_path: Path) -> None:
    column = {
        "name": "c",
        "strategy": "categorical",
        "namespace": NAMESPACE,
        "deterministic": False,
        "provider_config": {"categories": CATEGORIES},
    }
    table = pa.table({"c": [f"v{i}" for i in range(ROWS)]})
    tables, kwargs = {"t": (table, [column])}, dict(ROUTE_KWARGS.get(route, {}))
    with_an_edge(tables, kwargs)
    extra = {key: kwargs.pop(key) for key in ("relationships", "namespaces") if key in kwargs}
    out = run_pipeline(
        build_config(tmp_path, tables, **extra),
        sources={name: source for name, (source, _) in tables.items()},
        engine_version="key-purposes",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **kwargs,
    )
    picks = derive_positional_indices(
        strategy_root(MASK_ROOT, "categorical"),
        NAMESPACE,
        site="mask.categorical_nondeterministic",
        positions=np.arange(ROWS, dtype=np.uint64),
        pool_size=len(CATEGORIES),
    )
    got = out.outputs["t"].column("c").to_pylist()
    assert got == [CATEGORIES[i] for i in picks]
    assert got == VECTOR


def test_the_mask_key_does_not_move_a_position_keyed_faker() -> None:
    pool = _pool(_seed())
    expected = [pool.values[i] for i in KAT_DEFAULT]
    for key in (MASK, strategy_root(MASK_ROOT, "faker")):
        assert _run(["x"] * ROWS, ctx=_ctx(mask_key=key)) == expected
