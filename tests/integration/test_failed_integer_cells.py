"""EXACT-PRODUCED-INTS E6b: a failed integer cell a produced column cannot hold beside its
neighbours reaches quarantine with its exact value, on the full-frame, sequential and gated routes.

The cell lives only in the private per-run store; every public result, error and envelope is
checked value-free here.
"""

from __future__ import annotations

import json
import pickle
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution._pipeline import run_pipeline
from tests._declared_schema import declare_rest
from tests._routing_overrides import override_routing
from tests.integration.test_fk_sequential_row_error_leak import (
    _faker_col,
    _fk_config,
    _sources,
)
from tests.integration.test_row_errors_e2e import _code_set_config, _write_source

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


# -- the sequential route ---------------------------------------------------------------------


def _int_fk_config(tmp_path: Path, *, quarantine: dict[str, Any] | None) -> dict[str, Any]:
    from tests._code_set_memo import customer_corpus

    corpus = customer_corpus(tmp_path, ["101", "102"], ["A", "A"])
    parent = pa.table(
        {
            "id": pa.array(["p0", "p1", "p2"], type=pa.string()),
            "code": pa.array([101, BIG, None], type=pa.int64()),
        }
    )
    base = _fk_config(tmp_path)
    parent_src = _write_source(tmp_path, parent, "parent")
    base["sources"]["parent"]["path"] = parent_src
    child_src = _write_source(
        tmp_path,
        pa.table(
            {
                "id": pa.array(["c0", "c1", "c2"], type=pa.string()),
                "parent_id": pa.array(["p0", "p1", "p2"], type=pa.string()),
            }
        ),
        "child",
    )
    base["sources"]["child"]["path"] = child_src
    base["tables"][0]["columns"] = [
        _faker_col("id", "parent_ns"),
        {
            "name": "code",
            "strategy": "code_set",
            "provider_config": {
                "code_set": "two_chapters",
                "chapter_preserve": True,
                "corpus_source": corpus,
                "mode": "mask",
            },
        },
    ]
    if quarantine is not None:
        base["quarantine"] = quarantine
    return declare_rest(base)


class TestSequentialFailedIntegerCell:
    @override_routing(byte_estimate=False)
    def test_covered_row_is_quarantined_with_its_exact_integer(self, tmp_path: Path) -> None:
        qpath = tmp_path / "quarantine.jsonl"
        config = _int_fk_config(
            tmp_path,
            quarantine={"enabled": True, "output_path": str(qpath), "triggers": ["mask_error"]},
        )
        sink = ParquetTransactionalSink(tmp_path / "out")
        result = run_pipeline(config, _sources(config), engine_version="0.1.0", sink=sink)
        assert result.quality_metrics["execution"]["execution_mode"] == "sequential"
        out = pq.read_table(tmp_path / "out" / "parent.parquet")
        assert out.schema.field("code").type == pa.string()
        assert out.column("code").to_pylist() == ["102", None]
        [entry] = [json.loads(x) for x in qpath.read_text().splitlines()]
        assert entry["code"] == BIG and entry["_source_table"] == "parent"
        assert "9007199254740993" in qpath.read_text()

    @override_routing(byte_estimate=False)
    def test_uncovered_row_publishes_nothing(self, tmp_path: Path) -> None:
        config = _int_fk_config(tmp_path, quarantine=None)
        target = tmp_path / "out2"
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(
                config,
                _sources(config),
                engine_version="0.1.0",
                sink=ParquetTransactionalSink(target),
            )
        [rec] = [r for r in exc.value.records if r.table == "parent"]
        assert (rec.column, rec.row_index, rec.trigger) == ("code", 1, "mask_error")
        assert not target.exists()
        assert "9007199254740993" not in str(exc.value)


# -- the uncovered failure survives pickle ------------------------------------------------------


def _round_trip(exc: RowErrorsFailedError) -> BaseException:
    return pickle.loads(pickle.dumps(exc))  # noqa: S301 - the test builds the exception


def _same_failure(exc: RowErrorsFailedError) -> None:
    back = _round_trip(exc)
    assert type(back) is RowErrorsFailedError
    assert back.records == exc.records and back.records
    assert back.summary == exc.summary
    assert back.summaries_by_table == exc.summaries_by_table
    assert str(back) == str(exc)
    assert _BIG_DIGITS not in pickle.dumps(exc).decode("latin-1")


class TestRowErrorsFailedErrorPickles:
    def test_a_full_frame_failure_round_trips(self, tmp_path: Path) -> None:
        cfg, sources, _q = _int_job(tmp_path, quarantine=False)
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(cfg, sources, engine_version="0.1.0", execution_mode="full_frame")
        assert exc.value.summaries_by_table is not None
        _same_failure(exc.value)

    @override_routing(byte_estimate=False)
    def test_a_sequential_failure_round_trips(self, tmp_path: Path) -> None:
        config = _int_fk_config(tmp_path, quarantine=None)
        with pytest.raises(RowErrorsFailedError) as exc:
            run_pipeline(
                config,
                _sources(config),
                engine_version="0.1.0",
                sink=ParquetTransactionalSink(tmp_path / "out3"),
            )
        _same_failure(exc.value)
