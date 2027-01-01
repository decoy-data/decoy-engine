"""The starter config gives an ID one masked value, whatever file type stores it.

`starter_config` writes `read_as_text` for each whole-number Parquet column that it hashes. The
files here hold the same customer IDs: as integers in Parquet and as text in CSV.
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

from decoy_engine import run_config_only_checks, scan_sources
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import source_facts_of
from decoy_engine.execution import run_pipeline
from decoy_engine.profile import build_lazy_source
from decoy_engine.profiling import scan_set_to_dict, starter_config
from decoy_engine.profiling.scan_diff import diff_scan_documents
from decoy_engine.profiling.starter import key_rules
from decoy_engine.validation.starter_review import (
    ReviewDecision,
    ReviewVerdict,
    SuggestionRef,
    apply_review,
)
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

IDS = [7000001 + 13 * i for i in range(90)]


def _write(folder: Path, name: str, table: pa.Table) -> dict[str, Any]:
    path = folder / name
    source: dict[str, Any] = {"type": "file", "format": path.suffix[1:], "path": str(path)}
    if path.suffix == ".csv":
        pacsv.write_csv(table, path)
        return {**source, "has_header": True}
    pq.write_table(table, path)
    return source


def _files(folder: Path) -> dict[str, Any]:
    customers = pa.table({"cust_id": pa.array(IDS), "age": pa.array([i % 60 for i in range(90)])})
    orders = pa.table({"cust_id": pa.array(IDS * 2), "amount": pa.array(range(180))})
    return {
        "customers": _write(folder, "customers.parquet", customers),
        "orders": _write(folder, "orders.csv", orders),
    }


def _masked(config: dict[str, Any]) -> dict[str, list[Any]]:
    config = PipelineConfig.model_validate(config).model_dump()
    out = run_pipeline(
        config,
        sources={n: build_lazy_source(n, spec) for n, spec in config["sources"].items()},
        engine_version="starter",
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    return {name: table["cust_id"].to_pylist() for name, table in out.outputs.items()}


def test_one_starter_over_both_files_joins_every_row(tmp_path: Path) -> None:
    started = starter_config(scan_sources(_files(tmp_path)))
    assert started.config["sources"]["customers"]["read_as_text"] == ["cust_id"]
    assert "read_as_text" not in started.config["sources"]["orders"]
    (group,) = started.shared_keys
    assert group.columns == (("customers", "cust_id"), ("orders", "cust_id"))
    masked = _masked(started.config)
    assert masked["orders"] == masked["customers"] * 2
    assert len(set(masked["customers"])) == len(IDS)
    assert not set(masked["customers"]) & {str(i) for i in IDS}


def test_two_separate_starters_agree(tmp_path: Path) -> None:
    files = _files(tmp_path)
    masked = [_masked(starter_config(scan_sources({n: f})).config)[n] for n, f in files.items()]
    assert masked[1] == masked[0] * 2


def test_the_keys_of_a_declared_relationship_get_the_line(tmp_path: Path) -> None:
    relation = {
        "parent": {"table": "customers", "columns": ["cust_id"]},
        "children": [{"table": "orders", "columns": ["cust_id"]}],
        "orphan_policy": "fail",
        "namespace": "cust",
    }
    started = starter_config(scan_sources(_files(tmp_path)), relationships=[relation])
    assert started.config["sources"]["customers"]["read_as_text"] == ["cust_id"]
    run_config_only_checks(started.config)
    masked = _masked(started.config)
    assert masked["orders"] == masked["customers"] * 2


def test_only_a_hashed_column_gets_the_line_and_its_note_says_why(tmp_path: Path) -> None:
    started = starter_config(scan_sources(_files(tmp_path)))
    entries = {c["name"]: c["strategy"] for c in started.config["tables"][0]["columns"]}
    assert entries["cust_id"] == "hash" and entries["age"] != "hash"
    slot = ("customers", "cust_id")
    assert "read as text" in started.reasons[slot].short
    note = started.notes[slot]
    for said in ("read_as_text", "quotes", "00123", "the same namespace", "the same secret"):
        assert said in note
    for other in (("customers", "age"), ("orders", "cust_id")):
        assert "read_as_text" not in started.notes.get(other, "")
        assert "read as text" not in started.reasons[other].short


def test_a_line_of_the_user_stays(tmp_path: Path) -> None:
    files = _files(tmp_path)
    files["customers"]["read_as_text"] = ["age"]
    started = starter_config(scan_sources(files))
    assert started.config["sources"]["customers"]["read_as_text"] == ["age", "cust_id"]
    decision = ReviewDecision("customers", "cust_id", ReviewVerdict.REJECT)
    reviewed = apply_review(started, [decision])
    assert reviewed.config["sources"]["customers"]["read_as_text"] == ["age"]


def _edit(column: str, strategy: str, **options: Any) -> ReviewDecision:
    entry = {"strategy": strategy, **options}
    return ReviewDecision("customers", column, ReviewVerdict.EDIT, entry=entry)


def test_a_review_writes_the_lines_of_the_final_strategies(tmp_path: Path) -> None:
    started = starter_config(scan_sources(_files(tmp_path)))
    numeric = apply_review(started, [_edit("cust_id", "bucketize", width=1000)])
    assert "read_as_text" not in numeric.config["sources"]["customers"]
    both = apply_review(started, [_edit("age", "hash")])
    assert both.config["sources"]["customers"]["read_as_text"] == ["cust_id", "age"]
    back = apply_review(numeric, [_edit("cust_id", "hash")])
    assert back.config["sources"]["customers"]["read_as_text"] == ["cust_id"]
    dropped = apply_review(started, [ReviewDecision("customers", "cust_id", ReviewVerdict.DROP)])
    assert "read_as_text" not in dropped.config["sources"]["customers"]
    skipped = apply_review(started, [])
    assert skipped.config == started.config and skipped.notes == started.notes


@pytest.mark.parametrize("scale", [0, 2])
def test_a_decimal_key_gets_no_line_and_its_note_is_true(scale: int, tmp_path: Path) -> None:
    """`hash` reads the digits of a decimal, so without decimal places the text has its token."""
    files = _files(tmp_path)
    ids = pa.array([Decimal(i) for i in IDS], pa.decimal128(12, scale))
    files["customers"] = _write(tmp_path, "customers.parquet", pa.table({"cust_id": ids}))
    started = starter_config(scan_sources(files))
    assert "read_as_text" not in started.config["sources"]["customers"]
    slot = ("customers", "cust_id")
    if scale:  # such a column is no key to the starter, so the user hashes it
        entry = started.config["tables"][0]["columns"][0]
        entry.update(strategy="hash", namespace="cust_id")
        started = apply_review(started, [])
    assert started.config["tables"][0]["columns"][0]["strategy"] == "hash"
    assert "123.00 and 123 are two IDs" in started.notes[slot]
    assert "read_as_text" not in started.notes[slot]
    assert "stays a number" in started.reasons[slot].short
    masked = _masked(started.config)
    assert (masked["orders"] == masked["customers"] * 2) is (scale == 0)


NAMING_AGE: dict[str, dict[str, Any]] = {
    "when": {"columns": [{"when": "age == 42"}, {}]},
    "qualified-when": {"columns": [{"when": "source.age == 42"}, {}]},
    "filter": {"transforms": [{"op": "filter", "expression": "age > 3"}]},
    "derive": {"transforms": [{"op": "derive", "column": "next", "expression": "age + 1"}]},
}


@pytest.mark.parametrize("named_in", [*NAMING_AGE, "subset"])
def test_a_column_that_a_condition_names_gets_no_new_line(named_in: str, tmp_path: Path) -> None:
    """The condition compares a number, so with the line the config would be refused."""
    started = starter_config(scan_sources(_files(tmp_path)))
    table = started.config["tables"][0]
    if named_in == "subset":
        predicate = {"column": "age", "op": "eq", "value": 42}
        seed = {"table": "customers", "mode": "filter", "predicates": [predicate]}
        started.config["subset"] = {"seeds": [seed]}
    else:
        added = NAMING_AGE[named_in]
        for entry, more in zip(table["columns"], added.get("columns", []), strict=False):
            entry.update(more)
        table.update({k: v for k, v in added.items() if k != "columns"})
    if named_in == "derive":  # `next` is made from a column that gets hashed, so it needs an entry
        table["columns"].append({"name": "next", "strategy": "passthrough"})
    reviewed = apply_review(started, [_edit("age", "hash")])
    assert reviewed.config["sources"]["customers"]["read_as_text"] == ["cust_id"]
    slot = ("customers", "age")
    assert "needs quotes" in reviewed.notes[slot]
    assert "stays a number" in reviewed.reasons[slot].short
    facts = source_facts_of(_lazy(reviewed.config["sources"]))
    run_config_only_checks(reviewed.config, sources=facts)
    assert apply_review(reviewed, []).config == reviewed.config


@pytest.mark.parametrize("when", ["age == '42'", "source.age == '42'", "age in ('4', '42')"])
def test_a_condition_on_a_text_literal_keeps_the_line_for_its_column(
    when: str, tmp_path: Path
) -> None:
    """The condition compares text, so the column must be read as text or it is refused."""
    started = starter_config(scan_sources(_files(tmp_path)))
    started.config["tables"][0]["columns"][0]["when"] = when
    reviewed = apply_review(started, [_edit("age", "hash")])
    assert reviewed.config["sources"]["customers"]["read_as_text"] == ["cust_id", "age"]
    facts = source_facts_of(_lazy(reviewed.config["sources"]))
    run_config_only_checks(reviewed.config, sources=facts)


def test_a_condition_with_quotes_leaves_the_line_of_the_starter(tmp_path: Path) -> None:
    started = starter_config(scan_sources(_files(tmp_path)))
    started.config["tables"][0]["columns"][1]["when"] = "cust_id == '7000001'"
    reviewed = apply_review(started, [])
    assert reviewed.config == started.config and reviewed.notes == started.notes


def test_a_condition_on_one_related_key_keeps_the_others_numbers(tmp_path: Path) -> None:
    integers = pa.table({"cust_id": pa.array(IDS), "age": pa.array([i % 60 for i in range(90)])})
    files = {n: _write(tmp_path, f"{n}.parquet", integers) for n in ("customers", "orders")}
    relation = _related(("customers", "cust_id"), ("orders", "cust_id"))
    started = starter_config(scan_sources(files), relationships=[relation])
    for source in started.config["sources"].values():
        del source["read_as_text"]
    started.config["tables"][0]["columns"][1]["when"] = "cust_id > 5"
    fresh = dataclasses.replace(started.text_reads, written=frozenset())
    reviewed = apply_review(dataclasses.replace(started, text_reads=fresh), [])
    assert not any("read_as_text" in s for s in reviewed.config["sources"].values())
    assert "needs quotes" in reviewed.notes[("customers", "cust_id")]
    assert "a related key does" in reviewed.notes[("orders", "cust_id")]


def test_a_number_and_a_text_key_are_no_group(tmp_path: Path) -> None:
    started = starter_config(scan_sources(_files(tmp_path)))
    del started.config["sources"]["customers"]["read_as_text"]
    started.config["tables"][0]["columns"][1]["when"] = "cust_id > 5"
    fresh = dataclasses.replace(started.text_reads, written=frozenset())
    reviewed = apply_review(dataclasses.replace(started, text_reads=fresh), [])
    assert reviewed.shared_keys == ()
    assert "needs quotes" in reviewed.notes[("customers", "cust_id")]


def test_a_group_holds_only_keys_with_equal_settings(tmp_path: Path) -> None:
    started = starter_config(scan_sources(_files(tmp_path)))
    assert started.shared_keys and apply_review(started, []).shared_keys == started.shared_keys
    started.config["tables"][1]["columns"][0]["provider_config"] = {"truncate": 8}
    reviewed = apply_review(started, [])
    assert reviewed.shared_keys == ()
    for slot in (("customers", "cust_id"), ("orders", "cust_id")):
        assert "keeps the join" not in reviewed.notes.get(slot, "")
        assert "shared key" not in reviewed.reasons[slot].short


@pytest.mark.parametrize("saved_first", [True, False])
def test_the_line_is_no_drift_against_the_scan_it_came_from(
    saved_first: bool, tmp_path: Path
) -> None:
    before = scan_sources(_files(tmp_path))
    after = scan_sources(starter_config(before).config["sources"])
    pair = (before, after) if saved_first else (after, before)
    assert not diff_scan_documents(*(scan_set_to_dict(s, detail=False) for s in pair)).drift


def _related(*ends: tuple[str, str]) -> dict[str, Any]:
    (parent, key), *children = ends
    return {
        "parent": {"table": parent, "columns": [key]},
        "children": [{"table": table, "columns": [column]} for table, column in children],
        "orphan_policy": "warn",
        "namespace": "cust",
    }


def _decimals(folder: Path, name: str) -> dict[str, Any]:
    ids = pa.array([Decimal(i) for i in IDS], pa.decimal128(12, 0))
    return _write(folder, name, pa.table({"cust_id": ids}))


def _fixed_width(folder: Path, name: str) -> dict[str, Any]:
    path = folder / name
    path.write_text("".join(f"{i}\n" for i in IDS), encoding="utf-8")
    layout = {"columns": [{"name": "cust_id", "start": 0, "width": 7, "type": "int"}]}
    return {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout}


@pytest.mark.parametrize("peer", ["decimal", "fixed_width"])
def test_a_related_key_that_stays_a_number_keeps_the_others_numbers(
    peer: str, tmp_path: Path
) -> None:
    """A line on one end only would turn a relationship that joins into one that is refused."""
    integers = pa.table({"cust_id": pa.array(IDS)})
    files = {
        "customers": _write(tmp_path, "customers.parquet", integers),
        "orders": _write(tmp_path, "orders.parquet", integers),
        "old": _decimals(tmp_path, "old.parquet")
        if peer == "decimal"
        else _fixed_width(tmp_path, "old.txt"),
        "alone": _write(tmp_path, "alone.parquet", integers),
    }
    chain = [
        _related(("customers", "cust_id"), ("orders", "cust_id")),
        _related(("orders", "cust_id"), ("old", "cust_id")),
    ]
    started = starter_config(scan_sources(files), relationships=chain)
    sources = started.config["sources"]
    assert not any("read_as_text" in sources[n] for n in ("customers", "orders", "old"))
    assert sources["alone"]["read_as_text"] == ["cust_id"]
    run_config_only_checks(started.config, sources=source_facts_of(_lazy(files)))
    for name in ("customers", "orders", "old"):
        assert "stays a number" in started.reasons[(name, "cust_id")].short
        assert "related" in started.notes[(name, "cust_id")]
    assert apply_review(started, []).config == started.config


def _lazy(files: dict[str, Any]) -> dict[str, Any]:
    built = {n: build_lazy_source(n, spec) for n, spec in files.items()}
    return {n: source for n, source in built.items() if source is not None}


def test_a_review_leaves_the_lines_of_the_user_word_for_word(tmp_path: Path) -> None:
    files = _files(tmp_path)
    codes = pa.table({"code": ["a", "b"] * 45, "age": pa.array([i % 60 for i in range(90)])})
    files["codes"] = {**_write(tmp_path, "codes.parquet", codes), "read_as_text": ["code", "code"]}
    started = starter_config(scan_sources(files))
    sources = started.config["sources"]
    assert sources["codes"]["read_as_text"] == ["code", "code"]
    sources["customers"]["read_as_text"].append("age")  # by hand; `age` is not hashed
    reviewed = apply_review(started, [])
    assert reviewed.config == started.config
    again = apply_review(reviewed, [_edit("cust_id", "redact")])
    assert again.config["sources"]["customers"]["read_as_text"] == ["age"]
    assert again.config["sources"]["codes"]["read_as_text"] == ["code", "code"]


@pytest.mark.parametrize("verdict", ["skip", "confirm", "edit"])
def test_the_note_of_the_final_entry_survives_a_review(verdict: str, tmp_path: Path) -> None:
    files = _files(tmp_path)
    files["old"] = _decimals(tmp_path, "old.parquet")
    started = starter_config(scan_sources(files))
    entries = {
        (s.table, s.column): s for s in started.suggestions if s.column in ("cust_id", "age")
    }
    decisions = []
    for table, column in (("old", "cust_id"), ("customers", "cust_id")):
        if verdict == "edit":
            entry = {"strategy": "hash"}
            decisions.append(ReviewDecision(table, column, ReviewVerdict.EDIT, entry=entry))
        elif verdict == "confirm":
            seen = entries[(table, column)]
            ref = SuggestionRef(seen.source, seen.detector_id, seen.model, seen.strategy)
            decisions.append(ReviewDecision(table, column, ReviewVerdict.CONFIRM, confirmed=ref))
    reviewed = apply_review(started, [*decisions, _edit("age", "hash")])
    old = reviewed.notes[("old", "cust_id")]
    assert old.count("123.00 and 123 are two IDs") == 1
    assert "stays a number" in reviewed.reasons[("old", "cust_id")].short
    for column in ("cust_id", "age"):
        assert reviewed.notes[("customers", column)].count("needs quotes") == 1
        assert "read as text" in reviewed.reasons[("customers", column)].short
    numeric = apply_review(reviewed, [_edit("age", "bucketize", width=10)])
    assert "needs quotes" not in numeric.notes.get(("customers", "age"), "")


def test_a_line_that_the_user_adds_to_a_decimal_key_brings_the_related_keys_along(
    tmp_path: Path,
) -> None:
    integers = pa.table({"cust_id": pa.array(IDS)})
    files = {
        "customers": _write(tmp_path, "customers.parquet", integers),
        "old": _decimals(tmp_path, "old.parquet"),
    }
    relation = _related(("customers", "cust_id"), ("old", "cust_id"))
    started = starter_config(scan_sources(files), relationships=[relation])
    started.config["sources"]["old"]["read_as_text"] = ["cust_id"]
    reviewed = apply_review(started, [])
    assert reviewed.config["sources"]["customers"]["read_as_text"] == ["cust_id"]
    assert "read as text" in reviewed.reasons[("customers", "cust_id")].short
    assert "stays a number" not in reviewed.reasons[("old", "cust_id")].short
    masked = _masked(reviewed.config)
    assert masked["old"] == masked["customers"]


def test_both_entry_points_find_the_same_groups(tmp_path: Path) -> None:
    scan = scan_sources(_files(tmp_path))
    started = starter_config(scan)
    assert key_rules(scan, {}, started.config["targets"]).groups == started.shared_keys != ()


def test_name_variants_of_two_starters_join_after_the_namespace_edit(tmp_path: Path) -> None:
    files = _files(tmp_path)
    renamed = pa.table({"custId": pa.array(IDS)})
    first = starter_config(scan_sources({"customers": files["customers"]})).config
    second = starter_config(
        scan_sources({"visits": _write(tmp_path, "visits.csv", renamed)})
    ).config
    entry = second["tables"][0]["columns"][0]
    assert entry["namespace"] == "custId"
    entry["namespace"] = "cust_id"
    visits = PipelineConfig.model_validate(second).model_dump()
    out = run_pipeline(
        visits,
        sources=_lazy(visits["sources"]),
        engine_version="starter",
        key_provider=THROWAWAY_KEY_PROVIDER,
    )
    assert out.outputs["visits"]["custId"].to_pylist() == _masked(first)["customers"]
