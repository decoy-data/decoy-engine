"""Degenerate categorical columns: lane-on output equals lane-off in schema and metadata.

Reconstruction of a label-typed column reads the operator registry's `full_frame_assembly`
declaration and the bound output field's type, the same declaration shadow assembly reads. These
cases pin that an empty column, an all-null column and an all-null gated column with no selected
row leave the lane with the schema (pandas metadata included) the oracle gives them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution._unified_slice import QUALITY_METRICS_KEY
from decoy_engine.execution.native._companion_status import native_companion_status
from tests.physical.test_unified_slice_parity import _assert_outputs_cell_identical, _run_both

pytestmark = pytest.mark.skipif(
    not native_companion_status().ok, reason="compiled decoy-engine-native companion unavailable"
)


def _categorical(**extra: Any) -> list[dict[str, Any]]:
    return [
        {
            "name": "c",
            "strategy": "categorical",
            "namespace": "n",
            "provider_config": {"categories": ["a", "b"]},
            **extra,
        }
    ]


_CASES: dict[str, tuple[pa.Table, list[dict[str, Any]]]] = {
    "empty": (pa.table({"c": pa.array([], type=pa.string())}), _categorical()),
    "all_null": (pa.table({"c": pa.array([None] * 6, type=pa.string())}), _categorical()),
    "all_null_gated_zero_selected": (
        pa.table({"c": pa.array([None] * 6, type=pa.string())}),
        _categorical(when="c == 'zzz'"),
    ),
}


@pytest.mark.parametrize("case", sorted(_CASES))
def test_degenerate_categorical_matches_lane_off_schema_and_metadata(
    tmp_path: Path, case: str
) -> None:
    source, columns = _CASES[case]
    off, on = _run_both(tmp_path, "t", source, columns)
    assert QUALITY_METRICS_KEY in on.quality_metrics, "the lane must run, not decline"
    _assert_outputs_cell_identical(off, on)
    assert on.outputs["t"].schema.equals(off.outputs["t"].schema, check_metadata=True)
    assert on.outputs["t"].schema.field("c").type == pa.string()
