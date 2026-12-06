"""GEN-PER-COLUMN S2a: a column the admission declines runs by its own function on the core.

V3 held values equal the whole-table route on the same head. V4 a held function sees the mapping
the whole-table loop gives it. V5 the bytes do not depend on batch size, partition, sink or rerun.
V8c a held column with no common type refuses without the value. V10 foreign keys through the
streamed columns of tables that hold columns. V16 the run record names the route that ran.
"""

from __future__ import annotations

import hashlib
import tempfile
import traceback
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from hypothesis import HealthCheck, given, seed, settings
from hypothesis import strategies as st

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.generation import _streamed, synthesize
from decoy_engine.generation.stream._route_report import read_generation_route
from tests.parity._fr0_support import partition_from_cuts
from tests.unit.generation.stream._held_support import (
    CONSTANT,
    DERIVED,
    FORMULA,
    GROUP,
    POOLED,
    SEQ,
    cells,
    legacy_calls,
    oracle,
    run,
    shape,
)
from tests.unit.generation.stream._support import ipc_bytes
from tests.unit.generation.stream.test_route_digests import (
    ADMITTED,
    HELD_COLUMNS,
    _position_fixture,
)
from tests.unit.generation.unique._gu_e2_support import cfg, ref, table

PROVIDER = {"name": "p", "type": "provider", "provider": "person_first_name"}


# V3 ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("sink", [False, True], ids=["resident", "sink"])
@pytest.mark.parametrize("code", sorted(HELD_COLUMNS))
def test_held_values_and_types_equal_the_whole_table_route(
    code: str, sink: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _position_fixture(code, "middle").config(tmp_path)
    expected = oracle(config)["t"]
    with legacy_calls(monkeypatch) as calls:
        result, tables = run(config, sink_dir=tmp_path / "out" if sink else None)
    assert calls == []
    assert result.mode == ("streamed" if sink else "resident")
    assert shape(tables["t"]) == shape(expected)
    assert cells(tables["t"]) == cells(expected)


def test_a_pooled_faker_and_a_provider_column_before_a_held_formula(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = cfg([table("t", 30, [POOLED, PROVIDER, FORMULA])])
    expected = oracle(config)["t"]
    with legacy_calls(monkeypatch) as calls:
        _, tables = run(config)
    assert calls == []
    assert shape(tables["t"]) == shape(expected)
    assert cells(tables["t"]) == cells(expected)


# V4 ---------------------------------------------------------------------------------------------
V4_COLUMNS = [
    {"name": "u", "type": "faker", "faker_type": "email", "unique": True},
    SEQ,
    GROUP,
    {"name": "f", "type": "formula", "formula": "1"},
    CONSTANT,
    {"name": "dv", "type": "derived", "expression": "id * 2"},
    {"name": "z", "type": "constant", "value": 9},
]
V4_HELD = ("u", "f", "dv")


def _record_turns(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, list[Any], list[str]]]:
    turns: list[tuple[str, list[Any], list[str]]] = []
    real = synthesize._generate_column

    def spy(col: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        generated = args[5]
        turns.append(
            (
                col["name"],
                [(k, list(v)) for k, v in generated.items()],
                [c["name"] for c in kwargs["siblings"]],
            )
        )
        return real(col, *args, **kwargs)

    monkeypatch.setattr(synthesize, "_generate_column", spy)
    return turns


def test_a_held_function_sees_the_mapping_the_whole_table_loop_gives_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = cfg([table("t", 30, V4_COLUMNS)])
    legacy_turns = _record_turns(monkeypatch)
    oracle(config)
    legacy_held = [t for t in legacy_turns if t[0] in V4_HELD]
    legacy_turns.clear()
    with legacy_calls(monkeypatch) as calls:
        run(config)
    core_held = [t for t in legacy_turns if t[0] in V4_HELD]
    assert calls == []
    assert [t[0] for t in core_held] == list(V4_HELD)
    assert core_held == legacy_held
    # The column after the last held one is in no mapping, and every column sees the full list.
    assert all("z" not in [k for k, _ in t[1]] for t in core_held)
    assert all(t[2] == [c["name"] for c in V4_COLUMNS] for t in core_held)


# V5 ---------------------------------------------------------------------------------------------
@st.composite
def _plans(draw: st.DrawFn) -> tuple[dict[str, Any], int, list[int]]:
    rows = draw(st.integers(1, 40))
    columns = [dict(c) for c in ADMITTED]
    columns[3] = {**columns[3], "null_probability": draw(st.sampled_from([0.0, 0.3]))}
    for code in draw(st.lists(st.sampled_from(sorted(HELD_COLUMNS)), unique=True, max_size=3)):
        reads, held = HELD_COLUMNS[code]
        first = (
            1 + max(i for i, c in enumerate(columns) if c["name"] in ("id", "g")) if reads else 0
        )
        columns.insert(draw(st.integers(first, len(columns))), {**held, "name": f"h_{code}"})
    cuts = draw(st.lists(st.integers(0, rows), max_size=4))
    return cfg([table("t", rows, columns)]), rows, cuts


def _digest(tables: dict[str, Any]) -> str:
    return hashlib.sha256(b"".join(ipc_bytes(tables[n]) for n in sorted(tables))).hexdigest()


@seed(20261206)
@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(_plans())
def test_the_bytes_do_not_depend_on_batch_size_partition_sink_or_rerun(
    plan: tuple[dict[str, Any], int, list[int]],
) -> None:
    config, rows, cuts = plan
    held = [
        c["name"] for c in config["tables"][0]["generate_columns"] if c["name"].startswith("h_")
    ]
    with mock.patch.object(_streamed, "_run_legacy", wraps=_streamed._run_legacy) as legacy:
        digests = {_digest(run(config, batch_rows=b)[1]) for b in (1, 7, 4096, rows)}
        partition = partition_from_cuts({"t": cuts})
        digests.add(_digest(run(config, batch_rows=7, partition=partition)[1]))
        digests.add(_digest(run(config)[1]))
        with tempfile.TemporaryDirectory() as tmp:
            result, tables = run(config, sink_dir=Path(tmp) / "out", batch_rows=7)
            digests.add(_digest(tables))
    assert len(digests) == 1
    assert legacy.call_count == 0
    assert result.mode == "streamed"
    assert [d.column for d in result.route.declines] == held


# V8c --------------------------------------------------------------------------------------------
SENTINEL = "review-sentinel"


def _mixed_values(monkeypatch: pytest.MonkeyPatch) -> None:
    real = synthesize._generate_column

    def spy(col: dict[str, Any], n: int, *args: Any, **kwargs: Any) -> Any:
        if col["name"] == "h":
            return [1, SENTINEL][:n]
        return real(col, n, *args, **kwargs)

    monkeypatch.setattr(synthesize, "_generate_column", spy)


def test_a_held_column_with_no_common_type_refuses_without_its_value(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _mixed_values(monkeypatch)
    config = cfg([table("t", 2, [SEQ, dict(FORMULA)])])
    with legacy_calls(monkeypatch) as calls, caplog.at_level("DEBUG"):
        with pytest.raises(ExecutionError) as caught:
            run(config)
    assert calls == []
    assert caught.value.code == reasons.runtime.GENERATION_VALUE_TYPE_MISMATCH
    text = "".join(traceback.format_exception(caught.value)) + caplog.text
    assert SENTINEL not in text
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None


def test_the_same_values_under_a_declared_type_keep_the_cast_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mixed_values(monkeypatch)
    config = cfg([table("t", 2, [SEQ, {**FORMULA, "output_type": "int"}])])
    with pytest.raises(ExecutionError) as caught:
        run(config)
    assert caught.value.code == reasons.runtime.OUTPUT_TYPE_CAST_FAILED


# V10 --------------------------------------------------------------------------------------------
def test_foreign_keys_run_through_the_streamed_columns_of_tables_that_hold_columns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = table(
        "p",
        10_001,
        [
            SEQ,
            {"name": "pv", "type": "faker", "faker_type": "first_name"},
            {
                "name": "hu",
                "type": "categorical",
                "categories": [f"c{i}" for i in range(10_001)],
                "unique": True,
            },
        ],
    )
    child = table(
        "c",
        30_000,
        [
            {"name": "cid", "type": "sequence", "start": 1},
            ref("pid", "p"),
            dict(FORMULA),
            {"name": "inh", "type": "inherit", "via": "pid", "column": "pv"},
        ],
    )
    config = cfg([parent, child])
    for sink in (None, tmp_path / "out"):
        with legacy_calls(monkeypatch) as calls:
            result, tables = run(config, sink_dir=sink, batch_rows=4096)
        assert calls == []
        assert result.mode == ("resident" if sink is None else "streamed")
        assert sorted(d.column for d in result.route.declines) == ["h", "hu"]
        keys = dict(
            zip(
                tables["p"].column("id").to_pylist(),
                tables["p"].column("pv").to_pylist(),
                strict=True,
            )
        )
        pids = tables["c"].column("pid").to_pylist()
        assert set(pids) <= set(keys)
        assert tables["c"].column("inh").to_pylist() == [keys[k] for k in pids]


# V16 --------------------------------------------------------------------------------------------
def _pipeline(columns: list[dict[str, Any]]) -> dict[str, Any]:
    return PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {},
            "tables": [{"name": "t", "row_count": 5, "generate_columns": columns}],
            "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
        }
    ).model_dump()


def _decline(column: str, code: str) -> dict[str, str]:
    return {"table": "t", "column": column, "code": code}


ID = {"name": "id", "type": "sequence", "start": 1, "step": 1}
ROUTE_CASES = {
    "no decline": ([ID], "resident", []),
    "held derived": ([ID, DERIVED], "resident", [_decline("d", "gen_legacy_derived")]),
    "two held": (
        [ID, FORMULA, DERIVED],
        "resident",
        [_decline("h", "gen_legacy_formula"), _decline("d", "gen_legacy_derived")],
    ),
    # Rule F: a table with no streamed column keeps the whole-table route.
    "only held": ([FORMULA], "legacy", [_decline("h", "gen_legacy_formula")]),
    # Rule E: a formula with references keeps it too.
    "formula references": (
        [
            {"name": "f", "type": "categorical", "categories": ["a", "b"]},
            {"name": "dep", "type": "formula", "formula": "f'{f}!'", "references": ["f"]},
        ],
        "legacy",
        [_decline("dep", "gen_legacy_formula")],
    ),
}


@pytest.mark.parametrize("case", sorted(ROUTE_CASES))
def test_the_run_record_names_the_route_that_ran(
    case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    columns, route, declines = ROUTE_CASES[case]
    with legacy_calls(monkeypatch) as calls:
        block = run_pipeline(_pipeline(columns), engine_version="gpc-s2a").quality_metrics[
            "generation_route"
        ]
    assert block == {"route": route, "declines": declines}
    assert len(calls) == (route == "legacy")
    assert read_generation_route(block).route == route


def test_a_sink_run_with_held_columns_reports_streamed_and_lists_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = cfg([table("t", 30, [SEQ, DERIVED, FORMULA])])
    with legacy_calls(monkeypatch) as calls:
        result, _ = run(config, sink_dir=tmp_path / "out")
    assert calls == []
    assert result.route.as_block() == {
        "route": "streamed",
        "declines": [_decline("d", "gen_legacy_derived"), _decline("h", "gen_legacy_formula")],
    }


def test_a_legacy_result_lists_every_decline(monkeypatch: pytest.MonkeyPatch) -> None:
    config = cfg([table("t", 30, [SEQ, DERIVED, {**FORMULA, "references": ["id"]}])])
    with legacy_calls(monkeypatch) as calls:
        result, _ = run(config)
    assert len(calls) == 1
    assert result.route.route == "legacy"
    assert [d.column for d in result.route.declines] == ["d", "h"]


def test_a_streamed_column_keeps_its_output_cast_beside_a_held_formula(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    x = {"name": "x", "type": "constant", "value": 12.3, "output_type": "decimal(2)"}
    config = cfg([table("t", 12, [SEQ, x, dict(FORMULA)])])
    expected = oracle(config)["t"]
    with legacy_calls(monkeypatch) as calls:
        _, tables = run(config)
    assert calls == []
    assert shape(tables["t"]) == shape(expected)
    assert cells(tables["t"])["x"] == cells(expected)["x"]
    assert tables["t"].column("x").to_pylist()[0] == Decimal("12.30")
