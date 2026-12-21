"""S5 (Sprint 2 honesty pack) row-error integration tests: full run_pipeline.

Mirrors tests/integration/test_quarantine_e2e.py's shape. Covers the D8
behavior change (GATE-1 Q3): date_shift jobs with unparseable
non-null cells now fail loud by default, or quarantine under the
`format_error` trigger when opted in.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution._errors import DeclaredCastValueError
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.plan import PlanCompileError


def _write_source(tmp_path: Path, table: pa.Table, name: str = "t") -> str:
    p = tmp_path / f"{name}.parquet"
    pq.write_table(table, p)
    return str(p)


_INT64 = {"id": "integer/ascii/v1", "signed": True, "bit_width": 64}


def _bucketize_config(
    src_path: str,
    target_path: str,
    *,
    quarantine: dict[str, Any] | None = None,
    declared: bool = False,
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"job_name": "sp2-row-errors-bucketize", "seed": 42},
        "sources": {"t": {"type": "file", "path": src_path, "format": "parquet"}},
        "targets": {"t": {"type": "file", "path": target_path, "format": "parquet"}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "age",
                        "strategy": "bucketize",
                        "provider_config": {"width": 10},
                        **({"logical_type": "integer", "parse_format": _INT64} if declared else {}),
                    }
                ],
            }
        ],
        "relationships": [],
    }
    if quarantine is not None:
        cfg["quarantine"] = quarantine
    return cfg


def _date_shift_config(
    src_path: str, target_path: str, *, quarantine: dict[str, Any] | None = None
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"job_name": "sp2-row-errors-date-shift", "seed": 42},
        "sources": {"t": {"type": "file", "path": src_path, "format": "parquet"}},
        "targets": {"t": {"type": "file", "path": target_path, "format": "parquet"}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "dob",
                        "strategy": "date_shift",
                        "namespace": "ns1",
                        "provider_config": {"date_format": "%Y-%m-%d"},
                    }
                ],
            }
        ],
        "relationships": [],
    }
    if quarantine is not None:
        cfg["quarantine"] = quarantine
    return cfg


def _nested_config(
    src_path: str, target_path: str, *, quarantine: dict[str, Any] | None = None
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"job_name": "test3-nested-row-errors", "seed": 42},
        "sources": {"t": {"type": "file", "path": src_path, "format": "parquet"}},
        "targets": {"t": {"type": "file", "path": target_path, "format": "parquet"}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "payload",
                        "strategy": "nested",
                        "provider_config": {"target": "$.contact.phone", "strategy": "redact"},
                    }
                ],
            }
        ],
        "relationships": [],
    }
    if quarantine is not None:
        cfg["quarantine"] = quarantine
    return cfg


class TestNestedFailLoud:
    """TEST-3 finding 1: a malformed-JSON cell under `nested` must fail closed
    through the same run_pipeline row-error gate every other producer uses -- its
    cleartext must never reach the main output. Pre-fix it passed through with
    only an advisory warning."""

    _ROWS = [
        json.dumps({"contact": {"phone": "555-0100"}}),
        '{"contact": {"phone": "555-0200-LEAK"',  # truncated JSON; raw text holds the PII
        json.dumps({"contact": {"phone": "555-0300"}}),
    ]

    def test_no_quarantine_raises_row_errors_failed(self, tmp_path: Path) -> None:
        src = pa.table({"payload": pa.array(self._ROWS, type=pa.string())})
        src_path = _write_source(tmp_path, src)
        config = _nested_config(src_path, str(tmp_path / "t.out.parquet"))
        sources = {"t": pq.read_table(src_path)}

        with pytest.raises(RowErrorsFailedError) as exc_info:
            run_pipeline(config, sources, engine_version="0.1.0")

        assert len(exc_info.value.records) == 1
        rec = exc_info.value.records[0]
        assert rec.trigger == "format_error"
        assert rec.table == "t"
        assert rec.column == "payload"
        assert "555-0200-LEAK" not in str(exc_info.value)  # no cell value in the message
        # (run_pipeline returns outputs in-memory and does not write target files,
        # so a "no output file" assertion would be vacuous; the raise above is the
        # publication-safety proof -- the caller never gets an output table.)

    def test_quarantine_removes_malformed_row_cleartext_absent(self, tmp_path: Path) -> None:
        src = pa.table({"payload": pa.array(self._ROWS, type=pa.string())})
        src_path = _write_source(tmp_path, src)
        qpath = str(tmp_path / "quarantine.jsonl")
        config = _nested_config(
            src_path,
            str(tmp_path / "t.out.parquet"),
            quarantine={"enabled": True, "output_path": qpath, "triggers": ["format_error"]},
        )
        sources = {"t": pq.read_table(src_path)}

        result = run_pipeline(config, sources, engine_version="0.1.0")

        assert result.outputs["t"].num_rows == 2  # the malformed row is dropped
        out_cells = result.outputs["t"].column("payload").to_pylist()
        # THE LEAK TEST: the malformed cleartext is absent from the main output.
        assert all("555-0200-LEAK" not in c for c in out_cells)
        # The well-formed rows were still masked.
        for c in out_cells:
            assert json.loads(c)["contact"]["phone"] == "REDACTED"
        assert result.quality_metrics["quarantine"]["counts_by_trigger"] == {"format_error": 1}

    def test_child_row_error_quarantines_correct_outer_row(self, tmp_path: Path) -> None:
        # TEST-3 P1-1: nested runs the child strategy on FLATTENED leaves, so a
        # child RowError must be remapped from leaf position back to the outer row.
        # A leading no-match row shifts leaf positions relative to outer rows;
        # without the remap, quarantine drops the wrong row and the bad row's
        # cleartext leaks. Reproduced as a real leak before the fix.
        rows = [
            json.dumps({"other": 1}),  # no target match -> contributes no leaf (shifts positions)
            json.dumps({"v": "LEAKVAL"}),  # bad leaf -> date_shift format_error
            json.dumps({"v": "2020-01-30"}),  # good leaf
        ]
        src = pa.table({"payload": pa.array(rows, type=pa.string())})
        src_path = _write_source(tmp_path, src)
        qpath = str(tmp_path / "q.jsonl")
        cfg = {
            "version": 2,
            "global_settings": {"job_name": "p1-remap", "seed": 42},
            "sources": {"t": {"type": "file", "path": src_path, "format": "parquet"}},
            "targets": {
                "t": {"type": "file", "path": str(tmp_path / "o.parquet"), "format": "parquet"}
            },
            "tables": [
                {
                    "name": "t",
                    "columns": [
                        {
                            "name": "payload",
                            "strategy": "nested",
                            "namespace": "payload_ns",
                            "provider_config": {
                                "target": "$.v",
                                "strategy": "date_shift",
                                "strategy_config": {"date_format": "%Y-%m-%d"},
                            },
                        }
                    ],
                }
            ],
            "relationships": [],
            "quarantine": {"enabled": True, "output_path": qpath, "triggers": ["format_error"]},
        }
        result = run_pipeline(cfg, {"t": pq.read_table(src_path)}, engine_version="0.1.0")
        out = result.outputs["t"].column("payload").to_pylist()
        # The BAD row (LEAKVAL, outer row 1) is the one quarantined; its cleartext
        # is absent from main output, and the clean no-match row 0 survives.
        assert all("LEAKVAL" not in c for c in out)
        assert any('"other": 1' in c for c in out)  # clean row 0 was NOT the one dropped
        assert result.quality_metrics["quarantine"]["counts_by_trigger"] == {"format_error": 1}

    def test_child_row_error_under_when_gate_remaps_to_full_table_row(self, tmp_path: Path) -> None:
        # TEST-3 P1-1 composed with the when-gate remap (dennis MEDIUM). A nested
        # child error is remapped leaf -> subset position (nested), then subset ->
        # full-table position (run_with_when_gate). A leading UNMATCHED gated row
        # shifts the leaf positions within the gated subset, so both remaps must
        # compose or the wrong full-table row is quarantined and the bad row leaks.
        payloads = [
            json.dumps({"v": "2020-01-01"}),  # row 0, keep=0: gated out, untouched
            json.dumps({"other": 9}),  # row 1, keep=1: no target match (shifts leaves)
            json.dumps({"v": "BADLEAK"}),  # row 2, keep=1: bad leaf -> format_error
            json.dumps({"v": "2020-01-30"}),  # row 3, keep=1: good leaf
        ]
        src = pa.table({"payload": pa.array(payloads, type=pa.string()), "keep": [0, 1, 1, 1]})
        src_path = _write_source(tmp_path, src)
        qpath = str(tmp_path / "q.jsonl")
        cfg = {
            "version": 2,
            "global_settings": {"job_name": "p1-when", "seed": 42},
            "sources": {"t": {"type": "file", "path": src_path, "format": "parquet"}},
            "targets": {
                "t": {"type": "file", "path": str(tmp_path / "o.parquet"), "format": "parquet"}
            },
            "tables": [
                {
                    "name": "t",
                    "columns": [
                        {
                            "name": "payload",
                            "strategy": "nested",
                            "namespace": "payload_ns",
                            "when": "keep == 1",
                            "provider_config": {
                                "target": "$.v",
                                "strategy": "date_shift",
                                "strategy_config": {"date_format": "%Y-%m-%d"},
                            },
                        },
                        {"name": "keep", "strategy": "passthrough"},
                    ],
                }
            ],
            "relationships": [],
            "quarantine": {"enabled": True, "output_path": qpath, "triggers": ["format_error"]},
        }
        result = run_pipeline(cfg, {"t": pq.read_table(src_path)}, engine_version="0.1.0")
        out = result.outputs["t"].column("payload").to_pylist()
        # Full-table row 2 (BADLEAK) is the one that must be quarantined.
        assert all("BADLEAK" not in c for c in out)
        assert result.outputs["t"].num_rows == 3
        assert any('"other": 9' in c for c in out)  # innocent gated no-match row kept
        records = [json.loads(line) for line in Path(qpath).read_text().splitlines()]
        assert len(records) == 1
        assert "BADLEAK" in records[0]["payload"]  # the RIGHT (full-table) row captured


class TestBucketizeNeedsADeclaration:
    """`bucketize` reads numbers only from a typed column or an F06 declaration, so a text
    column never reaches its per-cell parse: the refusal comes at compile, before any output."""

    def test_text_column_is_refused_at_compile_and_writes_nothing(self, tmp_path: Path) -> None:
        src = pa.table(
            {"age": pa.array(["23", "bad1", "47", "bad2", "8", "bad3"], type=pa.string())}
        )
        src_path = _write_source(tmp_path, src)
        config = _bucketize_config(src_path, str(tmp_path / "t.out.parquet"))
        with pytest.raises(PlanCompileError) as exc_info:
            run_pipeline(config, {"t": pq.read_table(src_path)}, engine_version="0.1.0")
        assert exc_info.value.code == "column_shape_required"
        assert "bad1" not in str(exc_info.value)
        assert not (tmp_path / "t.out.parquet").exists()

    def test_bad_cell_under_a_declared_integer_fails_at_the_cast(self, tmp_path: Path) -> None:
        src = pa.table(
            {"age": pa.array(["23", "bad1", "47", "bad2", "8", "bad3"], type=pa.string())}
        )
        src_path = _write_source(tmp_path, src)
        config = _bucketize_config(src_path, str(tmp_path / "t.out.parquet"), declared=True)
        with pytest.raises(DeclaredCastValueError) as exc_info:
            run_pipeline(config, {"t": pq.read_table(src_path)}, engine_version="0.1.0")
        assert exc_info.value.code == "declared_integer_invalid"
        assert "bad1" not in str(exc_info.value)
        assert not (tmp_path / "t.out.parquet").exists()

    def test_source_null_cells_stay_null_under_a_declared_integer(self, tmp_path: Path) -> None:
        """Golden pin: source-null cells stay null and parseable data is bucketed as before."""
        src = pa.table({"age": pa.array(["23", None, "47"], type=pa.string())})
        src_path = _write_source(tmp_path, src)
        config = _bucketize_config(src_path, str(tmp_path / "t.out.parquet"), declared=True)
        result = run_pipeline(config, {"t": pq.read_table(src_path)}, engine_version="0.1.0")
        assert result.row_errors == ()
        assert result.outputs["t"].column("age").to_pylist() == [20, None, 40]


class TestDateShiftFailLoud:
    def test_no_quarantine_raises_row_errors_failed(self, tmp_path: Path) -> None:
        src = pa.table({"dob": ["2020-01-01", "garbage-date", "2021-06-15"]})
        src_path = _write_source(tmp_path, src)
        config = _date_shift_config(src_path, str(tmp_path / "t.out.parquet"))
        sources = {"t": pq.read_table(src_path)}

        with pytest.raises(RowErrorsFailedError) as exc_info:
            run_pipeline(config, sources, engine_version="0.1.0")
        assert len(exc_info.value.records) == 1
        assert exc_info.value.records[0].trigger == "format_error"
        assert not (tmp_path / "t.out.parquet").exists()

    def test_quarantine_enabled_removes_bad_row_job_succeeds(self, tmp_path: Path) -> None:
        src = pa.table({"dob": ["2020-01-01", "garbage-date", "2021-06-15"]})
        src_path = _write_source(tmp_path, src)
        qpath = str(tmp_path / "quarantine.jsonl")
        config = _date_shift_config(
            src_path,
            str(tmp_path / "t.out.parquet"),
            quarantine={"enabled": True, "output_path": qpath, "triggers": ["format_error"]},
        )
        sources = {"t": pq.read_table(src_path)}
        result = run_pipeline(config, sources, engine_version="0.1.0")
        assert result.outputs["t"].num_rows == 2
        records = [json.loads(line) for line in Path(qpath).read_text().splitlines()]
        assert records[0]["dob"] == "garbage-date"


class TestMixedValidatorAndRowErrorRun:
    def test_one_combined_quarantine_file_correct_per_trigger_counts(self, tmp_path: Path) -> None:
        src = pa.table(
            {
                "age": pa.array(["2020-01-23", "bad-age", "2020-01-27"], type=pa.string()),
                "cc": [
                    "4111111111111111",
                    "4111111111111111",
                    "4532015112830367",
                ],  # row 2 bad luhn
            }
        )
        src_path = _write_source(tmp_path, src)
        qpath = str(tmp_path / "quarantine.jsonl")
        config: dict[str, Any] = {
            "version": 2,
            "global_settings": {"job_name": "sp2-mixed-run", "seed": 42},
            "sources": {"t": {"type": "file", "path": src_path, "format": "parquet"}},
            "targets": {
                "t": {"type": "file", "path": str(tmp_path / "t.out.parquet"), "format": "parquet"}
            },
            "tables": [
                {
                    "name": "t",
                    "columns": [
                        {
                            "name": "age",
                            "strategy": "date_shift",
                            "namespace": "age_ns",
                            "provider_config": {"date_format": "%Y-%m-%d"},
                        },
                        {"name": "cc", "strategy": "passthrough"},
                    ],
                }
            ],
            "relationships": [],
            "validators": [{"name": "luhn", "columns": {"t": ["cc"]}}],
            "quarantine": {
                "enabled": True,
                "output_path": qpath,
                "triggers": ["validation_fail", "format_error"],
            },
        }
        sources = {"t": pq.read_table(src_path)}
        result = run_pipeline(config, sources, engine_version="0.1.0")

        assert result.outputs["t"].num_rows == 1  # only row 0 survives
        records = [json.loads(line) for line in Path(qpath).read_text().splitlines()]
        assert len(records) == 2  # rows 1 and 2, deduped (no overlap here)
        summary = result.quality_metrics["quarantine"]
        assert summary["counts_by_trigger"] == {"format_error": 1, "validation_fail": 1}
        assert summary["total_quarantined"] == 2


def _code_set_config(
    src_path: str, target_path: str, corpus_path: str, *, quarantine: dict[str, Any] | None = None
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"job_name": "sp2-row-errors-code-set", "seed": 42},
        "sources": {"t": {"type": "file", "path": src_path, "format": "parquet"}},
        "targets": {"t": {"type": "file", "path": target_path, "format": "parquet"}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "code",
                        "strategy": "code_set",
                        "provider_config": {
                            "code_set": "two_chapters",
                            "chapter_preserve": True,
                            "corpus_source": f"customer:{corpus_path}",
                            "mode": "mask",
                        },
                    }
                ],
            }
        ],
        "relationships": [],
    }
    if quarantine is not None:
        cfg["quarantine"] = quarantine
    return cfg


class TestCodeSetMaskErrorFailLoud:
    """S6 (Sprint 2 honesty pack): code_set mask_error wiring, pipeline level."""

    def _corpus(self, tmp_path: Path) -> str:
        path = tmp_path / "two_chapters.parquet"
        tbl = pa.table(
            {
                "code": pa.array(["A01", "A02", "B01", "B02"], type=pa.string()),
                "chapter": pa.array(["A", "A", "B", "B"], type=pa.string()),
            }
        )
        pq.write_table(tbl, path)
        return str(path)

    def test_no_quarantine_raises_row_errors_failed(self, tmp_path: Path) -> None:
        corpus_path = self._corpus(tmp_path)
        src = pa.table({"code": pa.array(["A01", "U07.1", "B01"], type=pa.string())})
        src_path = _write_source(tmp_path, src)
        config = _code_set_config(src_path, str(tmp_path / "t.out.parquet"), corpus_path)
        sources = {"t": pq.read_table(src_path)}

        with pytest.raises(RowErrorsFailedError) as exc_info:
            run_pipeline(config, sources, engine_version="0.1.0")
        assert len(exc_info.value.records) == 1
        assert exc_info.value.records[0].trigger == "mask_error"
        assert "U07.1" not in str(exc_info.value)
        assert not (tmp_path / "t.out.parquet").exists()

    def test_quarantine_enabled_removes_bad_row_job_succeeds(self, tmp_path: Path) -> None:
        corpus_path = self._corpus(tmp_path)
        src = pa.table({"code": pa.array(["A01", "U07.1", "B01"], type=pa.string())})
        src_path = _write_source(tmp_path, src)
        qpath = str(tmp_path / "quarantine.jsonl")
        config = _code_set_config(
            src_path,
            str(tmp_path / "t.out.parquet"),
            corpus_path,
            quarantine={"enabled": True, "output_path": qpath, "triggers": ["mask_error"]},
        )
        sources = {"t": pq.read_table(src_path)}
        result = run_pipeline(config, sources, engine_version="0.1.0")
        assert result.outputs["t"].num_rows == 2
        records = [json.loads(line) for line in Path(qpath).read_text().splitlines()]
        assert records[0]["code"] == "U07.1"
        assert records[0]["_quarantine_trigger"] == "mask_error"


class TestQuarantineWriteTimingParity:
    """LOW-1 (S2 remediation guide section 8): full-frame `run_pipeline` must
    raise BEFORE writing the quarantine JSONL, matching the sequential path
    (which already raises before its single post-loop write). A job with BOTH
    a covered row-error (date_shift `format_error`, quarantine covers it) AND
    an uncovered row-error (code_set `mask_error`, NOT covered) must raise
    `RowErrorsFailedError` and publish NO quarantine JSONL at all -- not even
    a partial file for the covered remainder."""

    def _corpus(self, tmp_path: Path) -> str:
        path = tmp_path / "two_chapters.parquet"
        tbl = pa.table(
            {
                "code": pa.array(["A01", "A02", "B01", "B02"], type=pa.string()),
                "chapter": pa.array(["A", "A", "B", "B"], type=pa.string()),
            }
        )
        pq.write_table(tbl, path)
        return str(path)

    def test_mixed_covered_and_uncovered_raises_and_writes_no_jsonl(self, tmp_path: Path) -> None:
        corpus_path = self._corpus(tmp_path)
        src = pa.table(
            {
                "age": pa.array(["2020-01-23", "bad-age", "2020-01-27"], type=pa.string()),
                "code": pa.array(["A01", "A02", "U07.1"], type=pa.string()),
            }
        )
        src_path = _write_source(tmp_path, src)
        qpath = str(tmp_path / "quarantine.jsonl")
        config: dict[str, Any] = {
            "version": 2,
            "global_settings": {"job_name": "sp2-write-timing", "seed": 42},
            "sources": {"t": {"type": "file", "path": src_path, "format": "parquet"}},
            "targets": {
                "t": {"type": "file", "path": str(tmp_path / "t.out.parquet"), "format": "parquet"}
            },
            "tables": [
                {
                    "name": "t",
                    "columns": [
                        {
                            "name": "age",
                            "strategy": "date_shift",
                            "namespace": "age_ns",
                            "provider_config": {"date_format": "%Y-%m-%d"},
                        },
                        {
                            "name": "code",
                            "strategy": "code_set",
                            "provider_config": {
                                "code_set": "two_chapters",
                                "chapter_preserve": True,
                                "corpus_source": f"customer:{corpus_path}",
                                "mode": "mask",
                            },
                        },
                    ],
                }
            ],
            "relationships": [],
            # Covers format_error (date_shift) only; mask_error (code_set) is
            # deliberately left uncovered.
            "quarantine": {"enabled": True, "output_path": qpath, "triggers": ["format_error"]},
        }
        sources = {"t": pq.read_table(src_path)}

        with pytest.raises(RowErrorsFailedError) as exc_info:
            run_pipeline(config, sources, engine_version="0.1.0")

        uncovered = [r for r in exc_info.value.records if r.trigger == "mask_error"]
        assert len(uncovered) == 1
        # No partial JSONL from the covered format_error remainder: a
        # fail-loud run publishes nothing durable.
        assert not Path(qpath).exists()
        assert not (tmp_path / "t.out.parquet").exists()


class TestNestedCellFaultsFailClosed:
    """F07 E1 (AT-E1-3): a cell the bounded reader refuses (a repeated key, a lone surrogate) is a
    `format_error` row error. The row is quarantined when opted in and the job fails when not."""

    _ROWS = [
        json.dumps({"contact": {"phone": "555-0100"}}),
        '{"contact": {"phone": "555-0200-LEAK", "phone": "555-0201-LEAK"}}',
        json.dumps({"contact": {"phone": "555-0300"}}),
    ]

    def _run(self, tmp_path: Path, quarantine: dict[str, Any] | None) -> Any:
        src = pa.table({"payload": pa.array(self._ROWS, type=pa.string())})
        src_path = _write_source(tmp_path, src)
        config = _nested_config(src_path, str(tmp_path / "t.out.parquet"), quarantine=quarantine)
        return run_pipeline(config, {"t": pq.read_table(src_path)}, engine_version="0.1.0")

    def test_without_quarantine_the_job_fails(self, tmp_path: Path) -> None:
        with pytest.raises(RowErrorsFailedError) as exc_info:
            self._run(tmp_path, None)
        assert [r.trigger for r in exc_info.value.records] == ["format_error"]
        assert "LEAK" not in str(exc_info.value)

    def test_with_quarantine_the_row_is_removed_from_the_main_output(self, tmp_path: Path) -> None:
        qpath = str(tmp_path / "quarantine.jsonl")
        result = self._run(
            tmp_path, {"enabled": True, "output_path": qpath, "triggers": ["format_error"]}
        )
        cells = result.outputs["t"].column("payload").to_pylist()
        assert len(cells) == 2
        assert all("LEAK" not in c for c in cells)
        assert all(json.loads(c)["contact"]["phone"] == "REDACTED" for c in cells)


# -- EXACT-PRODUCED-INTS E6b: a failed cell the column cannot hold is kept for quarantine --------

BIG = 2**53 + 1
_BIG_DIGITS = "9007199254740993"


def _int_corpus(tmp_path: Path) -> str:
    from tests._code_set_memo import customer_corpus

    return customer_corpus(tmp_path, ["101", "102"], ["A", "A"]).removeprefix("customer:")


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def _int_job(
    tmp_path: Path,
    values: list[int | None] | None = None,
    *,
    arrow: pa.DataType | None = None,
    quarantine: bool = True,
    mode: str = "full_frame",
    validators: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, pa.Table], Path]:
    table = pa.table(
        {"code": pa.array([101, BIG, None] if values is None else values, arrow or pa.int64())}
    )
    src = _write_source(tmp_path, table)
    qpath = tmp_path / "quarantine.jsonl"
    cfg = _code_set_config(
        src,
        str(tmp_path / "t.out.parquet"),
        _int_corpus(tmp_path),
        quarantine={"enabled": True, "output_path": str(qpath), "triggers": ["mask_error"]}
        if quarantine
        else None,
    )
    if validators:
        cfg["validators"] = validators
    return cfg, {"t": table}, qpath


class TestFailedIntegerCellFullFrame:
    def test_covered_row_is_quarantined_with_its_exact_integer(self, tmp_path: Path) -> None:
        cfg, sources, qpath = _int_job(tmp_path)
        result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        out = result.outputs["t"]
        assert out.schema.field("code").type == pa.string()
        assert out.column("code").to_pylist() == ["102", None]
        pq.write_table(out, tmp_path / "back.parquet")
        back = pq.read_table(tmp_path / "back.parquet")
        assert back.schema.field("code").type == pa.string()
        assert back.column("code").to_pylist() == ["102", None]
        entries = _jsonl(qpath)
        assert len(entries) == 1
        assert entries[0]["code"] == BIG and entries[0]["_source_table"] == "t"
        assert entries[0]["_quarantine_trigger"] == "mask_error"
        assert f'"code": {_BIG_DIGITS}' in qpath.read_text()
        assert result.quality_metrics["quarantine"]["total_quarantined"] == 1

    def test_uncovered_row_raises_before_any_publication(self, tmp_path: Path) -> None:
        cfg, sources, qpath = _int_job(tmp_path, quarantine=False)
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        [rec] = exc.value.records
        assert (rec.table, rec.column, rec.row_index, rec.trigger) == ("t", "code", 1, "mask_error")
        assert not (tmp_path / "t.out.parquet").exists() and not qpath.exists()
        assert _BIG_DIGITS not in str(exc.value)

    def test_unsigned_failed_cell_keeps_every_bit(self, tmp_path: Path) -> None:
        top = 2**64 - 1
        cfg, sources, qpath = _int_job(tmp_path, [101, top, None], arrow=pa.uint64())
        result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert result.outputs["t"].column("code").to_pylist() == ["102", None]
        assert _jsonl(qpath)[0]["code"] == top

    def test_repeated_runs_write_identical_bytes(self, tmp_path: Path) -> None:
        paths = []
        for n in (1, 2):
            root = tmp_path / f"r{n}"
            root.mkdir()
            cfg, sources, qpath = _int_job(root)
            res = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
            pq.write_table(res.outputs["t"], root / "t.out.parquet")
            paths.append((root / "t.out.parquet", qpath))
        assert paths[0][0].read_bytes() == paths[1][0].read_bytes()
        assert paths[0][1].read_bytes() == paths[1][1].read_bytes()

    def test_validator_failure_keeps_the_validator_trigger_and_the_exact_integer(
        self, tmp_path: Path
    ) -> None:
        cfg, sources, qpath = _int_job(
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
        entries = _jsonl(qpath)
        assert [e["_quarantine_trigger"] for e in entries] == ["validation_fail", "validation_fail"]
        assert entries[0]["code"] == BIG and entries[1]["code"] is None
        assert result.outputs["t"].column("code").to_pylist() == ["102"]
        assert result.quality_metrics["quarantine"]["total_quarantined"] == 2


def _two_code_tables(
    tmp_path: Path, *, second_values: list[int | None], hide_second: bool, mp: Any
) -> Any:
    from tests.unit.execution import _multi_table_support as mt

    corpus = _int_corpus(tmp_path)
    col = {
        "name": "code",
        "strategy": "code_set",
        "provider_config": {
            "code_set": "two_chapters",
            "chapter_preserve": True,
            "corpus_source": f"customer:{corpus}",
            "mode": "mask",
        },
    }
    first = pa.table({"code": pa.array([101, BIG, None], pa.int64())})
    second = pa.table({"code": pa.array(second_values, pa.int64())})
    cfg, sources = mt.build_job(
        tmp_path,
        {"t": ([dict(col)], first), "u": ([dict(col)], second)},
        extra={
            "quarantine": {
                "enabled": True,
                "output_path": str(tmp_path / "q.jsonl"),
                "triggers": ["mask_error"],
            }
        },
    )
    if hide_second:
        from decoy_engine.execution._strategies._code_set import CodeSetHandler

        real = CodeSetHandler.run

        def run(self: Any, df: Any, column: str, plan: Any, ctx: Any) -> Any:
            out = real(self, df, column, plan, ctx)
            if ctx.current_table == "u":
                ctx.row_errors.clear()
            return out

        mp.setattr(CodeSetHandler, "run", run)
    return run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")


class TestFailedCellsAreTableScoped:
    def test_each_table_recovers_by_its_own_records(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        result = _two_code_tables(
            tmp_path, second_values=[101, BIG, None], hide_second=False, mp=monkeypatch
        )
        assert result.outputs["t"].column("code").to_pylist() == ["102", None]
        assert result.outputs["u"].column("code").to_pylist() == ["102", None]

    def test_a_table_without_a_record_still_refuses(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from decoy_engine.execution._errors import ExecutionError

        with pytest.raises(ExecutionError) as exc:
            _two_code_tables(
                tmp_path, second_values=[101, BIG, None], hide_second=True, mp=monkeypatch
            )
        assert exc.value.code == "masked_output_not_convertible"


def _gated_job(tmp_path: Path, codes: list[int | None], flags: list[int]) -> Any:
    from tests.unit.execution import _multi_table_support as mt

    col = {
        "name": "code",
        "strategy": "code_set",
        "when": "flag == 1",
        "provider_config": {
            "code_set": "two_chapters",
            "chapter_preserve": True,
            "corpus_source": f"customer:{_int_corpus(tmp_path)}",
            "mode": "mask",
        },
    }
    table = pa.table({"code": pa.array(codes, pa.int64()), "flag": pa.array(flags, pa.int64())})
    # The plan is compiled from a text copy of the source, which admits the gate at compile time;
    # the run reads the integer table, so the runtime guard is what judges the gated merge.
    text = table.set_column(0, "code", pa.array([None if c is None else str(c) for c in codes]))
    cfg, sources = mt.build_job(
        tmp_path,
        {"t": ([col, {"name": "flag", "strategy": "passthrough"}], text)},
        extra={
            "quarantine": {
                "enabled": True,
                "output_path": str(tmp_path / "q.jsonl"),
                "triggers": ["mask_error"],
            }
        },
    )
    return cfg, {"t": table}


class TestFailedCellUnderAWhenGate:
    def test_gated_merge_recovers_with_noncontiguous_positions(self, tmp_path: Path) -> None:
        cfg, sources = _gated_job(tmp_path, [None, 101, BIG], [0, 1, 1])
        result = run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert result.outputs["t"].column("code").to_pylist() == [None, "102"]
        [entry] = _jsonl(tmp_path / "q.jsonl")
        assert entry["code"] == BIG and entry["flag"] == 1

    def test_a_good_unselected_integer_is_never_discarded(self, tmp_path: Path) -> None:
        from decoy_engine.execution._errors import ExecutionError

        cfg, sources = _gated_job(tmp_path, [55, 101, BIG], [0, 1, 1])
        with pytest.raises(ExecutionError) as exc:
            run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert exc.value.code == "gated_string_output_on_numeric_unsupported"
        assert not (tmp_path / "q.jsonl").exists()
        assert _BIG_DIGITS not in str(exc.value)


class TestTwoFailedColumnsOneRow:
    def test_one_entry_carries_both_exact_integers(self, tmp_path: Path) -> None:
        from tests.unit.execution import _multi_table_support as mt

        corpus = _int_corpus(tmp_path)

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
        [entry] = _jsonl(tmp_path / "q.jsonl")
        assert entry["a"] == BIG and entry["b"] == BIG + 2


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
            "corpus_source": f"customer:{_int_corpus(tmp_path)}",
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
        result = run(cfg, {"people": table}, quarantine_runtime=_local_runtime(tmp_path))
        assert result.outputs["people"].column("id").to_pylist() == ["r1", "r3"]
        [entry] = _jsonl(tmp_path / "q.jsonl")
        assert entry["id"] == "r2" and entry["code"] == BIG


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
                "corpus_source": f"customer:{_int_corpus(tmp_path)}",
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
        assert _BIG_DIGITS not in str(exc.value)


class TestAutoRouteRecovers:
    def test_the_default_auto_mode_recovers_a_small_job(self, tmp_path: Path) -> None:
        cfg, sources, qpath = _int_job(tmp_path)
        result = run_pipeline(cfg, sources, engine_version="0.1.0")
        assert result.outputs["t"].column("code").to_pylist() == ["102", None]
        assert _jsonl(qpath)[0]["code"] == BIG
