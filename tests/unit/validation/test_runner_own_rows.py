"""The public runner reads the eligible-row mask from the `ExecutionResult` it is given."""

from __future__ import annotations

import numpy as np
import pyarrow as pa

from decoy_engine.execution import ExecutionResult
from decoy_engine.validation.post import PostValidationRunner
from decoy_engine.validation.post._checks import SCANS
from tests.unit.execution.when import _write_support as ws


def test_a_gated_faker_is_not_reported_for_the_rows_it_was_not_asked_to_change() -> None:
    plan = ws.plan([("name", ws.seed("faker", when="flag == 'go'"))])
    source = pa.table({"name": ["a", "b", "c"], "flag": ["go", "skip", "skip"]})
    output = source.set_column(0, "name", pa.array(["changed", "b", "c"]))
    result = ExecutionResult(
        outputs={"t": output}, own_row_selection={("t", "name"): np.array([True, False, False])}
    )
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
    assert summary is not None
    assert "leakage" not in summary.failed_checks
