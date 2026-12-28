"""A declared whole-number column of a Parquet file masks and joins like the same CSV column."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.profile import build_lazy_source, profile_source
from tests.acceptance.read_as_text._job import (
    IDS,
    ROUTES,
    STORED,
    digits,
    run,
    validated,
    write,
)

RULES: dict[str, dict[str, Any]] = {
    "hash": {"strategy": "hash", "namespace": "ids"},
    "faker": {"strategy": "faker", "provider": "person_email", "namespace": "ids"},
    "fpe": {"strategy": "fpe", "namespace": "ids"},
    "truncate": {"strategy": "truncate", "provider_config": {"length": 3}},
    "passthrough": {"strategy": "passthrough"},
}


def _pair(folder: Path, parent_fmt: str, child_fmt: str, rule: dict[str, Any]) -> dict[str, Any]:
    """Customers and their orders. The formats decide whether an ID is stored as a number."""
    folder.mkdir()
    numbers = pa.array(IDS, pa.int64())
    keys = numbers.drop_null().unique()

    def ids(values: pa.Array, fmt: str) -> pa.Array:
        return values if fmt == "parquet" else digits(values)

    parent = pa.table(
        {"cust_id": ids(keys, parent_fmt), "who": [f"w{i}" for i in range(len(keys))]}
    )
    child = pa.table(
        {"cust_id": ids(numbers, child_fmt), "item": [f"i{i}" for i in range(len(numbers))]}
    )
    sources = {
        "customers": write(folder / f"customers.{parent_fmt}", parent),
        "orders": write(folder / f"orders.{child_fmt}", child),
    }
    other = {"strategy": "passthrough"}
    return validated(
        folder,
        sources,
        {
            "customers": [{"name": "cust_id", **rule}, {"name": "who", **other}],
            "orders": [{"name": "cust_id", **rule}, {"name": "item", **other}],
        },
        relationships=[
            {
                "parent": {"table": "customers", "columns": ["cust_id"]},
                "children": [{"table": "orders", "columns": ["cust_id"]}],
                "orphan_policy": "fail",
                "namespace": "ids",
            }
        ],
    )


def _outputs(config: dict[str, Any], route: str) -> dict[str, dict[str, list[Any]]]:
    return {name: t.to_pydict() for name, t in run(config, route).outputs.items()}


@pytest.mark.parametrize(
    ("rule", "route"),
    [(rule, route) for route in ROUTES for rule in ("hash", "faker")][:-1],  # no faker out of core
)
@pytest.mark.parametrize("formats", [("csv", "parquet"), ("parquet", "csv"), ("parquet",) * 2])
def test_the_files_join_as_two_csv_files_do(
    formats: tuple[str, str], rule: str, route: str, tmp_path: Path
) -> None:
    expected = _outputs(_pair(tmp_path / "text", "csv", "csv", RULES[rule]), route)
    out = _outputs(_pair(tmp_path / "mixed", *formats, RULES[rule]), route)
    assert out == expected
    parents = out["customers"]["cust_id"]
    children = [v for v in out["orders"]["cust_id"] if v is not None]
    assert children and set(children) <= set(parents)
    assert not set(parents) & {str(i) for i in IDS}


@pytest.mark.parametrize("route", ["default", "full_frame", "chunked"])
@pytest.mark.parametrize(
    # A short number has too few digits for fpe, in a CSV file too.
    ("stored", "rule"),
    [(s, r) for s in STORED for r in RULES if r != "fpe" or s in ("long", "all_empty")],
)
def test_each_whole_number_type_gives_the_csv_result(
    stored: str, rule: str, route: str, tmp_path: Path
) -> None:
    numbers = STORED[stored]
    rows = [f"r{i}" for i in range(len(numbers))]
    results = []
    for fmt, column in (("csv", digits(numbers)), ("parquet", numbers)):
        folder = tmp_path / fmt
        folder.mkdir()
        source = write(folder / f"t.{fmt}", pa.table({"row": rows, "k": column}))
        columns = [{"name": "row", "strategy": "passthrough"}, {"name": "k", **RULES[rule]}]
        config = validated(folder, {"t": source}, {"t": columns})
        results.append(run(config, route).outputs["t"].to_pydict())
    assert results[0] == results[1]
    if rule == "passthrough":
        assert results[1]["k"] == digits(numbers).to_pylist()


@pytest.mark.parametrize("route", ROUTES)
def test_a_subset_selects_and_masks_the_same_rows(route: str, tmp_path: Path) -> None:
    results = []
    for name, fmt in (("text", "csv"), ("numbers", "parquet")):
        config = _pair(tmp_path / name, fmt, fmt, RULES["hash"])
        config["subset"] = {
            "seeds": [
                {
                    "table": "customers",
                    "mode": "keys",
                    "key_columns": ["cust_id"],
                    "keys": [["-14"]],
                }
            ]
        }
        results.append(_outputs(config, route))
    assert results[0] == results[1]
    assert len(results[1]["customers"]["who"]) == len(results[1]["orders"]["item"]) == 1


@pytest.mark.parametrize("route", ["default", "full_frame", "chunked"])
def test_a_condition_on_the_column_compares_text(route: str, tmp_path: Path) -> None:
    source = write(tmp_path / "t.parquet", pa.table({"k": pa.array([7, 14]), "z": ["a", "b"]}))
    columns = [
        {"name": "k", "strategy": "passthrough"},
        {"name": "z", "strategy": "redact", "when": "k == '14'"},
    ]
    config = validated(tmp_path, {"t": source}, {"t": columns})
    assert run(config, route).outputs["t"].to_pydict() == {"k": ["7", "14"], "z": ["a", "REDACTED"]}


def test_a_file_that_pandas_wrote_with_nullable_integers_reads_as_text(tmp_path: Path) -> None:
    """The footer says `Int64` and names the ID as the index; neither may bring the number back."""
    frame = pd.DataFrame({"k": pd.array(IDS, dtype="Int64"), "n": range(len(IDS))})
    path = tmp_path / "t.parquet"
    frame.to_parquet(path)
    source = {"type": "file", "format": "parquet", "path": str(path), "read_as_text": ["k"]}
    columns = [{"name": "k", **RULES["hash"]}, {"name": "n", "strategy": "passthrough"}]
    config = validated(tmp_path, {"t": source}, {"t": columns})
    plain = tmp_path / "plain"
    plain.mkdir()
    text = write(plain / "t.csv", pa.table({"k": digits(pa.array(IDS)), "n": range(len(IDS))}))
    expected = run(validated(plain, {"t": text}, {"t": columns}), "full_frame")
    for route in ("default", "full_frame", "chunked"):
        out = run(config, route).outputs["t"]
        assert out["k"].to_pylist() == expected.outputs["t"]["k"].to_pylist()
        assert out["n"].to_pylist() == list(range(len(IDS)))


def test_the_profile_reads_the_column_as_text(tmp_path: Path) -> None:
    source = write(tmp_path / "t.parquet", pa.table({"k": STORED["uint64"]}))
    config = validated(tmp_path, {"t": source}, {"t": [{"name": "k", "strategy": "passthrough"}]})
    for residency in ("bounded", "full"):
        (column,) = profile_source(config, residency=residency).tables[0].columns
        assert column.shape.name == "TEXT"


@pytest.mark.parametrize("columns", [None, ["k"], ["x"]])
def test_a_lazy_source_says_text_in_every_answer(columns: list[str] | None, tmp_path: Path) -> None:
    table = pa.table({"k": STORED["int64"], "x": [1.5, 2.5, 3.5, 4.5]})
    pq.write_table(table, tmp_path / "t.parquet")
    lazy = build_lazy_source(
        "t",
        {
            "type": "file",
            "format": "parquet",
            "path": str(tmp_path / "t.parquet"),
            "read_as_text": ["k"],
        },
    )
    assert lazy is not None
    opened = lazy.open_batches(2, columns=columns)
    batches = [*opened.batches, *lazy.iter_batches(2, columns=columns), lazy.to_table(columns)]
    schemas = [lazy.schema, lazy.footer_facts().schema, opened.schema]
    opened.close()
    names = columns or ["k", "x"]
    for part in batches:
        assert part.schema.names == names
    for schema in (*schemas, *(b.schema for b in batches)):
        kinds = {"k": pa.string(), "x": pa.float64()}
        assert all(schema.field(n).type == kinds[n] for n in schema.names)
    if "k" in names:
        assert lazy.to_table(columns)["k"].to_pylist() == digits(STORED["int64"]).to_pylist()
