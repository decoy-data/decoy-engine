"""E6b: a failed cell under a `when:` gate is captured at its full-table row."""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy_engine.execution._pipeline import run_pipeline
from tests.integration.row_errors._jobs import BIG, BIG_DIGITS, gated_job, jsonl


class TestFailedCellUnderAWhenGate:
    def test_gated_merge_recovers_with_noncontiguous_positions(self, tmp_path: Path) -> None:
        cfg, sources = gated_job(tmp_path, [None, 101, BIG], [0, 1, 1])
        result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert result.outputs["t"].column("code").to_pylist() == [None, "102"]
        [entry] = jsonl(tmp_path / "q.jsonl")
        assert entry["code"] == BIG and entry["flag"] == 1

    def test_a_good_unselected_integer_is_never_discarded(self, tmp_path: Path) -> None:
        from decoy_engine.execution._errors import ExecutionError

        cfg, sources = gated_job(tmp_path, [55, 101, BIG], [0, 1, 1])
        with pytest.raises(ExecutionError) as exc:
            run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"
        assert not (tmp_path / "q.jsonl").exists()
        assert BIG_DIGITS not in str(exc.value)
