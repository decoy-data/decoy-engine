"""A key stored as a Parquet decimal gets `hash`, as the same key stored as an integer does.

A decimal carries a key sign the way an integer does: its column name says key, or every value
is a whole number and the values look unique. An amount carries neither sign and keeps `redact`.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.profile import build_lazy_source
from decoy_engine.profiling import scan_sources, starter_config
from decoy_engine.profiling.starter import NoteKind

ROWS = 1500
KEYS = list(range(1, ROWS + 1))
HOLED = [None if i % 50 == 0 else i for i in KEYS]


def _decimals(values: list[Any], precision: int, scale: int) -> pa.Array:
    cells = [None if v is None else Decimal(v) for v in values]
    return pa.array(cells, pa.decimal128(precision, scale))


def _floats(values: list[Any]) -> pa.Array:
    return pa.array([None if v is None else float(v) for v in values], pa.float64())


KEY_FORMS = {
    "int": pa.array(KEYS, pa.int64()),
    "int_holed": pa.array(HOLED, pa.int64()),
    "dec_12_0": _decimals(KEYS, 12, 0),
    "dec_12_2": _decimals(KEYS, 12, 2),
    "dec_38_10": _decimals(KEYS, 38, 10),
    "dec_38_10_holed": _decimals(HOLED, 38, 10),
}


def _write(root: Path, name: str, table: pa.Table, fmt: str = "parquet") -> dict[str, Any]:
    path = root / f"{name}.{fmt}"
    source = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "csv":
        pacsv.write_csv(table, path)
        return {**source, "has_header": True}
    pq.write_table(table, path)
    return source


def _rules(tmp_path: Path, columns: dict[str, pa.Array]) -> dict[str, str]:
    started = starter_config(scan_sources({"t": _write(tmp_path, "t", pa.table(columns))}))
    return {c["name"]: c["strategy"] for c in started.config["tables"][0]["columns"]}


@pytest.mark.parametrize("name", ["customer_id", "custno"], ids=["key_name", "unique_values"])
@pytest.mark.parametrize("form", KEY_FORMS)
def test_a_key_is_hashed_in_each_whole_number_form(tmp_path: Path, form: str, name: str) -> None:
    assert _rules(tmp_path, {name: KEY_FORMS[form]}) == {name: "hash"}


@pytest.mark.parametrize("scale", [0, 2, 10])
def test_a_unique_whole_decimal_is_one_whatever_its_scale(tmp_path: Path, scale: int) -> None:
    columns = {"custno": _decimals(KEYS, 28, scale)}
    started = starter_config(scan_sources({"t": _write(tmp_path, "t", pa.table(columns))}))
    assert started.suggestions[0].decided_by == "integer_key"


def test_a_decimal_with_a_fraction_is_hashed_only_by_its_name(tmp_path: Path) -> None:
    fraction = _decimals([f"{i}.25" for i in KEYS], 12, 2)
    assert _rules(tmp_path, {"part_id": fraction, "price": fraction}) == {
        "part_id": "hash",
        "price": "redact",
    }


def test_one_fraction_ends_the_unique_value_sign(tmp_path: Path) -> None:
    values = [str(i) for i in KEYS[:-1]] + ["0.50"]
    assert _rules(tmp_path, {"custno": _decimals(values, 12, 2)}) == {"custno": "redact"}


@pytest.mark.parametrize(
    "amounts",
    [
        _decimals([f"{i}.37" for i in KEYS], 12, 2),
        _decimals([i % 40 for i in KEYS], 38, 10),
        _decimals([None] * ROWS, 12, 2),
        _floats([i + 0.5 for i in KEYS]),
        _floats(KEYS),
        _floats(HOLED),
    ],
    ids=["cents", "repeated_whole", "empty", "float", "whole_float", "holed_float"],
)
def test_a_column_without_a_key_sign_keeps_redact(tmp_path: Path, amounts: pa.Array) -> None:
    assert _rules(tmp_path, {"amount": amounts}) == {"amount": "redact"}


@pytest.mark.parametrize("values", [KEYS, HOLED], ids=["full", "holed"])
def test_a_float_key_keeps_redact_because_hash_cannot_read_it(
    tmp_path: Path, values: list[Any]
) -> None:
    assert _rules(tmp_path, {"customer_id": _floats(values)}) == {"customer_id": "redact"}


def _run(config: dict[str, Any], column: dict[str, str]) -> dict[str, list[Any]]:
    """The masked key column of each table, from a real run of `config`."""
    config = PipelineConfig.model_validate(config).model_dump()
    sources = {n: build_lazy_source(n, spec) for n, spec in config["sources"].items()}
    out = run_pipeline(config, sources=sources, engine_version="test").outputs
    return {n: out[n][column[n]].to_pylist() for n in column}


def _linked(
    root: Path, parent: pa.Array, child: pa.Array, *, child_name: str = "CUSTOMER_ID"
) -> Any:
    """Two files with one key: 1500 parents, and each one twice in the child."""
    again = pa.concat_arrays([child, child])
    return starter_config(
        scan_sources(
            {
                "customers": _write(root, "customers", pa.table({"customer_id": parent})),
                "orders": _write(root, "orders", pa.table({child_name: again})),
            }
        )
    )


@pytest.mark.parametrize(
    "parent, child",
    [
        (KEY_FORMS["dec_38_10"], KEY_FORMS["dec_38_10"]),
        (KEY_FORMS["dec_12_2"], KEY_FORMS["dec_12_2"]),
        (KEY_FORMS["dec_12_0"], KEY_FORMS["int"]),
    ],
    ids=["38_10", "12_2", "12_0_and_int"],
)
def test_linked_decimal_keys_stay_unique_and_join(
    tmp_path: Path, parent: pa.Array, child: pa.Array
) -> None:
    started = _linked(tmp_path, parent, child)
    masked = _run(started.config, {"customers": "customer_id", "orders": "CUSTOMER_ID"})
    parents, children = masked["customers"], masked["orders"]
    assert len(set(parents)) == len(set(children)) == ROWS
    assert sum(c in set(parents) for c in children) == 2 * ROWS
    assert [g.columns for g in started.shared_keys] == [
        (("customers", "customer_id"), ("orders", "CUSTOMER_ID"))
    ]


@pytest.mark.parametrize(
    "other",
    [_decimals(KEYS, 12, 4), KEY_FORMS["int"]],
    ids=["another_scale", "an_integer"],
)
def test_keys_that_are_written_in_two_ways_are_no_shared_key(
    tmp_path: Path, other: pa.Array
) -> None:
    started = _linked(tmp_path, KEY_FORMS["dec_12_2"], other)
    assert started.shared_keys == ()


@pytest.mark.parametrize("extra", [KEY_FORMS["dec_12_2"], _decimals([None] * ROWS, 12, 0)])
def test_another_form_leaves_a_shared_text_key_as_it_was(tmp_path: Path, extra: pa.Array) -> None:
    text = pa.array([str(i) for i in KEYS])
    sources = {
        "customers": _write(tmp_path, "customers", pa.table({"customer_id": text}), "csv"),
        "orders": _write(tmp_path, "orders", pa.table({"customer_id": KEY_FORMS["int"]})),
        "old": _write(tmp_path, "old", pa.table({"customer_id": extra})),
    }
    (group,) = starter_config(scan_sources(sources)).shared_keys
    assert group.columns == (("customers", "customer_id"), ("orders", "customer_id"))


def test_a_csv_key_joins_a_decimal_key_with_the_edit_the_note_names(tmp_path: Path) -> None:
    sources = {
        "customers": _write(
            tmp_path, "customers", pa.table({"customer_id": KEY_FORMS["dec_12_2"]})
        ),
        "orders": _write(
            tmp_path, "orders", pa.table({"customer_id": pa.array(KEYS, pa.int64())}), "csv"
        ),
    }
    started = starter_config(scan_sources(sources))
    slot = ("customers", "customer_id")
    assert started.shared_keys == ()
    assert "logical_type: decimal" in started.reasons[slot].short
    assert NoteKind.STAYS_NUMBER in started.reasons[slot].kinds
    edit = "logical_type: decimal and parse_format: {id: decimal/plain/v1, precision: 38, scale: N}"
    assert edit in started.notes[slot]
    column = {"customers": "customer_id", "orders": "customer_id"}
    before = _run(started.config, column)
    assert not set(before["customers"]) & set(before["orders"])

    (orders,) = [t for t in started.config["tables"] if t["name"] == "orders"]
    orders["columns"][0]["logical_type"] = "decimal"
    orders["columns"][0]["parse_format"] = {"id": "decimal/plain/v1", "precision": 38, "scale": 2}
    after = _run(started.config, column)
    assert after["customers"] == before["customers"]
    assert after["orders"] == after["customers"]
    assert len(set(after["orders"])) == ROWS
