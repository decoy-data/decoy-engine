"""E6b: a failed cell leaves the live frame where its row errors drain, so no public reader of
the frame (a later node, the returned tables, a replaced `run`) can see it.

The two-column fixture: `a` recovers beside text; `b` holds a failed integer that already fits an
Int64 column, and a derived column `c = b` copies whatever `b` holds when `c` runs.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.execution._pipeline import run_pipeline
from tests.unit.execution.row_errors._support import (
    BIG,
    FITS,
    code_col,
    derived_col,
    holds_no_trace_of,
    run_job,
    table_bytes,
)

# `PandasExecutionAdapter.run` on origin/main: the public parameter list this slice keeps.
_MAIN_RUN_PARAMETERS = [
    "self",
    "plan",
    "sources",
    "registry",
    "pool_cache",
    "relationship_graph",
    "namespace_registry",
    "unconfigured_column_policy",
    "generate_output_tables",
    "transform_outputs",
    "key_provider",
    "row_offset",
    "code_set_records",
    "pin_degenerate_faker",
    "token_vault_writer",
    "lossless_plan",
]


def _copy_table() -> pa.Table:
    return pa.table(
        {
            "a": pa.array([101, BIG, None], pa.int64()),
            "b": pa.array([FITS, None, None], pa.int64()),
            "c": pa.array([0, 0, 0], pa.int64()),
        }
    )


@pytest.mark.parametrize("single", [False, True], ids=["run", "run_single"])
def test_a_derived_copy_of_a_failed_cell_is_null_in_the_public_result(
    tmp_path: Path, single: bool
) -> None:
    cols = [code_col(tmp_path, "a"), code_col(tmp_path, "b"), derived_col("c", "b")]
    result = run_job(tmp_path, cols, _copy_table(), single=single)
    out = result.outputs["t"]
    assert out.column("a").to_pylist() == ["102", None, None]
    assert out.column("b").to_pylist() == [None, None, None]
    assert out.column("c").to_pylist()[0] is None
    assert holds_no_trace_of(table_bytes(out), FITS)
    assert holds_no_trace_of(table_bytes(out), BIG)
    assert {(r.column, r.row_index) for r in result.row_errors} >= {("a", 1), ("b", 0)}


@pytest.mark.parametrize("single", [False, True], ids=["run", "run_single"])
def test_a_gated_failed_cell_is_null_for_the_next_node_too(tmp_path: Path, single: bool) -> None:
    """The gate stitches `b` for the selected rows before the drain; the copy still reads null."""
    table = pa.table(
        {
            "b": pa.array([None, FITS, None], pa.int64()),
            "flag": pa.array([0, 1, 0], pa.int64()),
            "c": pa.array([0, 0, 0], pa.int64()),
        }
    )
    text = table.set_column(0, "b", pa.array([None, str(FITS), None]))
    cols = [
        code_col(tmp_path, "b", when="flag == 1"),
        {"name": "flag", "strategy": "passthrough"},
        derived_col("c", "b"),
    ]
    result = run_job(tmp_path, cols, table, compile_table=text, single=single)
    out = result.outputs["t"]
    assert out.column("c").to_pylist() == [None, None, None]
    assert holds_no_trace_of(table_bytes(out), FITS)


def test_run_keeps_the_public_signature_of_main() -> None:
    names = list(inspect.signature(PandasExecutionAdapter.run).parameters)
    assert names == _MAIN_RUN_PARAMETERS


# -- the resident entry: a `run` override that forwards, or an overridden `_run_into`, share the store ----


def _covered_job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table], Path]:
    from tests.integration.row_errors._jobs import int_job

    return int_job(tmp_path)


def _with_adapter(monkeypatch: pytest.MonkeyPatch, adapter: PandasExecutionAdapter) -> None:
    from decoy_engine.execution import _substrate

    monkeypatch.setattr(_substrate, "select_execution_adapter", lambda **_kw: adapter)


def _quarantined(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_a_forwarding_run_override_shares_the_store_and_returns_no_failed_integer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Forwarding(PandasExecutionAdapter):
        def run(self, *a: Any, **kw: Any) -> Any:
            return super().run(*a, **kw)

    cfg, sources, qpath = _covered_job(tmp_path)
    _with_adapter(monkeypatch, Forwarding())
    result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    assert result.outputs["t"].column("code").to_pylist() == ["102", None]
    assert holds_no_trace_of(table_bytes(result.outputs["t"]), BIG)
    assert _quarantined(qpath)[0]["code"] == BIG  # the forwarded `run` shares the resident store


def test_a_run_that_declares_failed_cells_gets_no_special_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []

    class Declares(PandasExecutionAdapter):
        def run(self, plan: Any, sources: Any, *, _failed_cells: Any = None, **kw: Any) -> Any:
            seen.append(_failed_cells)
            return super().run(plan, sources, **kw)

    cfg, sources, qpath = _covered_job(tmp_path)
    _with_adapter(monkeypatch, Declares())
    run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    assert seen == [None]
    assert _quarantined(qpath)[0]["code"] == BIG


def test_a_subclass_overriding_only_the_private_body_receives_the_resident_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution._row_errors import FailedCells

    got: list[Any] = []

    class Body(PandasExecutionAdapter):
        def _run_into(self, plan: Any, sources: Any, failed_cells: Any, **kw: Any) -> Any:
            got.append(failed_cells)
            return super()._run_into(plan, sources, failed_cells, **kw)

    cfg, sources, qpath = _covered_job(tmp_path)
    _with_adapter(monkeypatch, Body())
    run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
    assert len(got) == 1 and isinstance(got[0], FailedCells)
    assert _quarantined(qpath)[0]["code"] == BIG
