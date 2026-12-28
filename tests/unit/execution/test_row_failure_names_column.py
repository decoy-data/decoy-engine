"""A run that stops on a value names the table and column, on the error and on its reason record."""

from __future__ import annotations

import pickle
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.errors import DecoyError, RowErrorsFailedError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import DeclaredCastValueError, StrategyError
from decoy_engine.reason_adapter import reason_from_exception
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, build_config, with_an_edge

CELL = "not-a-date"
SHIFT = {
    "name": "dob",
    "strategy": "date_shift",
    "namespace": "d",
    "provider_config": {"date_format": "%Y-%m-%d", "min_days": 1, "max_days": 3},
}
FPE = {
    "name": "mrn",
    "strategy": "fpe",
    "namespace": "m",
    "provider_config": {"charset": "digits"},
}


def _stop(
    folder: Path, values: list[str], column: dict[str, Any], route: str = "full_frame"
) -> DecoyError:
    tables = {"patients": (pa.table({column["name"]: values}), [column])}
    kwargs = dict(ROUTE_KWARGS[route])
    with_an_edge(tables, kwargs)
    config = build_config(folder, tables, relationships=kwargs.pop("relationships", []))
    with pytest.raises(DecoyError) as caught:
        run_pipeline(
            PipelineConfig.model_validate(config).model_dump(),
            sources={name: table for name, (table, _) in tables.items()},
            engine_version="t",
            key_provider=THROWAWAY_KEY_PROVIDER,
            **kwargs,
        )
    return caught.value


def _assert_located(error: DecoyError, column: str, folder: Path) -> None:
    for exc in (error, pickle.loads(pickle.dumps(error))):  # noqa: S301
        assert (exc.table, exc.column) == ("patients", column)  # type: ignore[attr-defined]
    record = reason_from_exception(error)
    assert record.context.object_ref == f"patients.{column}"
    text = f"{error} {record.to_payload()}"
    assert CELL not in text and str(folder) not in text


@pytest.mark.parametrize("route", ["full_frame", "sequential", "chunked"])
def test_a_bad_date_names_its_column(route: str, tmp_path: Path) -> None:
    error = _stop(tmp_path, ["2020-01-01", CELL], SHIFT, route)
    assert isinstance(error, RowErrorsFailedError)
    _assert_located(error, "dob", tmp_path)


@pytest.mark.parametrize("route", ["full_frame", "sequential"])
def test_a_value_the_cipher_refuses_names_its_column(route: str, tmp_path: Path) -> None:
    error = _stop(tmp_path, ["1000001", "  "], FPE, route)
    assert isinstance(error, StrategyError)
    _assert_located(error, "mrn", tmp_path)


@pytest.mark.parametrize(
    ("column", "values"),
    [
        (
            {
                "name": "dob",
                "strategy": "hash",
                "namespace": "d",
                "logical_type": "date",
                "parse_format": {"id": "date/iso8601/v1"},
            },
            ["2020-01-01", CELL],
        ),
        (
            {
                "name": "mrn",
                "strategy": "hash",
                "namespace": "m",
                "logical_type": "integer",
                "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
            },
            ["1", ""],
        ),
    ],
    ids=["declared-date", "blank-declared-integer"],
)
def test_a_declared_cast_failure_names_its_column(
    column: dict[str, Any], values: list[str], tmp_path: Path
) -> None:
    error = _stop(tmp_path, values, column)
    assert isinstance(error, DeclaredCastValueError)
    _assert_located(error, column["name"], tmp_path)


def test_a_name_that_reads_as_a_path_is_left_out(tmp_path: Path) -> None:
    record = type("Record", (), {})
    one = record()
    one.table, one.column, one.trigger = "/srv/secret", "dob", "format_error"
    error = RowErrorsFailedError((one,))
    assert (error.table, error.column) == (None, "dob")
    assert reason_from_exception(error).context.object_ref is None


def test_several_failing_columns_name_the_first_in_order() -> None:
    record = type("Record", (), {})
    records = []
    for table, column in (("b", "z"), ("a", "y"), ("a", "x")):
        one = record()
        one.table, one.column, one.trigger = table, column, "format_error"
        records.append(one)
    error = RowErrorsFailedError(tuple(records))
    assert (error.table, error.column) == ("a", "x")
