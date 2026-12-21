"""E6b: declared rendering that removes rows moves the kept cells with the surviving rows."""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa

from tests.integration.row_errors._jobs import BIG, int_corpus, jsonl


class TestDeclaredRenderingMovesFailedCells:
    def test_a_removed_earlier_row_never_hands_its_cell_to_a_survivor(self, tmp_path: Path) -> None:
        from tests.acceptance._f06_support import (
            INT64,
            PROTECTED_QUARANTINE,
            column,
            config,
            run,
            write_csv,
            zero_pad,
        )
        from tests.acceptance.test_f06_declared_casting import _local_runtime

        src = write_csv(tmp_path / "p.csv", ["id", "n", "code"], [["1", "5", "101"]])
        pc = {
            "code_set": "two_chapters",
            "chapter_preserve": True,
            "corpus_source": f"customer:{int_corpus(tmp_path)}",
            "mode": "mask",
        }
        cfg = config(
            [
                column("id"),
                column(
                    "n",
                    "bucketize",
                    provider_config={"width": 1000, "format": "lower"},
                    logical_type="integer",
                    parse_format=INT64,
                    error_policy="quarantine",
                    output_format=zero_pad(3),
                ),
                column("code", "code_set", provider_config=pc),
            ],
            source_path=src,
            top={
                "protected_quarantine": PROTECTED_QUARANTINE,
                "quarantine": {
                    "enabled": True,
                    "output_path": str(tmp_path / "q.jsonl"),
                    "triggers": ["mask_error"],
                },
            },
        )
        table = pa.table(
            {
                "id": pa.array(["r0", "r1", "r2", "r3"]),
                "n": pa.array(["2500", "5", "6", "7"]),
                "code": pa.array([BIG + 2, 101, BIG, None], pa.int64()),
            }
        )
        result = run(
            cfg,
            {"people": table},
            quarantine_runtime=_local_runtime(tmp_path),
            execution_mode="full_frame",
        )
        assert result.quality_metrics["execution"]["execution_mode"] == "full_frame"
        assert result.outputs["people"].column("id").to_pylist() == ["r1", "r3"]
        [entry] = jsonl(tmp_path / "q.jsonl")
        assert entry["id"] == "r2" and entry["code"] == BIG
