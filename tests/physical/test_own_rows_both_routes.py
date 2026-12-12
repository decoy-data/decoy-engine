"""A gated faker with no selected row: both full-frame routes hand the runner an all-false mask.

The pandas route records the mask while it runs; the unified route computes the same mask before
its first node. Either result goes to the public runner afterward, so a route that dropped the
mask would make the runner compare every unchanged row and report a leak that is not there.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy_engine.validation.post import PostValidationRunner
from decoy_engine.validation.post._checks import SCANS
from tests.physical.test_c8_iii_d2_unified_positional_when import nd_faker, two_col, when_on_c
from tests.physical.test_unified_slice_faker import NEEDS_COMPANION, Case, lane_run
from tests.unit.execution.when import _write_support as ws


@NEEDS_COMPANION
@pytest.mark.parametrize("route", ["pandas", "unified"])
def test_both_routes_carry_an_all_false_mask_and_the_runner_reports_no_leak(
    tmp_path: Path, route: str
) -> None:
    source = two_col(37, lambda _: "k")
    columns = [nd_faker(), {"name": "keep", "strategy": "passthrough"}]
    case = Case(tmp_path, source, columns, mutate=when_on_c("keep == 'NOPE'"))
    result = case.run(lane=False) if route == "pandas" else lane_run(case)
    assert result.outputs["t"]["c"].equals(source["c"])  # nothing was selected, nothing changed
    mask = result.own_row_selection[("t", "c")]
    assert len(mask) == source.num_rows and not mask.any()
    plan = ws.plan([("c", ws.seed("faker", when="keep == 'NOPE'"))])
    summary = PostValidationRunner().run(
        plan=plan,
        execution_result=result,
        sources={"t": source},
        profile=None,  # type: ignore[arg-type]
        registry=ws.REG,
        relationship_graph=ws.NO_GRAPH,
        namespace_registry=None,  # type: ignore[arg-type]
        config={
            "post_validation": True,
            "post_validation_skip": [n for n, _ in SCANS if n != "leakage"],
        },
    )
    assert summary is not None and "leakage" not in summary.failed_checks
