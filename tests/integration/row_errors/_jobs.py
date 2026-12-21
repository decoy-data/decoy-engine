"""Job builders shared by the E6b row-error integration cases: a code_set column that fails on an
integer no string column can sit beside, in full-frame, gated, multi-table and FK shapes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine.execution._pipeline import run_pipeline
from tests._declared_schema import declare_rest
from tests.integration.test_fk_sequential_row_error_leak import _faker_col, _fk_config
from tests.integration.test_row_errors_e2e import _code_set_config, _write_source

BIG = 2**53 + 1
BIG_DIGITS = "9007199254740993"


def int_corpus(tmp_path: Path) -> str:
    from tests._code_set_memo import customer_corpus

    return customer_corpus(tmp_path, ["101", "102"], ["A", "A"]).removeprefix("customer:")


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def int_job(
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
        int_corpus(tmp_path),
        quarantine={"enabled": True, "output_path": str(qpath), "triggers": ["mask_error"]}
        if quarantine
        else None,
    )
    if validators:
        cfg["validators"] = validators
    return cfg, {"t": table}, qpath


def two_code_tables(
    tmp_path: Path, *, second_values: list[int | None], hide_second: bool, mp: Any
) -> Any:
    from tests.unit.execution import _multi_table_support as mt

    corpus = int_corpus(tmp_path)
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


def gated_job(tmp_path: Path, codes: list[int | None], flags: list[int]) -> Any:
    from tests.unit.execution import _multi_table_support as mt

    col = {
        "name": "code",
        "strategy": "code_set",
        "when": "flag == 1",
        "provider_config": {
            "code_set": "two_chapters",
            "chapter_preserve": True,
            "corpus_source": f"customer:{int_corpus(tmp_path)}",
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


def int_fk_config(
    tmp_path: Path, *, quarantine: dict[str, Any] | None, derived_copy: bool = False
) -> dict[str, Any]:
    from tests._code_set_memo import customer_corpus

    corpus = customer_corpus(tmp_path, ["101", "102"], ["A", "A"])
    parent = pa.table(
        {
            "id": pa.array(["p0", "p1", "p2"], type=pa.string()),
            "code": pa.array([101, BIG, None], type=pa.int64()),
            **({"c": pa.array([0, 0, 0], type=pa.int64())} if derived_copy else {}),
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
    if derived_copy:  # a later node copies the failed column
        base["tables"][0]["columns"].append(
            {"name": "c", "strategy": "derived", "provider_config": {"expression": "code"}}
        )
    if quarantine is not None:
        base["quarantine"] = quarantine
    return declare_rest(base)
