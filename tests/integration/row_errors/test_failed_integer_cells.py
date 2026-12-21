"""EXACT-PRODUCED-INTS E6b: a failed integer cell a produced column cannot hold beside its
neighbours reaches quarantine with its exact value on the full-frame route; the cell lives only in
the private per-run store and every public result, error and envelope is value-free.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution._pipeline import run_pipeline
from tests.integration.row_errors._jobs import (
    BIG,
    BIG_DIGITS,
    int_corpus,
    int_job,
    jsonl,
)


class TestFailedIntegerCellFullFrame:
    def test_covered_row_is_quarantined_with_its_exact_integer(self, tmp_path: Path) -> None:
        cfg, sources, qpath = int_job(tmp_path)
        result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        out = result.outputs["t"]
        assert out.schema.field("code").type == pa.string()
        assert out.column("code").to_pylist() == ["102", None]
        pq.write_table(out, tmp_path / "back.parquet")
        back = pq.read_table(tmp_path / "back.parquet")
        assert back.schema.field("code").type == pa.string()
        assert back.column("code").to_pylist() == ["102", None]
        entries = jsonl(qpath)
        assert len(entries) == 1
        assert entries[0]["code"] == BIG and entries[0]["_source_table"] == "t"
        assert entries[0]["_quarantine_trigger"] == "mask_error"
        assert f'"code": {BIG_DIGITS}' in qpath.read_text()
        assert result.quality_metrics["quarantine"]["total_quarantined"] == 1

    def test_uncovered_row_raises_before_any_publication(self, tmp_path: Path) -> None:
        cfg, sources, qpath = int_job(tmp_path, quarantine=False)
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        [rec] = exc.value.records
        assert (rec.table, rec.column, rec.row_index, rec.trigger) == ("t", "code", 1, "mask_error")
        assert not (tmp_path / "t.out.parquet").exists() and not qpath.exists()
        assert BIG_DIGITS not in str(exc.value)

    def test_unsigned_failed_cell_keeps_every_bit(self, tmp_path: Path) -> None:
        top = 2**64 - 1
        cfg, sources, qpath = int_job(tmp_path, [101, top, None], arrow=pa.uint64())
        result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert result.outputs["t"].column("code").to_pylist() == ["102", None]
        assert jsonl(qpath)[0]["code"] == top

    def test_repeated_runs_write_identical_bytes(self, tmp_path: Path) -> None:
        paths = []
        for n in (1, 2):
            root = tmp_path / f"r{n}"
            root.mkdir()
            cfg, sources, qpath = int_job(root)
            res = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
            pq.write_table(res.outputs["t"], root / "t.out.parquet")
            paths.append((root / "t.out.parquet", qpath))
        assert paths[0][0].read_bytes() == paths[1][0].read_bytes()
        assert paths[0][1].read_bytes() == paths[1][1].read_bytes()

    def test_validator_failure_keeps_the_validator_trigger_and_the_exact_integer(
        self, tmp_path: Path
    ) -> None:
        cfg, sources, qpath = int_job(
            tmp_path,
            validators=[
                {
                    "name": "column_in_set",
                    "columns": {"t": ["code"]},
                    "params": {"allowed_values": ["102"], "allow_null": False},
                }
            ],
        )
        cfg["quarantine"]["triggers"] = ["validation_fail", "mask_error"]
        result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        entries = jsonl(qpath)
        assert [e["_quarantine_trigger"] for e in entries] == ["validation_fail", "validation_fail"]
        assert entries[0]["code"] == BIG and entries[1]["code"] is None
        assert result.outputs["t"].column("code").to_pylist() == ["102"]
        assert result.quality_metrics["quarantine"]["total_quarantined"] == 2


class TestTwoFailedColumnsOneRow:
    def test_one_entry_carries_both_exact_integers(self, tmp_path: Path) -> None:
        from tests.unit.execution import _multi_table_support as mt

        corpus = int_corpus(tmp_path)

        def col(name: str) -> dict[str, Any]:
            return {
                "name": name,
                "strategy": "code_set",
                "provider_config": {
                    "code_set": "two_chapters",
                    "chapter_preserve": True,
                    "corpus_source": f"customer:{corpus}",
                    "mode": "mask",
                },
            }

        table = pa.table(
            {
                "a": pa.array([101, BIG, None], pa.int64()),
                "b": pa.array([101, BIG + 2, None], pa.int64()),
            }
        )
        cfg, sources = mt.build_job(
            tmp_path,
            {"t": ([col("a"), col("b")], table)},
            extra={
                "quarantine": {
                    "enabled": True,
                    "output_path": str(tmp_path / "q.jsonl"),
                    "triggers": ["mask_error"],
                }
            },
        )
        result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert result.outputs["t"].num_rows == 2
        [entry] = jsonl(tmp_path / "q.jsonl")
        assert entry["a"] == BIG and entry["b"] == BIG + 2


class TestFailedIntegerCellWithAChunkedSibling:
    def test_the_resident_group_reaches_the_row_error_check_beside_a_dispatched_table(
        self, tmp_path: Path
    ) -> None:
        """Quarantine and the chunked split exclude each other, so the split's resident group can
        only meet an uncovered failure: it must reach the row-error check, not the conversion."""
        from tests.unit.execution import _auto_chunk_support as support
        from tests.unit.execution import _multi_table_support as mt

        col = {
            "name": "code",
            "strategy": "code_set",
            "provider_config": {
                "code_set": "two_chapters",
                "chapter_preserve": True,
                "corpus_source": f"customer:{int_corpus(tmp_path)}",
                "mode": "mask",
            },
        }
        small = pa.table({"code": pa.array([101, BIG, None], pa.int64())})
        cfg, sources = mt.build_job(
            tmp_path,
            {
                "t": ([col], small),
                "u": ([support.hash_col("h", "ns_u"), support.redact_col("r")], mt.string_table()),
            },
        )
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(cfg, sources, **mt.kw())
        assert [(r.table, r.column, r.row_index) for r in exc.value.records] == [("t", "code", 1)]
        assert BIG_DIGITS not in str(exc.value)


class TestAutoRouteRecovers:
    def test_the_default_auto_mode_recovers_a_small_job(self, tmp_path: Path) -> None:
        cfg, sources, qpath = int_job(tmp_path)
        result = run_pipeline(cfg, sources, engine_version="0.1.0")
        assert result.outputs["t"].column("code").to_pylist() == ["102", None]
        assert jsonl(qpath)[0]["code"] == BIG
