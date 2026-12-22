"""NO-OWN-VALUE S2-cover: the two leak checks still bite, and the unkeyed draw is unchanged.

AT-N13 and AT-N18 guard the checks the rule relies on (the post-validation scan and the
`leak_check` validator): they must pass a correct run and fail a run that writes nothing or that
restores source values later. AT-N16 guards `PoolSampler.sample(deterministic=False)`, which the
rule does not touch.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.determinism import seed_bytes_to_int
from decoy_engine.errors import ValidatorFailedError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.generation.pool import CardinalityMode, PoolSampler
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.no_own_value._cases import COLUMN, TABLE, real_pool

ELEMENTS = ["alpha", "bravo", "charlie", "delta", "echo"]
ROWS = 200


def _source() -> pa.Table:
    return pa.table({COLUMN: pa.array([ELEMENTS[i % 5] for i in range(ROWS)], pa.string())})


def _run(tmp_path: Path, *, post_validation: bool, validators: bool) -> Any:
    table = _source()
    pq.write_table(table, tmp_path / "t.parquet")
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 3, "post_validation": post_validation},
        "sources": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp_path / "t.parquet")}
        },
        "targets": {
            TABLE: {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
        },
        "tables": [
            {
                "name": TABLE,
                "columns": [
                    {
                        "name": COLUMN,
                        "strategy": "faker",
                        "provider": "random_choice",
                        "deterministic": True,
                        "namespace": "ns",
                        "provider_config": {"elements": ELEMENTS},
                    }
                ],
            }
        ],
    }
    if validators:
        raw["validators"] = [{"name": "leak_check"}]
    return run_pipeline(
        PipelineConfig.model_validate(raw).model_dump(),
        {TABLE: table},
        engine_version="no-own-value-leak-guard",
        key_provider=THROWAWAY_KEY_PROVIDER,
        post_validation=post_validation,
        execution_mode="full_frame",
    )


def _failed_checks(result: Any) -> list[str]:
    return [
        c["code"] if isinstance(c, dict) else c for c in result.quality_metrics["failed_checks"]
    ]


def _writes_nothing(_self: object, df: pd.DataFrame, column: str, _plan: Any, _ctx: Any):
    return df, []


def _restores_five_percent(
    real: Callable[..., Any],
) -> Callable[..., tuple[pd.DataFrame, list[Any]]]:
    def run(self: object, df: pd.DataFrame, column: str, plan: Any, ctx: Any):
        out, warnings = real(self, df.copy(), column, plan, ctx)
        out = out.copy()
        every_twentieth = out.index[::20]
        out.loc[every_twentieth, column] = df.loc[every_twentieth, column]
        return out, warnings

    return run


def test_at_n13_a_correct_run_passes_both_checks(tmp_path: Path) -> None:
    result = _run(tmp_path, post_validation=True, validators=True)
    assert "leakage" not in _failed_checks(result)
    delivered = result.outputs[TABLE].column(COLUMN).to_pylist()
    assert all(
        d in ELEMENTS and d != s
        for d, s in zip(delivered, _source().column(COLUMN).to_pylist(), strict=True)
    )


@pytest.mark.parametrize("fault", ["writes_nothing", "restores_five_percent"])
def test_at_n13_a_faulty_writer_fails_the_scan(
    fault: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = FakerStrategyHandler.run
    patched = _writes_nothing if fault == "writes_nothing" else _restores_five_percent(real)
    monkeypatch.setattr(FakerStrategyHandler, "run", patched)
    result = _run(tmp_path, post_validation=True, validators=False)
    assert "leakage" in _failed_checks(result)


@pytest.mark.parametrize("fault", ["writes_nothing", "restores_five_percent"])
def test_at_n13_a_faulty_writer_fails_the_validator(
    fault: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = FakerStrategyHandler.run
    patched = _writes_nothing if fault == "writes_nothing" else _restores_five_percent(real)
    monkeypatch.setattr(FakerStrategyHandler, "run", patched)
    with pytest.raises(ValidatorFailedError):
        _run(tmp_path, post_validation=False, validators=True)


def test_at_n16_the_unkeyed_pool_draw_is_the_seeded_generator_pick() -> None:
    values = [f"v{i}" for i in range(9)]
    pool = real_pool(values)
    seed = bytes(range(8))
    n = 40
    got = PoolSampler().sample(pool, n, mode=CardinalityMode.REUSE, seed=seed, deterministic=False)
    expected = np.random.default_rng(seed_bytes_to_int(seed)).integers(0, len(values), size=n)
    assert got.tolist() == [values[i] for i in expected]
    again = PoolSampler().sample(
        pool, n, mode=CardinalityMode.REUSE, seed=seed, deterministic=False
    )
    assert again.tolist() == got.tolist()


def test_at_n16_the_unkeyed_draw_ignores_the_source_values() -> None:
    values = [f"v{i}" for i in range(9)]
    pool = real_pool(values)
    seed = bytes(range(8))
    plain = PoolSampler().sample(pool, 12, mode=CardinalityMode.REUSE, seed=seed)
    own = pd.Series(values + values[:3])
    with_source = PoolSampler().sample(
        pool, 12, mode=CardinalityMode.REUSE, seed=seed, source=own.iloc[:12]
    )
    assert with_source.tolist() == plain.tolist()


def test_at_n18_the_delivered_column_is_clear_of_its_source_under_the_product_rule(
    tmp_path: Path,
) -> None:
    from tests.acceptance.no_own_value._cases import own_cells

    result = _run(tmp_path, post_validation=False, validators=False)
    delivered = pd.Series(result.outputs[TABLE].column(COLUMN).to_pylist(), dtype=object)
    source = pd.Series(_source().column(COLUMN).to_pylist(), dtype=object)
    assert own_cells(source, delivered) == 0
