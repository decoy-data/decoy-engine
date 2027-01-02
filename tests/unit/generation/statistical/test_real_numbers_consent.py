"""A number column fitted with `exact_values` puts real source numbers out, so it needs
`allow_real_categories: true` like a text label does; a quantile grid does not. One owner decides
for both kinds, and the helper for a fit summary reports by the same answer. All values are made up.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine import run_config_only_checks
from decoy_engine.generation.statistical import (
    StatisticalSpecError,
    load_spec,
    snapshot_kept_value_columns,
)
from decoy_engine.generation.statistical._real_values import puts_real_values_out
from decoy_engine.plan import PlanCompileError
from decoy_engine.quality.snapshot import compute_distribution_snapshot
from tests.unit.generation.statistical._cf_support import fit

CODE = "statistical_real_numbers_not_allowed"


def _levels() -> pd.DataFrame:
    """Four price levels, each held by far more than K rows: the fit keeps them as exact values."""
    rng = np.random.default_rng(503)
    return pd.DataFrame({"x": rng.choice([4.99, 9.99, 19.99, 49.99], size=20_000)})


def _continuous() -> pd.DataFrame:
    return pd.DataFrame({"x": np.random.default_rng(502).lognormal(3.0, 1.2, 20_000)})


def _cfg(**extra: Any) -> dict[str, Any]:
    return {"name": "x", "type": "statistical", **extra}


def _exact() -> dict[str, Any]:
    snap = fit(_levels(), cell_format=False)
    assert snap["columns"]["x"]["stats"]["exact_values"] is not None
    return snap


def test_exact_numbers_need_the_opt_in() -> None:
    with pytest.raises(StatisticalSpecError) as refused:
        load_spec(_cfg(), snapshot=_exact())
    assert refused.value.code == CODE
    assert load_spec(_cfg(allow_real_categories=True), snapshot=_exact()).kind == "numeric"


def test_a_quantile_grid_needs_no_opt_in() -> None:
    snap = fit(_continuous(), cell_format=False)
    assert snap["columns"]["x"]["stats"]["quantile_grid"] is not None
    assert load_spec(_cfg(), snapshot=snap).kind == "numeric"


def test_a_dp_release_that_ignores_exact_values_needs_no_opt_in() -> None:
    """The DP path reads its carrier, never the block: shown by the sampler, not by a key."""
    snap = _exact()
    snap["dp"] = {"schema": "dps-marginal/v3", "epsilon_total": 1.0, "delta_total": 1e-6}
    snap["columns"]["x"]["carrier"] = "number"
    spec = load_spec(_cfg(), snapshot=snap, dp_verified=True)
    assert spec.carrier == "number"
    # Not verified, the same file is a plain snapshot and the block is real data.
    with pytest.raises(StatisticalSpecError) as refused:
        load_spec(_cfg(), snapshot=snap, dp_verified=False)
    assert refused.value.code == CODE


def test_the_owner_answers_for_both_kinds() -> None:
    labels = {"top_values": [{"value": "a", "count": 9}]}
    assert puts_real_values_out("categorical", labels, dp_verified=False, carrier=None) == "labels"
    assert puts_real_values_out("categorical", labels, dp_verified=True, carrier="text") is None
    numbers = {"exact_values": {"values": [1.0], "counts": [9], "dropped_count": 0}}
    assert puts_real_values_out("numeric", numbers, dp_verified=False, carrier=None) == "numbers"
    assert puts_real_values_out("numeric", numbers, dp_verified=True, carrier="number") is None
    assert (
        puts_real_values_out("numeric", {"exact_values": None}, dp_verified=False, carrier=None)
        is None
    )
    assert puts_real_values_out("datetime", {}, dp_verified=False, carrier=None) is None


def test_validate_shows_the_refusal(tmp_path: Path) -> None:
    path = tmp_path / "snapshot.json"
    path.write_text(json.dumps(_exact()), encoding="utf-8")
    config = {
        "global_settings": {"seed": 1},
        "tables": [
            {
                "name": "t",
                "row_count": 5,
                "generate_columns": [
                    {"name": "x", "type": "statistical", "snapshot_file": str(path)}
                ],
            }
        ],
    }
    with pytest.raises(PlanCompileError) as refused:
        run_config_only_checks(config)
    assert refused.value.code == CODE
    config["tables"][0]["generate_columns"][0]["allow_real_categories"] = True
    run_config_only_checks(config)


def test_the_helper_names_the_columns_that_keep_real_values() -> None:
    rng = np.random.default_rng(7)
    df = pd.DataFrame(
        {
            "price": rng.choice([4.99, 9.99, 19.99], size=5_000),
            "amount": rng.lognormal(3.0, 1.0, 5_000),
            "tier": rng.choice(["gold", "silver"], size=5_000),
            "city": rng.choice(["a", "b"], size=5_000),
        }
    )
    snap = json.loads(
        json.dumps(compute_distribution_snapshot(df, joint_columns=[("tier", "city")]))
    )
    assert snapshot_kept_value_columns(snap) == ("price", "tier", "city")
    # A redacted fit left neither labels nor numbers, so nothing is kept.
    snap["columns"]["price"]["stats"]["exact_values"] = None
    snap["columns"]["tier"]["stats"]["top_values"] = []
    snap["columns"]["city"]["stats"]["top_values"] = []
    for joint in snap["joints"]:
        joint["cells"] = []
    assert snapshot_kept_value_columns(snap) == ()
    # A `dp` block that stands in the file never leaves a column out; only the compiler's verdict
    # (the names passed) and a recorded carrier do.
    dp = _exact()
    dp["dp"] = {"schema": "dps-marginal/v3"}
    dp["columns"]["x"]["carrier"] = "number"
    assert snapshot_kept_value_columns(dp) == ("x",)
    assert snapshot_kept_value_columns(dp, dp_verified={"x"}) == ()
    del dp["columns"]["x"]["carrier"]
    assert snapshot_kept_value_columns(dp, dp_verified={"x"}) == ("x",)
