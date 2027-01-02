"""A number column fitted with `exact_values` puts real source numbers out, so it needs
`allow_real_categories: true` like a text label does; a quantile grid does not. One owner decides
for both kinds, and the helper for a fit summary reports by the same answer. All values are made up.
"""

from __future__ import annotations

import json
from datetime import date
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


# --- one reading of `stats`, the distribution generator, the summary and the hint ---


def test_validation_and_sampling_read_the_same_stats() -> None:
    from types import MappingProxyType

    snap = _exact()
    entry = snap["columns"]["x"]
    entry["stats"] = MappingProxyType(entry["stats"])
    with pytest.raises(StatisticalSpecError) as refused:
        load_spec(_cfg(), snapshot=snap)
    assert refused.value.code == CODE
    spec = load_spec(_cfg(allow_real_categories=True), snapshot=snap)
    assert type(spec.stats) is dict and spec.stats["exact_values"] is not None


def test_missing_or_null_stats_means_empty() -> None:
    snap = _exact()
    snap["columns"]["x"]["stats"] = None
    assert load_spec(_cfg(allow_real_categories=True), snapshot=snap).stats == {}


@pytest.mark.parametrize("shape", ["pairs", "text"])
def test_stats_that_is_not_an_object_is_refused_without_a_value(shape: str) -> None:
    snap = _exact()
    entry = snap["columns"]["x"]
    entry["stats"] = list(entry["stats"].items()) if shape == "pairs" else "secret-4.99"
    with pytest.raises(StatisticalSpecError) as refused:
        load_spec(_cfg(allow_real_categories=True), snapshot=snap)
    assert refused.value.code == "statistical_snapshot_schema_mismatch"
    assert "4.99" not in str(refused.value) and "secret" not in str(refused.value)


def _distribution(entry: dict[str, Any], **extra: Any) -> pd.Series:
    from decoy_engine.generators.columns import ColumnGenerator

    col = {"name": "x", "type": "distribution", "snapshot": entry, **extra}
    return ColumnGenerator(seed=42).generate_column(50, col, "t", {})


@pytest.mark.parametrize("layout", ["nested", "flat", "mixed"])
def test_the_distribution_generator_asks_for_the_same_consent(layout: str) -> None:
    entry = fit(pd.DataFrame({"x": [4.99] * 400}), cell_format=False)["columns"]["x"]
    assert entry["stats"]["exact_values"] is not None
    if layout == "flat":
        entry = {"kind": "numeric", **entry["stats"]}
    if layout == "mixed":  # the flat block holds the numbers, the nested one says null
        entry = {"kind": "numeric", **entry["stats"], "stats": {"exact_values": None}}
    with pytest.raises(StatisticalSpecError) as refused:
        _distribution(entry)
    assert refused.value.code == CODE
    assert set(_distribution(entry, allow_real_categories=True)) == {4.99}


def test_the_distribution_generator_keeps_a_histogram_only_snapshot() -> None:
    entry = {
        "kind": "numeric",
        "stats": {"bin_edges": [0.0, 1.0, 2.0], "bin_counts": [5, 5]},
    }
    assert len(_distribution(entry)) == 50
    flat = {"kind": "numeric", **entry["stats"]}
    assert len(_distribution(flat)) == 50


def test_the_summary_lists_observed_sentinel_dates_in_snapshot_order() -> None:
    frame = pd.DataFrame(
        {
            "tier": ["gold", "silver"] * 100,
            "city": ["a", "b"] * 100,
            "end": pd.Series([date(2020, 1, 1)] * 100 + [date(9999, 12, 31)] * 100, dtype=object),
            "n": np.random.default_rng(1).lognormal(3.0, 1.0, 200),
        }
    )
    from decoy_engine.profiling import distribution_snapshot_document

    snap = json.loads(
        json.dumps(
            distribution_snapshot_document(
                frame,
                include_values=True,
                joint_columns=[("tier", "city")],
                preserve_values_by_column={"end": ["9999-12-31"]},
            )
        )
    )
    assert snap["columns"]["end"]["stats"]["sentinels"]
    kept = snapshot_kept_value_columns(snap)
    assert kept == tuple(c for c in snap["columns"] if c in kept)
    assert "end" in kept and "n" not in kept


def test_a_bare_string_for_dp_verified_is_one_whole_name() -> None:
    snap = _exact()
    col = snap["columns"]["x"]
    snap["columns"]["x_total"] = json.loads(json.dumps(col))
    for name in ("x", "x_total"):
        snap["columns"][name]["carrier"] = "number"
    assert snapshot_kept_value_columns(snap, dp_verified="x_total") == ("x",)
    assert snapshot_kept_value_columns(snap, dp_verified={"x_total"}) == ("x",)
    assert snapshot_kept_value_columns(snap, dp_verified={"x", "x_total"}) == ()


def test_the_summary_and_the_compiler_share_one_carrier_list() -> None:
    snap = _exact()
    snap["columns"]["x"]["carrier"] = "vector"
    assert snapshot_kept_value_columns(snap, dp_verified={"x"}) == ("x",)


def test_the_refusal_hint_is_a_way_out_on_a_plain_fit() -> None:
    from decoy_engine.profiling import distribution_snapshot_document

    doc = json.loads(json.dumps(distribution_snapshot_document(_levels())))
    assert doc["columns"]["x"]["stats"]["exact_values"] is not None  # a plain fit keeps them
    assert snapshot_kept_value_columns(doc) == ("x",)
    with pytest.raises(StatisticalSpecError) as refused:
        load_spec(_cfg(), snapshot=doc)
    hint = str(refused.value)
    assert "allow_real_categories: true" in hint and "--include-values" not in hint
    # Doing what the text says gives a working column.
    assert load_spec(_cfg(allow_real_categories=True), snapshot=doc).kind == "numeric"
    assert "another generator type" in hint
