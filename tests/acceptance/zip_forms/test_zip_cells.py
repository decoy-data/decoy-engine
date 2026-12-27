"""What a `geo_generalize` ZIP column writes for each kind of cell, on each route that runs it."""

from __future__ import annotations

import json
import logging
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError
from decoy_engine.execution import check_chunked_compatibility
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.transforms.zip_codes import read_zip5
from tests.acceptance.key_purposes._run import ROUTE_KWARGS, run

ROUTES = ("full_frame", "sequential")
CONFIG = {"type": "zip", "cascade": ["zip3", "state", "suppress"]}

# Source text -> output. The first block is the table of a user's report.
TEXT_CELLS: dict[str, str] = {
    "60601": "606",
    "60601-1234": "606",
    "606011234": "606",
    "02134": "021",
    "2134": "",
    "3601": "",
    "12": "",
    "60601 1234": "606",
    " 60601 ": "606",
    "60601\t": "606",
    "03601": "",
    "602": "",
    "021341": "",
    "6060112": "",
    "21341234": "",
    "6065551234": "",
    "60601-": "",
    "60601-12": "",
    "60601--1234": "",
    "60601.0": "",
    "2134.0": "",
    "-60601": "",
    "IL 60601": "",
    "60601 IL": "",
    "K1A 0B1": "",
    "H2X 1Y4": "",
    "SW1A 1AA": "",
    "unknown": "",
    "nan": "",
    "\uff16\uff10\uff16\uff10\uff11": "",  # full-width digits
    "\u0666\u0660\u0666\u0660\u0661": "",  # Arabic-Indic digits
}
# `03601` is a ZIP code in a small area: empty, but not counted as unreadable.
UNREADABLE = [text for text, out in TEXT_CELLS.items() if not out and text != "03601"]


def _masked(folder: Path, cells: pa.Array, route: str = "full_frame", **config: Any) -> Any:
    column = {"name": "zip", "strategy": "geo_generalize", "provider_config": {**CONFIG, **config}}
    return run(folder, {"t": (pa.table({"zip": cells}), [column])}, **dict(ROUTE_KWARGS[route]))


def _counted(result: Any) -> list[tuple[str, dict[str, Any]]]:
    code = "geo_generalize_zip_unreadable"
    return [(w.column, dict(w.detail)) for w in result.warnings if w.code == code]


@pytest.mark.parametrize("route", ROUTES)
def test_each_text_cell(route: str, tmp_path: Path) -> None:
    result = _masked(tmp_path, pa.array(list(TEXT_CELLS), pa.string()), route)
    out = result.outputs["t"]["zip"].to_pylist()
    assert dict(zip(TEXT_CELLS, out, strict=True)) == TEXT_CELLS
    assert _counted(result) == [("zip", {"table": "t", "rows": len(UNREADABLE)})]


NUMBER_CELLS = {60601: "606", 606011234: "606", 2134: "", 3601: "", 606: "", 12: "", 0: "", -7: ""}


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("kind", ["int64", "int64_null", "double", "decimal"])
def test_each_number_cell_reads_as_its_text_does(kind: str, route: str, tmp_path: Path) -> None:
    values: list[Any] = list(NUMBER_CELLS)
    cells = {
        "int64": lambda: pa.array(values, pa.int64()),
        "int64_null": lambda: pa.array([*values, None], pa.int64()),
        "double": lambda: pa.array([float(v) for v in values], pa.float64()),
        "decimal": lambda: pa.array([Decimal(v) for v in values], pa.decimal128(12, 0)),
    }[kind]()
    result = _masked(tmp_path, cells, route)
    out = result.outputs["t"]["zip"].to_pylist()[: len(values)]
    assert dict(zip(values, out, strict=True)) == NUMBER_CELLS
    assert _counted(result) == [("zip", {"table": "t", "rows": 6})]


@pytest.mark.parametrize("value", [60601.5, float("inf"), 1e300])
def test_a_number_that_is_not_a_whole_zip_is_empty(value: float, tmp_path: Path) -> None:
    result = _masked(tmp_path, pa.array([value]))
    assert result.outputs["t"]["zip"].to_pylist() == [""]
    assert _counted(result) == [("zip", {"table": "t", "rows": 1})]


@pytest.mark.parametrize("route", ROUTES)
def test_blank_and_null_cells_are_empty_and_not_counted(route: str, tmp_path: Path) -> None:
    result = _masked(tmp_path, pa.array(["60601", None, "", "  "], pa.string()), route)
    assert [v or "" for v in result.outputs["t"]["zip"].to_pylist()] == ["606", "", "", ""]
    assert _counted(result) == []


def test_unreadable_cells_never_reach_a_threshold(tmp_path: Path) -> None:
    """Many equal bad cells are no group: they stay out of every level, `zip5` included."""
    cells = pa.array(["12"] * 5 + ["2134"] * 5 + ["60601"] * 5)
    result = _masked(tmp_path, cells, cascade=["zip5", "zip3", "state", "suppress"], k_threshold=5)
    assert result.outputs["t"]["zip"].to_pylist() == [""] * 10 + ["60601"] * 5


def test_nested_child_follows_the_same_rule(tmp_path: Path) -> None:
    source = pa.table({"doc": [json.dumps({"zip": text}) for text in TEXT_CELLS]})
    column = {
        "name": "doc",
        "strategy": "nested",
        "provider_config": {
            "target": "$.zip",
            "strategy": "geo_generalize",
            "strategy_config": CONFIG,
        },
    }
    result = run(tmp_path, {"t": (source, [column])}, **dict(ROUTE_KWARGS["full_frame"]))
    out = [json.loads(doc)["zip"] for doc in result.outputs["t"]["doc"].to_pylist()]
    assert dict(zip(TEXT_CELLS, out, strict=True)) == TEXT_CELLS
    assert sum(detail["rows"] for _, detail in _counted(result)) == len(UNREADABLE)


def test_a_nested_warning_names_its_own_column(tmp_path: Path) -> None:
    """Every child warning, here the ZIP count and the cascade count, for two nested columns."""
    source = pa.table(
        {
            "home": [json.dumps({"zip": z}) for z in ("bad", "60601", "60602", "03601")],
            "work": [json.dumps({"zip": z}) for z in ("bad", "12", "03601", "05901")],
        }
    )
    config = {"target": "$.zip", "strategy": "geo_generalize", "strategy_config": CONFIG}
    columns = [
        {"name": name, "strategy": "nested", "provider_config": config} for name in ("home", "work")
    ]
    result = run(tmp_path, {"t": (source, columns)}, **dict(ROUTE_KWARGS["full_frame"]))
    assert _counted(result) == [
        ("home", {"table": "t", "rows": 1}),
        ("work", {"table": "t", "rows": 2}),
    ]
    cascade = {
        w.column: w.detail["rows_suppressed"]
        for w in result.warnings
        if w.code == "geo_generalize_cascade"
    }
    assert cascade == {"home": 1, "work": 2}


def test_a_decimal_zip_does_not_depend_on_the_decimal_context() -> None:
    with localcontext() as context:
        context.prec = 4
        assert read_zip5(Decimal("60601")) == "60601"
        assert read_zip5(Decimal("60601.5")) is None


def test_the_chunked_route_refuses_the_strategy(tmp_path: Path) -> None:
    config = {
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "zip", "strategy": "geo_generalize", "provider_config": CONFIG}
                ],
            }
        ]
    }
    with pytest.raises(PlanCompileError) as caught:
        check_chunked_compatibility(config, table="t", registry=get_default_registry())
    assert caught.value.code == "strategy_not_chunk_safe"


def test_no_blocked_prefix_is_written(tmp_path: Path) -> None:
    """All 1,000 prefixes: exactly those with more than 20,000 people, and not withheld before."""
    prefixes = [f"{n:03d}" for n in range(1000)]
    result = _masked(tmp_path, pa.array([f"{p}01" for p in prefixes]), cascade=["zip3", "suppress"])
    out = result.outputs["t"]["zip"].to_pylist()
    assert all(value in ("", prefix) for value, prefix in zip(out, prefixes, strict=True))
    empty = {prefix for value, prefix in zip(out, prefixes, strict=True) if not value}
    assert len(empty) == 129
    assert empty >= {"036", "059", "102", "202", "369", "753", "772", "893"}  # small
    assert empty >= {"063", "790", "830", "831", "890"}  # small in the 2000 Census
    assert empty >= {"000", "090", "340", "962", "969"}  # no census count
    assert _counted(result) == []


def test_the_warning_and_the_log_hold_no_value(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        result = _masked(tmp_path, pa.array(["K9Z 7Q7", "98989898"]))
    said = caplog.text + repr(result.warnings)
    assert "K9Z" not in said and "98989898" not in said
