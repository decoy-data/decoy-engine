"""DATE-RANGE-SENTINEL S7 review round 2: two gaps found by the second code gate."""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.generation._window_admission import (
    GenerationAdmissionError,
    classify_window_table,
)
from decoy_engine.generation.statistical import StatisticalSpecError, load_spec, sample_column
from decoy_engine.generators.columns import ColumnGenerator
from decoy_engine.profiling._snapshot_values import distribution_snapshot_document

ROWS = 400


def _zoned_doc() -> dict[str, Any]:
    stamps = pd.Series(pd.to_datetime(["2020-01-02 00:30"] * 5)).dt.tz_localize("Asia/Tokyo")
    frame = pd.DataFrame({"end": stamps})
    return distribution_snapshot_document(
        frame, include_values=True, preserve_values_by_column={"end": ["2020-01-01"]}
    )


def _cfg(doc: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "name": "end",
        "type": "distribution",
        "snapshot_document": doc,
        "source_column": "end",
        "preserve_values": ["2020-01-01"],
        **extra,
    }


def test_r2_a_zero_count_declared_day_that_holds_every_ordinary_row_is_refused_coded() -> None:
    doc = _zoned_doc()
    spec = load_spec(
        {"name": "end", "type": "statistical", "preserve_values": ["2020-01-01"]}, snapshot=doc
    )
    with pytest.raises(StatisticalSpecError) as caught:
        sample_column(spec, 20, col_seed=1)
    assert caught.value.code == reasons.plan.GENERATION_UNBOUNDED_COLUMN
    with pytest.raises(StatisticalSpecError) as dist:
        ColumnGenerator(seed=3).generate_column(20, _cfg(doc), "t", {})
    assert dist.value.code == reasons.plan.GENERATION_UNBOUNDED_COLUMN
    cfg = {
        "tables": [
            {
                "name": "t",
                "row_count": 5,
                "generate_columns": [{"name": "end", "type": "statistical"}],
            }
        ]
    }
    with pytest.raises(GenerationAdmissionError) as admitted:
        classify_window_table(cfg, "t", statistical_specs={("t", "end"): spec})
    assert admitted.value.code == reasons.plan.GENERATION_UNBOUNDED_COLUMN


def test_r2_a_null_probability_override_does_not_erase_a_fitted_year() -> None:
    stamps = ["2020-06-01"] * 50 + ["2021-06-01"] * 50
    frame = pd.DataFrame({"end": pd.Series(pd.to_datetime(stamps))})
    doc = distribution_snapshot_document(frame, include_values=True)
    for seed in (1, 2, 3):
        cfg = {
            "name": "end",
            "type": "distribution",
            "snapshot_document": doc,
            "source_column": "end",
            "null_probability": 0.5,
        }
        out = ColumnGenerator(seed=seed).generate_column(ROWS, cfg, "t", {})
        years = set(pd.to_datetime(out.dropna()).dt.year)
        assert years == {2020, 2021}, (seed, years)
