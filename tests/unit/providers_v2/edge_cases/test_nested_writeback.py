"""A nested faker rule on a date or datetime edge-case provider writes ISO text into the cell."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from decoy_engine._canonical import JsonNumber, strict_json_read, strict_json_write
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._strategies.nested._handler import NestedStrategyHandler
from decoy_engine.execution._strategies.nested._leaves import written_leaf
from decoy_engine.providers_v2 import register_faker_provider_v2
from decoy_engine.providers_v2._faker_adapter import _unregister_faker_provider_v2
from decoy_engine.providers_v2.edge_cases import EDGE_CASE_SPECS
from tests.unit.execution._nested_strategy_support import _FakeCtx, _seed

SPECS = {spec.provider: spec for spec in EDGE_CASE_SPECS}


def _run(provider: str, tmp_path: Path, **top: Any) -> Any:
    cells = [json.dumps({"v": f"real-{i}", "keep": i}) for i in range(40)]
    source = pa.table({"c": pa.array(cells, type=pa.string())})
    path = tmp_path / "t.parquet"
    pq.write_table(source, path)
    column = {
        "name": "c",
        "strategy": "nested",
        "namespace": "ns_nested",
        "provider_config": {
            "rules": [
                {
                    "target": "$.v",
                    "strategy": "faker",
                    "strategy_config": {"provider": provider},
                }
            ]
        },
    }
    config = PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {"t": {"type": "file", "format": "parquet", "path": str(path)}},
            "tables": [{"name": "t", "columns": [column]}],
            "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
            **top,
        }
    ).model_dump()
    return run_pipeline(config, sources={"t": source}, engine_version="edge-test")


def _cells(result: Any) -> list[Any]:
    return [json.loads(cell) for cell in result.outputs["t"].column("c").to_pylist()]


@pytest.mark.parametrize("provider", ["edge_case_date", "edge_case_datetime"])
def test_a_nested_temporal_rule_writes_iso_text(provider: str, tmp_path: Path) -> None:
    cells = _cells(_run(provider, tmp_path))
    written = {cell["v"] for cell in cells}
    assert [cell["keep"] for cell in cells] == list(range(40))
    assert all(isinstance(v, str) for v in written)
    if provider == "edge_case_date":
        assert written <= {value.isoformat() for value in SPECS[provider].values}
    else:
        assert all(pd.Timestamp(v).tzinfo is not None for v in written)
        assert all(v.endswith("+00:00") for v in written)


def test_a_date_and_an_aware_datetime_are_written_as_iso_text() -> None:
    assert written_leaf(date(2000, 2, 29)) == ("2000-02-29", True)
    offset = timezone(timedelta(hours=5))
    assert written_leaf(datetime(2000, 2, 29, 5, 0, tzinfo=offset)) == (
        "2000-02-29T00:00:00+00:00",
        True,
    )
    assert written_leaf(pd.Timestamp("2000-02-29", tz="UTC"))[0] == "2000-02-29T00:00:00+00:00"
    assert written_leaf(pd.NaT) == (None, True)


@pytest.mark.parametrize(
    "value",
    [
        datetime(2000, 2, 29),
        Decimal("1.5"),
        time(1, 2),
        timedelta(days=1),
        b"x",
        UUID(int=1),
        object(),
        {1: "x"},
        [UUID(int=1)],
        {"k": [date(2000, 1, 1), Decimal("1")]},
        np.datetime64("2000-01-01"),
        float("inf"),
    ],
)
def test_a_value_json_cannot_hold_fails_the_row_instead_of_raising(value: Any) -> None:
    assert written_leaf(value)[1] is False


def test_a_nested_container_output_is_written_with_its_dates_converted() -> None:
    value = {"a": [date(2000, 2, 29), 1, None, "x"], "b": (True, 1.5), "c": float("nan")}
    assert written_leaf(value) == (
        {"a": ["2000-02-29", 1, None, "x"], "b": [True, 1.5], "c": None},
        True,
    )


def test_numpy_scalars_are_written_as_their_python_values() -> None:
    for scalar, expected in [
        (np.int64(7), 7),
        (np.float64(1.5), 1.5),
        (np.bool_(True), True),
        (np.str_("x"), "x"),
    ]:
        out, ok = written_leaf(scalar)
        assert ok is True
        assert out == expected
        json.dumps(out)
    assert written_leaf(np.float64("inf"))[1] is False


def test_a_uuid_callback_fails_the_row_and_the_job_continues(tmp_path: Path) -> None:
    register_faker_provider_v2("synthetic_member_id", lambda fake: UUID(int=1))
    try:
        result = _run(
            "synthetic_member_id",
            tmp_path,
            quarantine={
                "enabled": True,
                "output_path": str(tmp_path / "quarantine.jsonl"),
                "triggers": ["mask_error"],
            },
        )
    finally:
        _unregister_faker_provider_v2("synthetic_member_id")
    assert result.outputs["t"].num_rows < 40
    assert "00000000-0000-0000-0000-000000000001" not in json.dumps(
        result.outputs["t"].column("c").to_pylist()
    )


class _FixedChild:
    """A child that answers every leaf with one fixed value."""

    def __init__(self, answer: Any) -> None:
        self.answer = answer

    def run(self, df: pd.DataFrame, column: str, plan: Any, ctx: Any) -> tuple[pd.DataFrame, list]:
        df[column] = pd.Series([self.answer] * len(df), index=df.index, dtype=object)
        return df, []


def _handler_run(answer: Any, monkeypatch: pytest.MonkeyPatch) -> tuple[str, Any]:
    import decoy_engine.execution._strategies as strat

    monkeypatch.setitem(strat.SCALAR_HANDLERS, "fixed_child", _FixedChild(answer))
    cell = '{"v": "secret-1"}'
    ctx: Any = _FakeCtx()
    config = {"target": "$.v", "strategy": "fixed_child"}
    out, _ = NestedStrategyHandler().run(pd.DataFrame({"data": [cell]}), "data", _seed(config), ctx)
    return out["data"].iloc[0], ctx


def _own_digit_limit(limit: int) -> Any:
    previous = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(limit)
    return previous


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(10**5000, id="int-over-the-digit-limit"),
        pytest.param(datetime.min.replace(tzinfo=timezone(timedelta(hours=1))), id="utc-overflow"),
        pytest.param(JsonNumber(None, "NaN"), id="json-number-nan"),
        pytest.param(UUID(int=1), id="uuid"),
    ],
)
def test_an_unwritable_child_output_fails_the_row_and_keeps_the_input(
    answer: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = _own_digit_limit(4300)
    try:
        text, ctx = _handler_run(answer, monkeypatch)
    finally:
        sys.set_int_max_str_digits(previous)
    assert text == '{"v": "secret-1"}'
    assert len(ctx.row_errors) == 1
    assert (
        ctx.row_errors[0].reason == "a nested child returned a value that cannot be written as JSON"
    )
    assert "secret-1" not in ctx.row_errors[0].reason


_LEAVES = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(10**5000), max_value=10**5000),
    st.floats(allow_nan=True, allow_infinity=True),
    st.text(),
    st.dates(),
    st.datetimes(timezones=st.timezones()),
    st.datetimes(),
    st.uuids(),
    st.decimals(allow_nan=True, allow_infinity=True),
    st.binary(),
    st.builds(JsonNumber, st.one_of(st.none(), st.integers(), st.floats()), st.text()),
)
_VALUES = st.recursive(
    _LEAVES,
    lambda inner: st.one_of(
        st.lists(inner, max_size=4), st.dictionaries(st.text(), inner, max_size=4)
    ),
    max_leaves=12,
)


@settings(max_examples=300, deadline=None)
@example(JsonNumber(None, "NaN"))
@example([JsonNumber(float("inf"), "Infinity")])
@example(10**20)
@given(_VALUES)
def test_written_leaf_never_raises_and_a_yes_is_valid_json(value: Any) -> None:
    out, ok = written_leaf(value)
    if not ok:
        return
    text = strict_json_write({"v": out})
    # The nested cell reader sets no integer digit limit, so the check reads back the same way.
    strict_json_read(text, non_finite="refuse", max_int_digits=None)
