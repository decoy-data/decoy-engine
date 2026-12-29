"""A key stored as a Parquet decimal gets `hash`, as the same key stored as an integer does.

A decimal carries a key sign the way an integer does: its column name says key, or every value
is a whole number and the values look unique. An amount carries neither sign and keeps `redact`.
"""

from __future__ import annotations

import dataclasses
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest
import yaml

from decoy_engine.config import PipelineConfig
from decoy_engine.detection.types import ModelRef
from decoy_engine.execution import run_pipeline
from decoy_engine.profile import build_lazy_source
from decoy_engine.profiling import scan_sources, starter_config
from decoy_engine.profiling._model_pass import ModelHit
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


@pytest.mark.parametrize("extra", [KEY_FORMS["dec_12_2"], _decimals([None] * ROWS, 12, 2)])
def test_another_form_leaves_a_shared_text_key_as_it_was(tmp_path: Path, extra: pa.Array) -> None:
    text = pa.array([str(i) for i in KEYS])
    sources = {
        "customers": _write(tmp_path, "customers", pa.table({"customer_id": text}), "csv"),
        "orders": _write(tmp_path, "orders", pa.table({"customer_id": KEY_FORMS["int"]})),
        "old": _write(tmp_path, "old", pa.table({"customer_id": extra})),
    }
    (group,) = starter_config(scan_sources(sources)).shared_keys
    assert group.columns == (("customers", "customer_id"), ("orders", "customer_id"))


def test_the_places_of_an_empty_decimal_come_from_the_file_schema(tmp_path: Path) -> None:
    """A parent whose sampled rows are all empty still has its places, so it joins its child."""
    late = [None] * 100 + KEYS[100:]
    sources = {
        "customers": _write(
            tmp_path, "customers", pa.table({"customer_id": _decimals(late, 38, 10)})
        ),
        "orders": _write(tmp_path, "orders", pa.table({"CUSTOMER_ID": KEY_FORMS["dec_38_10"]})),
    }
    scan = scan_sources(sources, sample_rows=100)
    assert scan.tables[0].decimal_columns["customer_id"][:3] == (38, 10, False)
    (group,) = starter_config(scan).shared_keys
    assert group.columns == (("customers", "customer_id"), ("orders", "CUSTOMER_ID"))


@pytest.mark.parametrize(
    "sample", [{"sample_rows": 100}, {"sample_rows": 100, "strategy": "random"}]
)
@pytest.mark.parametrize("cents", [False, True])
def test_a_sample_scan_asks_the_whole_file_about_places(
    tmp_path: Path, sample: dict[str, Any], cents: bool
) -> None:
    values = [str(i) for i in KEYS[:100]] + [f"{i}.37" if cents else str(i) for i in KEYS[100:]]
    columns = {"amount": _decimals(values, 12, 2), "customer_id": _decimals(values, 12, 2)}
    source = _write(tmp_path, "t", pa.table(columns))
    started = starter_config(scan_sources({"t": source}, **sample))
    rules = {c["name"]: c["strategy"] for c in started.config["tables"][0]["columns"]}
    # A random sample of a file with cents can hold them, and then the values are no key either.
    assert rules == {"amount": "redact" if cents else "hash", "customer_id": "hash"}


@pytest.mark.parametrize("sample_rows", [ROWS, ROWS + 1, None])
def test_a_read_of_the_whole_file_can_say_it(tmp_path: Path, sample_rows: int | None) -> None:
    source = _write(tmp_path, "t", pa.table({"custno": KEY_FORMS["dec_38_10"]}))
    started = starter_config(scan_sources({"t": source}, sample_rows=sample_rows))
    assert started.suggestions[0].strategy == "hash"


def test_a_sample_is_enough_for_a_decimal_without_places(tmp_path: Path) -> None:
    source = _write(tmp_path, "t", pa.table({"custno": KEY_FORMS["dec_12_0"]}))
    started = starter_config(scan_sources({"t": source}, sample_rows=100))
    assert started.suggestions[0].strategy == "hash"


@pytest.mark.parametrize("form", ["int", "dec_12_0", "text"])
def test_a_kind_that_must_be_removed_is_in_no_shared_key(tmp_path: Path, form: str) -> None:
    codes = [100 + i % 800 for i in range(ROWS)]
    values = {
        "int": pa.array(codes, pa.int64()),
        "dec_12_0": _decimals(codes, 12, 0),
        "text": pa.array([str(c) for c in codes]),
    }[form]
    table = pa.table({"cvv_id": values})
    sources = {n: _write(tmp_path, n, table) for n in ("cards", "payments")}
    started = starter_config(scan_sources(sources))
    assert started.shared_keys == ()
    assert [t["columns"][0]["strategy"] for t in started.config["tables"]] == ["redact"] * 2


def _with_model_hit(tmp_path: Path, values: list[str], band: str) -> Any:
    """Three tables with one key; a classifier says `cvv` about the first."""
    table = pa.table({"customer_id": pa.array(values)})
    scan = scan_sources({n: _write(tmp_path, n, table) for n in ("a", "b", "c")})
    hit = ModelHit("classifier", "cvv", ModelRef("lgbm-v1", "0.1.0"), band, None)  # type: ignore[arg-type]
    flagged = dataclasses.replace(scan.tables[0], model_hits={"customer_id": (hit,)})
    return starter_config(dataclasses.replace(scan, tables=(flagged, *scan.tables[1:])))


@pytest.mark.parametrize("band", ["high", "review"])
def test_a_model_that_says_must_be_removed_ends_the_shared_key(tmp_path: Path, band: str) -> None:
    started = _with_model_hit(tmp_path, [f"row {i} here" for i in KEYS], band)
    (group,) = started.shared_keys
    assert group.columns == (("b", "customer_id"), ("c", "customer_id"))
    assert started.config["tables"][0]["columns"][0]["strategy"] == "redact"


def test_a_model_does_not_end_a_group_that_a_confident_regex_decided(tmp_path: Path) -> None:
    """The regex decides the column, as it does without a group, so the join stays."""
    started = _with_model_hit(tmp_path, [f"member-{i}-x" for i in KEYS], "high")
    (group,) = started.shared_keys
    assert [table for table, _ in group.columns] == ["a", "b", "c"]


def test_the_long_note_of_a_decimal_key_does_not_call_it_an_integer(tmp_path: Path) -> None:
    source = _write(tmp_path, "t", pa.table({"custno": KEY_FORMS["dec_38_10"]}))
    note = starter_config(scan_sources({"t": source})).notes[("t", "custno")]
    assert "stored as decimal numbers, every value the scan read is a whole number" in note
    assert "integer" not in note


def _two_files(tmp_path: Path, parquet: pa.Array, text: list[str]) -> Any:
    """A Parquet key and a CSV key whose names differ in case, so their namespaces differ."""
    sources = {
        "customers": _write(tmp_path, "customers", pa.table({"customer_id": parquet})),
        "orders": _write(tmp_path, "orders", pa.table({"CUSTOMER_ID": pa.array(text)}), "csv"),
    }
    return starter_config(scan_sources(sources))


_SIDES = {"customers": "customer_id", "orders": "CUSTOMER_ID"}


def _matched(config: dict[str, Any]) -> int:
    masked = _run(config, _SIDES)
    return len(set(masked["customers"]) & set(masked["orders"]))


def _one_namespace(config: dict[str, Any]) -> dict[str, Any]:
    """Give the CSV column the namespace of the Parquet column, as the note says."""
    columns = {t["name"]: t["columns"][0] for t in config["tables"]}
    columns["orders"]["namespace"] = columns["customers"]["namespace"]
    return columns["orders"]


def test_a_csv_key_shares_the_key_of_a_decimal_without_places(tmp_path: Path) -> None:
    started = _two_files(tmp_path, KEY_FORMS["dec_12_0"], [str(i) for i in KEYS])
    assert "same spelling" in started.notes[("customers", "customer_id")]
    assert _matched(started.config) == ROWS


@pytest.mark.parametrize(
    "parquet, spelled",
    [
        (KEY_FORMS["dec_12_2"], [f"{i}.00" for i in KEYS]),
        (
            pa.array([Decimal(i) for i in KEYS], pa.decimal256(40, 2)),
            [f"{i}.00" for i in KEYS],
        ),
    ],
    ids=["with_places", "too_wide_to_declare"],
)
def test_the_same_spelling_and_namespace_join_a_csv_key(
    tmp_path: Path, parquet: pa.Array, spelled: list[str]
) -> None:
    started = _two_files(tmp_path, parquet, spelled)
    note = started.notes[("customers", "customer_id")]
    assert "the same namespace" in note and "spell" in note
    assert _matched(started.config) == 0
    _one_namespace(started.config)
    assert _matched(started.config) == ROWS


@pytest.mark.parametrize("precision, scale", [(12, 2), (38, 10)])
def test_the_declaration_the_note_names_joins_a_csv_key_without_places(
    tmp_path: Path, precision: int, scale: int
) -> None:
    started = _two_files(tmp_path, _decimals(KEYS, precision, scale), [str(i) for i in KEYS])
    slot = ("customers", "customer_id")
    note = started.notes[slot]
    assert "logical_type: decimal" in note
    short = started.reasons[slot].short
    assert f"or declared decimal with scale {scale}" in short
    assert NoteKind.STAYS_NUMBER in started.reasons[slot].kinds
    orders = _one_namespace(started.config)
    assert _matched(started.config) == 0
    orders["logical_type"] = "decimal"
    orders["parse_format"] = yaml.safe_load(note.split("parse_format: ")[1].split("}")[0] + "}")
    assert orders["parse_format"]["scale"] == scale
    assert _matched(started.config) == ROWS


def _wide(values: list[Any], precision: int, scale: int) -> pa.Array:
    cells = [Decimal(v) for v in values]
    return pa.array(cells, pa.decimal256(precision, scale))


@pytest.mark.parametrize(
    "array, spelled",
    [
        (_wide(KEYS, 40, 2), [str(i) for i in KEYS]),
        (_decimals(list(range(1, 10)), 38, 37), [str(i) for i in range(1, 10)]),
    ],
    ids=["a_wide_type_with_small_values", "one_integer_digit"],
)
def test_the_declaration_is_offered_wherever_the_values_read_fit(
    tmp_path: Path, array: pa.Array, spelled: list[str]
) -> None:
    started = _two_files(tmp_path, array, spelled)
    note = started.notes[("customers", "customer_id")]
    orders = _one_namespace(started.config)
    orders["logical_type"] = "decimal"
    orders["parse_format"] = yaml.safe_load(note.split("parse_format: ")[1].split("}")[0] + "}")
    assert _matched(started.config) == len(spelled)


@pytest.mark.parametrize(
    "array",
    [_wide([10**37, *KEYS], 60, 2), _wide(KEYS, 40, 37), _wide(KEYS, 45, 40)],
    ids=["a_value_too_long", "too_many_places_for_the_values", "more_places_than_the_format"],
)
def test_no_declaration_is_offered_that_the_values_read_do_not_fit(
    tmp_path: Path, array: pa.Array
) -> None:
    source = _write(tmp_path, "customers", pa.table({"customer_id": array}))
    started = starter_config(scan_sources({"customers": source}))
    slot = ("customers", "customer_id")
    assert "logical_type" not in started.notes[slot] + started.reasons[slot].short
    assert "spelled the same" in started.reasons[slot].short


@pytest.mark.parametrize("array", [KEY_FORMS["dec_12_2"], _wide(KEYS, 45, 40)])
def test_the_note_gives_the_spelling_as_one_edit_that_is_enough(
    tmp_path: Path, array: pa.Array
) -> None:
    source = _write(tmp_path, "customers", pa.table({"customer_id": array}))
    note = starter_config(scan_sources({"customers": source})).notes[("customers", "customer_id")]
    example = "123." + "0" * array.type.scale
    assert (
        f"A CSV file joins when it holds each ID with that spelling, for example {example}." in note
    )
    assert "only if" not in note
