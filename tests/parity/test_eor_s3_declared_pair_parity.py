"""EXPECT-OFF-ROUTE S3 round 1: the paired check judges published values on a declared table.

The out-of-core route renders a declared table after the join, so a raw/masked pair fed before the
render compared values nobody publishes. The route now feeds the typed rows beside the rendered
view of each batch (the same rows the full-frame route judges), so the two routes give one verdict
and one report for a declared table.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from decoy_engine.errors import ValidatorFailedError
from decoy_engine.validators import ValidationSession
from tests.acceptance import _f06_cells as cells
from tests.acceptance._f06_support import run

KEY = "string/exact/v1|output"


def _corpus() -> Any:
    """A declared text column the mask rewrites, so the leak check reads it."""
    return cells.build_corpus(KEY, invalid=False)


def _verdict(tmp_path: Path, mode: str) -> tuple[str, Any]:
    corpus = _corpus()
    cfg, sources = cells._relational(tmp_path / mode, corpus, "null")
    child = next(t for t in cfg["tables"] if t["name"] == "child")
    child["columns"] = [
        {**col, "strategy": "hash", "namespace": "cns", "deterministic": True}
        if col["name"] == "c"
        else col
        for col in child["columns"]
    ]
    cfg["validators"] = [
        {"name": "leak_check", "columns": {"child": ["c"]}, "params": {"min_rows": 1}}
    ]
    try:
        result = run(cfg, sources, execution_mode=mode)
    except ValidatorFailedError as exc:
        return "failed", dataclasses.replace(exc.report, elapsed_ms=0.0)
    assert result.quality_metrics["execution"]["execution_mode"] == mode
    report = result.quality_metrics["validation"]["validators"]
    return "ok", {k: v for k, v in report.items() if k != "elapsed_ms"}


def test_a_declared_table_gets_the_full_frame_verdict_out_of_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paired: list[str] = []
    real = ValidationSession.observe_pair

    def observe_pair(self: ValidationSession, table: str, source: Any, output: Any) -> None:
        paired.append(table)
        real(self, table, source, output)

    (tmp_path / "out_of_core").mkdir()
    (tmp_path / "full_frame").mkdir()
    full = _verdict(tmp_path, "full_frame")
    monkeypatch.setattr(ValidationSession, "observe_pair", observe_pair)
    assert _verdict(tmp_path, "out_of_core") == full
    # The route pairs the declared child itself: its typed rows beside the rendered judging view
    # of each masked batch. The session never reads the source to build the pair.
    assert "child" in paired
