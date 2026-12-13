"""ORACLE-SINK-LEAK S1: a failing oracle chunk reaches `chunk_result_sink` with its failed cells
null, never the source value. The sink is the caller's output being built, so a raw cell there is
a leak even though the iterator then raises."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution.chunked._row_error_clear import clear_failed_cells
from tests._column_shapes import INT_DECL
from tests._declared_schema import UNDECLARED_ON_PURPOSE_SETTINGS
from tests.native._chunked_bucket_perturb_support import bp_col
from tests.native._chunked_date_shift_support import (
    FORCE,
    ds_col,
    make_config,
    passthrough,
    run_outcome,
    source,
    with_force,
)
from tests.native._chunked_entry_support import NEEDS_COMPANION, force_oracle, force_whole_oracle

_SECRET = "PRIVATE-9071"


@pytest.fixture(autouse=True)
def _whole_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    force_whole_oracle(monkeypatch)


def _sink_cells(sink: list[Any], column: str) -> list[Any]:
    cells: list[Any] = []
    for result in sink:
        for table in result.outputs.values():
            cells.extend(table.column(column).to_pylist())
    return cells


def test_date_shift_format_error_cell_is_null_in_the_sink() -> None:
    chunk = with_force(source(["2020-01-02", _SECRET, "2020-03-04"]))
    outcome = run_outcome(make_config([ds_col(), passthrough("p"), force_oracle(FORCE)]), [chunk])
    assert isinstance(outcome.error, RowErrorsFailedError)
    assert outcome.ev[0].native_admitted is False
    cells = _sink_cells(outcome.sink, "d")
    assert _SECRET not in cells
    assert cells[1] is None
    assert outcome.out == []


@pytest.mark.parametrize("policy", ["fail", "null"])
def test_declared_integer_top_code_failed_cell_is_null_in_the_sink(policy: str) -> None:
    col = {
        "name": "v",
        "strategy": "top_code",
        "provider_config": {"cap": 89, "over_label": "90+"},
        **INT_DECL,
        "error_policy": policy,
    }
    chunk = pa.table({"v": pa.array(["5", _SECRET, "120"], pa.string())})
    config = make_config(
        [col, force_oracle(FORCE)], global_settings=dict(UNDECLARED_ON_PURPOSE_SETTINGS)
    )
    outcome = run_outcome(config, [with_force(chunk)])
    assert isinstance(outcome.error, RowErrorsFailedError), outcome.error
    assert outcome.ev[0].native_admitted is False
    assert outcome.out == []
    cells = _sink_cells(outcome.sink, "v")
    assert len(cells) == 3
    assert cells[1] is None
    assert _SECRET not in cells


def _native_leg(column: dict[str, Any], values: list[str | None]) -> Any:
    chunk = pa.table(
        {
            "d": pa.array(values, pa.string()),
            "p": pa.array(list(range(len(values))), pa.int64()),
        }
    )
    outcome = run_outcome(make_config([column, passthrough("p")]), [chunk])
    assert isinstance(outcome.error, RowErrorsFailedError), outcome.error
    assert outcome.ev[0].native_admitted is True
    assert outcome.out == []
    return outcome


@NEEDS_COMPANION
@pytest.mark.parametrize("kind", ["date_shift", "bucket_perturb"])
def test_native_failed_cell_is_null_in_the_sink(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    column = ds_col() if kind == "date_shift" else bp_col()
    outcome = _native_leg(column, ["2020-01-02", _SECRET, "2020-03-04"])
    cells = _sink_cells(outcome.sink, "d")
    assert len(cells) == 3
    assert cells[1] is None
    assert _SECRET not in cells


def test_clear_failed_cells_nulls_only_the_listed_positions() -> None:
    table = pa.table({"a": ["x", "y", "z"], "b": [1, 2, 3]})
    out = clear_failed_cells(table, {"a": [0, 2], "missing": [1], "b": []})
    assert out.column("a").to_pylist() == [None, "y", None]
    assert out.column("b").to_pylist() == [1, 2, 3]
    assert out.schema.field("a").nullable is True
    assert out.schema.field("a").type == table.schema.field("a").type
