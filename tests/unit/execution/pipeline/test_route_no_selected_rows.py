"""A `when:` that selects no row never records a backend (ROA E2).

"No selected rows" is not "selected rows processed in Arrow without a compiled call": the kernel
was never asked, so the column reports no executed backend, on the chunked and unified routes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine.execution.pipeline import route_summary
from tests.unit.execution import _auto_chunk_support as support


def _columns(result: Any) -> dict[str, dict[str, Any]]:
    return {c["column"]: c for c in result.quality_metrics["chunked_route"]["columns"]}


def test_a_native_when_that_selects_no_row_in_any_chunk_reports_no_backend(tmp_path: Path) -> None:
    n = support.ROWS
    table = pa.table(
        {
            "x": pa.array([f"v{i}" for i in range(n)]),
            "r": pa.array([f"s{i}" for i in range(n)]),
            "n": pa.array(range(n)),
        }
    )
    gated = dict(support.redact_col("x"), when="n > 1000")
    cfg = support.make_cfg(
        [gated, support.redact_col("r"), support.pass_col("n")],
        path=support.write_source(table, tmp_path / "s.parquet"),
    )
    result = support.run_default(cfg, table)
    assert result.quality_metrics["chunked_route"]["native_admitted"] is True
    columns = _columns(result)
    assert "executed_backend" not in columns["x"]
    assert columns["r"]["executed_backend"] == "arrow_python"
    assert route_summary(result.quality_metrics).executed_backends == ("arrow_python",)
