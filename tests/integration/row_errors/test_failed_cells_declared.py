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

    def test_the_sequential_route_moves_the_cell_with_its_surviving_row(
        self, tmp_path: Path
    ) -> None:
        from tests.acceptance._f06_support import INT64, column, run, write_csv, zero_pad
        from tests.acceptance.test_f06_route_parity import _fk_cfg, _fk_sources, _runtime

        cfg = _fk_cfg(tmp_path, endpoints=False, policy="quarantine")
        write_csv(  # the profile reads this file; the run reads the table below
            tmp_path / "chi.csv",
            ["cid", "pid", "start", "n", "code"],
            [["1", "1", "2026-02-01", "5", "101"]],
        )
        pc = {
            "code_set": "two_chapters",
            "chapter_preserve": True,
            "corpus_source": f"customer:{int_corpus(tmp_path)}",
            "mode": "mask",
        }
        render = column(  # row 0 ("2500") fails the three-digit rendering after masking
            "n",
            "bucketize",
            provider_config={"width": 1000, "format": "lower"},
            logical_type="integer",
            parse_format=INT64,
            error_policy="quarantine",
            output_format=zero_pad(3),
        )
        cfg["tables"][1]["columns"] += [render, column("code", "code_set", provider_config=pc)]
        cfg["quarantine"] = {
            "enabled": True,
            "output_path": str(tmp_path / "q.jsonl"),
            "triggers": ["mask_error"],
        }
        sources = _fk_sources()
        # Row 0 leaves at declared rendering, so the failed cell of row 2 moves up.
        code = pa.array([101, 101, BIG, 101, None], pa.int64())
        n = pa.array(["2500", "5", "6", "7", "8"])
        sources["child"] = sources["child"].append_column("n", n).append_column("code", code)
        result = run(
            cfg, sources, execution_mode="sequential", quarantine_runtime=_runtime(tmp_path / "q")
        )
        assert result.quality_metrics["execution"]["execution_mode"] == "sequential"
        assert "x" not in result.outputs["child"].column("cid").to_pylist()
        [entry] = jsonl(tmp_path / "q.jsonl")
        assert entry["cid"] == "x" and entry["code"] == BIG
