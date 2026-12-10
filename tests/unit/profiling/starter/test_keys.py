"""INIT-FK-KEYS E1: a key-named column shared by two or more scanned tables stays joinable.

The starter writes `hash` in one namespace on every member, promises the join only for an
all-text or all-integer group, and never writes `hash` for a type `hash` cannot read.
"""

from __future__ import annotations

import dataclasses
import importlib
import typing
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine import profiling, write_fixed_width
from decoy_engine.config import PipelineConfig, PipelineConfigError, parse_pipeline_config
from decoy_engine.contracts.column_shape import NO_SOURCES, ColumnShape
from decoy_engine.contracts.distribution_behavior import distribution_behavior_for
from decoy_engine.detection.types import DetectorMatch, ModelRef
from decoy_engine.generation.pool._canonicalize import _canonicalize_source
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from decoy_engine.profiling import (
    DETECTOR_DESCRIPTORS,
    ColumnSuggestion,
    ModelHit,
    ScanSet,
    StarterConfig,
    scan_sources,
    starter_config,
)
from decoy_engine.profiling._starter_inference import infer_starter_strategy
from decoy_engine.profiling.starter import KeyRules, key_rules

CANARY = "CANARY-e1-9c41"
LGBM = ModelRef("lgbm-v1", "0.1.0")
CUSTOMER_IDS = [f"C{i:03d}" for i in range(1, 31)]
ORDER_IDS = [f"ORD-{i:04d}" for i in range(1, 61)]


def _tables() -> dict[str, dict[str, list[Any]]]:
    """The plan's four fixtures, as column lists."""
    cycle = ["new", "active", "closed"]
    return {
        "customers": {
            "customer_id": CUSTOMER_IDS,
            "name": [f"Person Name {i}" for i in range(30)],
            "email": [f"user{i}@example.com" for i in range(30)],
            "status": [cycle[i % 3] for i in range(30)],
            "paid": ["yes" if i % 2 else "no" for i in range(30)],
        },
        "orders": {
            "order_id": ORDER_IDS,
            "customer_id": CUSTOMER_IDS * 2,
            "amount": [f"{i * 3}.5" for i in range(60)],
            "status": [cycle[i % 3] for i in range(60)],
            "paid": ["yes" if i % 2 else "no" for i in range(60)],
        },
        "invoices": {
            "invoice_id": list(range(1, 41)),
            "customer_id": CUSTOMER_IDS[:20] * 2,
            "order_id": ORDER_IDS[:40],
            "total": [f"{i * 7}.25" for i in range(40)],
        },
        "accounts": {
            "CustomerID": CUSTOMER_IDS,
            "tier": [["gold", "silver"][i % 2] for i in range(30)],
        },
    }


def _scan(
    tmp_path: Path, *names: str, tables: dict[str, dict[str, list[Any]]] | None = None
) -> ScanSet:
    pool = tables if tables is not None else _tables()
    sources: dict[str, dict[str, Any]] = {}
    for name in names:
        path = tmp_path / f"{len(sources)}-{name}.csv"
        pd.DataFrame(pool[name]).to_csv(path, index=False)
        sources[name] = {"type": "file", "format": "csv", "path": str(path), "has_header": True}
    return scan_sources(sources)


def _patch(
    scan: ScanSet,
    table: str,
    column: str,
    *,
    shape: ColumnShape | None = None,
    matches: list[DetectorMatch] | None = None,
    hits: tuple[ModelHit, ...] = (),
) -> ScanSet:
    out = []
    for t in scan.tables:
        if t.name != table:
            out.append(t)
            continue
        fields = []
        for f in t.profile.fields:
            if f.name == column:
                if shape is not None:
                    f = dataclasses.replace(f, shape=shape)
                if matches is not None:
                    f = dataclasses.replace(f, detector_matches=matches)
            fields.append(f)
        hit_map = {**t.model_hits, **({column: hits} if hits else {})}
        out.append(
            dataclasses.replace(
                t, profile=dataclasses.replace(t.profile, fields=fields), model_hits=hit_map
            )
        )
    return dataclasses.replace(scan, tables=tuple(out))


def _entry(result: StarterConfig, table: str, column: str) -> dict[str, Any]:
    cols = next(t for t in result.config["tables"] if t["name"] == table)["columns"]
    return next(c for c in cols if c["name"] == column)


def _sug(result: StarterConfig, table: str, column: str) -> ColumnSuggestion:
    return next(s for s in result.suggestions if (s.table, s.column) == (table, column))


def _hash(column: str, namespace: str) -> dict[str, Any]:
    return {"name": column, "strategy": "hash", "namespace": namespace}


def _compile(config: dict[str, Any]) -> Any:
    dumped = PipelineConfig.model_validate(config).model_dump()
    return compile_plan(
        dumped, profile_source(dumped, seed=1), decoy_engine_version="test", sources=NO_SOURCES
    )


def _classifier(detector_id: str) -> ModelHit:
    return ModelHit("classifier", detector_id, LGBM, "high", None)  # type: ignore[arg-type]


# --- AT-E1 .. AT-E5 ------------------------------------------------------------------------------


def test_shared_key_hashes_in_one_namespace_in_two_tables(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "customers", "orders"))
    for table in ("customers", "orders"):
        assert _entry(result, table, "customer_id") == _hash("customer_id", "customer_id")
        assert _sug(result, table, "customer_id").decided_by == "shared_key"
    assert len(result.shared_keys) == 1
    group = result.shared_keys[0]
    assert group.namespace == "customer_id"
    assert group.columns == (("customers", "customer_id"), ("orders", "customer_id"))
    assert result.config["relationships"] == []


def test_shared_key_in_three_tables(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "customers", "orders", "invoices"))
    for table in ("customers", "orders", "invoices"):
        assert _entry(result, table, "customer_id") == _hash("customer_id", "customer_id")
    for table in ("orders", "invoices"):
        assert _entry(result, table, "order_id") == _hash("order_id", "order_id")
    assert {g.namespace for g in result.shared_keys} == {"customer_id", "order_id"}
    assert len(result.shared_keys) == 2
    assert all(s.decided_by in profiling.DECIDED_BY for s in result.suggestions)
    # no parent scanned: the rule needs the name only, not uniqueness
    two = starter_config(_scan(tmp_path, "orders", "invoices"))
    assert _entry(two, "orders", "customer_id") == _hash("customer_id", "customer_id")
    assert _entry(two, "invoices", "customer_id") == _hash("customer_id", "customer_id")


def test_shared_note_names_the_columns_and_the_parent(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "customers", "orders"))
    lead = (
        "Likely shared key: customers.customer_id, orders.customer_id have the same column name, "
        "and the values look unique in customers."
    )
    for table in ("customers", "orders"):
        assert result.notes[(table, "customer_id")].startswith(lead)
    assert "the scan suggested truncate" in result.notes[("customers", "customer_id")]
    assert "keeps the join after masking" in result.notes[("orders", "customer_id")]


def test_shared_name_that_is_not_a_key_is_left_alone(tmp_path: Path) -> None:
    together = starter_config(_scan(tmp_path, "customers", "orders"))
    for table, columns in (
        ("customers", ("name", "email", "status", "paid")),
        ("orders", ("status", "paid", "amount")),
    ):
        alone = starter_config(_scan(tmp_path, table))
        for column in columns:
            assert _entry(together, table, column) == _entry(alone, table, column)
            assert together.notes[(table, column)] == alone.notes[(table, column)]
            assert _sug(together, table, column).inferred_key is None


def test_generic_id_is_not_shared(tmp_path: Path) -> None:
    pool = {
        "people": {"id": list(range(1, 21)), "label": [f"word{i}" for i in range(20)]},
        "things": {"id": list(range(1, 21)), "label": [f"item{i}" for i in range(20)]},
    }
    both = starter_config(_scan(tmp_path, "people", "things", tables=pool))
    assert both.shared_keys == ()
    for table in pool:
        alone = starter_config(_scan(tmp_path, table, tables=pool))
        assert both.notes[(table, "id")] == alone.notes[(table, "id")]
        assert _entry(both, table, "id") == _entry(alone, table, "id")


# --- AT-E8, AT-E9, AT-E10 ------------------------------------------------------------------------


def test_case_and_separator_differences_match(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "customers", "accounts"))
    assert _entry(result, "customers", "customer_id") == _hash("customer_id", "customer_id")
    assert _entry(result, "accounts", "CustomerID") == _hash("CustomerID", "customer_id")


def test_prefix_and_suffix_differences_do_not_match(tmp_path: Path) -> None:
    values = [f"K{i:03d}" for i in range(20)]
    pool = {
        "a": {"cust_id": values},
        "b": {"customer_id_fk": values},
        "c": {"customers_id": values},
    }
    result = starter_config(_scan(tmp_path, "a", "b", "c", tables=pool))
    assert result.shared_keys == ()
    assert all(s.inferred_key != "shared" for s in result.suggestions)


def test_declared_relationship_wins(tmp_path: Path) -> None:
    rel = {
        "parent": {"table": "customers", "columns": ["customer_id"]},
        "children": [{"table": "orders", "columns": ["customer_id"]}],
        "orphan_policy": "warn",
        "namespace": "cust",
    }
    result = starter_config(_scan(tmp_path, "customers", "orders"), relationships=[rel])
    for table in ("customers", "orders"):
        assert _entry(result, table, "customer_id") == _hash("customer_id", "cust")
        assert _sug(result, table, "customer_id").decided_by == "declared_key"
    assert result.shared_keys == ()


# --- AT-E11 ---------------------------------------------------------------------------------------

S = ColumnShape


@pytest.mark.parametrize(
    ("left", "right", "grouped"),
    [
        (S.TEXT, S.TEXT, True),
        (S.INTEGER, S.INTEGER, True),
        (S.TEXT, S.INTEGER, False),
        (S.DECIMAL, S.DECIMAL, False),
        (S.DATE, S.TEXT, False),
        (S.INTEGER, S.UNKNOWN, False),
    ],
)
def test_only_all_text_or_all_integer_groups_form(
    tmp_path: Path, left: ColumnShape, right: ColumnShape, grouped: bool
) -> None:
    numbers = list(range(1, 31))
    pool = {"customers": {"customer_id": numbers}, "orders": {"customer_id": numbers * 2}}
    scan = _scan(tmp_path, "customers", "orders", tables=pool)
    scan = _patch(scan, "customers", "customer_id", shape=left)
    scan = _patch(scan, "orders", "customer_id", shape=right)
    result = starter_config(scan)
    if grouped:
        for table in pool:
            assert _entry(result, table, "customer_id") == _hash("customer_id", "customer_id")
        assert "keeps the join after masking" in result.notes[("orders", "customer_id")]
        assert len(result.shared_keys) == 1
        return
    assert result.shared_keys == ()
    for table in pool:
        alone = starter_config(
            dataclasses.replace(scan, tables=tuple(t for t in scan.tables if t.name == table))
        )
        assert _entry(result, table, "customer_id") == _entry(alone, table, "customer_id")
        assert result.notes[(table, "customer_id")] == alone.notes[(table, "customer_id")]
        assert "Likely shared key" not in result.notes[(table, "customer_id")]


def test_two_text_tables_and_one_integer_table_form_no_group(tmp_path: Path) -> None:
    pool = {name: {"customer_id": list(range(1, 31))} for name in ("a", "b", "c")}
    scan = _scan(tmp_path, "a", "b", "c", tables=pool)
    scan = _patch(scan, "c", "customer_id", shape=S.INTEGER)
    result = starter_config(scan)
    assert result.shared_keys == ()
    assert all(s.inferred_key is None for s in result.suggestions)


def _layout_target(path: Path) -> dict[str, Any]:
    layout = {"columns": [{"name": "customer_id", "start": 0, "width": 12, "type": "str"}]}
    return {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout}


def test_an_explicit_fixed_width_target_keeps_its_table_out_of_a_group(tmp_path: Path) -> None:
    two = _scan(tmp_path, "customers", "orders")
    result = starter_config(two, targets={"orders": _layout_target(tmp_path / "o.masked.fwf")})
    assert result.shared_keys == ()
    assert _sug(result, "orders", "customer_id").inferred_key is None


def test_an_explicit_fixed_width_target_leaves_the_other_two_tables_grouped(
    tmp_path: Path,
) -> None:
    scan = _scan(tmp_path, "customers", "orders", "invoices")
    result = starter_config(scan, targets={"invoices": _layout_target(tmp_path / "i.masked.fwf")})
    assert [g.columns for g in result.shared_keys if g.namespace == "customer_id"] == [
        (("customers", "customer_id"), ("orders", "customer_id"))
    ]
    assert _sug(result, "invoices", "customer_id").inferred_key is None


def test_a_target_with_no_format_makes_the_member_ineligible(tmp_path: Path) -> None:
    scan = _scan(tmp_path, "customers", "orders", "invoices")
    formats = {"customers": "csv", "orders": "csv", "invoices": None}
    targets = {t: ({"format": f} if f else {"type": "database"}) for t, f in formats.items()}
    rules = key_rules(scan, {}, targets)
    assert [g.columns for g in rules.groups if g.namespace == "customer_id"] == [
        (("customers", "customer_id"), ("orders", "customer_id"))
    ]
    assert rules.call("invoices", "customer_id") is None


# --- AT-E12, AT-E13, AT-E15 -----------------------------------------------------------------------


def test_starter_with_shared_keys_validates_and_compiles(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "customers", "orders", "invoices"))
    _compile(result.config)


def test_notes_and_config_are_value_free(tmp_path: Path) -> None:
    pool = {
        name: {col: [f"{CANARY}-{i}" for i in range(len(vals))] for col, vals in cols.items()}
        for name, cols in _tables().items()
    }
    result = starter_config(_scan(tmp_path, "customers", "orders", tables=pool))
    assert result.shared_keys
    dumped = repr((result.config, dict(result.notes), result.shared_keys))
    assert CANARY not in dumped


def test_a_control_character_in_a_name_is_folded_in_the_note(tmp_path: Path) -> None:
    pool = {"cus\ttomers": _tables()["customers"], "orders": _tables()["orders"]}
    result = starter_config(_scan(tmp_path, "cus\ttomers", "orders", tables=pool))
    note = result.notes[("orders", "customer_id")]
    assert "cus tomers.customer_id" in note
    assert "\t" not in note and "\n" not in note


# --- AT-E17 (shared half) -------------------------------------------------------------------------

NOT_HASHABLE = [S.FLOAT, S.TIMESTAMP_NAIVE]
SENTENCE = "hash cannot read that type"


@pytest.mark.parametrize("shape", NOT_HASHABLE)
def test_a_not_hashable_shared_key_never_gets_hash(tmp_path: Path, shape: ColumnShape) -> None:
    scan = _scan(tmp_path, "customers", "orders")
    for table in ("customers", "orders"):
        scan = _patch(scan, table, "customer_id", shape=shape)
    result = starter_config(scan)
    assert result.shared_keys == ()
    for table in ("customers", "orders"):
        assert _entry(result, table, "customer_id")["strategy"] != "hash"
        assert SENTENCE in result.notes[(table, "customer_id")]
    _compile(result.config)


@pytest.mark.parametrize("shape", NOT_HASHABLE)
def test_a_not_hashable_member_is_left_out_of_a_larger_group(
    tmp_path: Path, shape: ColumnShape
) -> None:
    scan = _scan(tmp_path, "customers", "orders", "invoices")
    scan = _patch(scan, "invoices", "customer_id", shape=shape)
    result = starter_config(scan)
    assert [g.columns for g in result.shared_keys if g.namespace == "customer_id"] == [
        (("customers", "customer_id"), ("orders", "customer_id"))
    ]
    assert _entry(result, "invoices", "customer_id")["strategy"] != "hash"
    note = result.notes[("invoices", "customer_id")]
    assert SENTENCE in note
    assert "shared with customers.customer_id, orders.customer_id" in note
    assert SENTENCE not in result.notes[("customers", "customer_id")]


def test_a_not_hashable_classifier_hash_and_integer_key_become_redact(tmp_path: Path) -> None:
    mrn = _classifier("mrn")
    scan = _scan(tmp_path, "customers", "orders")
    scan = _patch(scan, "customers", "customer_id", shape=S.FLOAT, matches=[], hits=(mrn,))
    result = starter_config(scan)
    assert _entry(result, "customers", "customer_id") == {
        "name": "customer_id",
        "strategy": "redact",
    }
    assert _sug(result, "customers", "customer_id").decided_by == "fallback"
    assert SENTENCE in result.notes[("customers", "customer_id")]
    pool = {"a": {"order_id": list(range(1, 21))}, "b": {"order_id": list(range(1, 21))}}
    ints = _scan(tmp_path, "a", "b", tables=pool)
    ints = _patch(ints, "a", "order_id", shape=S.FLOAT)
    again = starter_config(ints)
    assert _entry(again, "a", "order_id") == {"name": "order_id", "strategy": "redact"}
    assert SENTENCE in again.notes[("a", "order_id")]


# --- AT-E18 ---------------------------------------------------------------------------------------

SAMPLES: dict[ColumnShape, Any] = {
    S.TEXT: "abc",
    S.DATE: date(2020, 1, 2),
    S.TIMESTAMP_TZ: datetime(2020, 1, 2, tzinfo=timezone.utc),
    S.TIMESTAMP_NAIVE: datetime(2020, 1, 2),
    S.INTEGER: 7,
    S.FLOAT: 1.5,
    S.DECIMAL: Decimal("1.50"),
    S.DECIMAL_WIDE: Decimal("1.50"),
    S.BOOLEAN: True,
    S.OTHER: ["x"],
    S.UNKNOWN: "x",
}


def test_the_shape_lists_match_the_canonicalizer() -> None:
    assert set(SAMPLES) == set(ColumnShape)
    raises = set()
    for shape, sample in SAMPLES.items():
        try:
            _canonicalize_source(sample)
        except GenerationError:
            raises.add(shape)
    keys = importlib.import_module("decoy_engine.profiling.starter._keys")
    assert raises == set(keys.NOT_HASHABLE_SHAPES) == {S.FLOAT, S.TIMESTAMP_NAIVE}
    assert frozenset({S.TEXT, S.INTEGER}) == keys.ELIGIBLE_SHAPES
    assert _canonicalize_source(np.int32(7)) == _canonicalize_source(np.int64(7))


# --- AT-E19 (shared half) -------------------------------------------------------------------------


def test_reserved_prefix_names_get_valid_and_distinct_namespaces(tmp_path: Path) -> None:
    reserved = "decoy-set-namespace-customer_id"
    fallback = f"key-{reserved}"
    values = [f"C{i:03d}" for i in range(30)]
    pool = {
        "a": {reserved: values, fallback: values},
        "b": {reserved: values * 2, fallback: values * 2},
    }
    result = starter_config(_scan(tmp_path, "a", "b", tables=pool))
    spaces = {_entry(result, "a", c)["namespace"] for c in (reserved, fallback)}
    assert _entry(result, "a", reserved)["namespace"] == f"{fallback}-2"
    assert _entry(result, "a", fallback)["namespace"] == fallback
    assert len(spaces) == 2
    assert _entry(result, "b", reserved)["namespace"] == f"{fallback}-2"
    parse_pipeline_config(result.config)


def test_a_declared_namespace_is_never_reused_by_an_inferred_group(tmp_path: Path) -> None:
    values = [f"C{i:03d}" for i in range(30)]
    pool = {
        "p": {"account_id": values},
        "q": {"account_id": values * 2},
        "x": {"customer_id": values},
        "y": {"customer_id": values * 2},
    }
    rel = {
        "parent": {"table": "p", "columns": ["account_id"]},
        "children": [{"table": "q", "columns": ["account_id"]}],
        "orphan_policy": "warn",
        "namespace": "customer_id",
    }
    result = starter_config(_scan(tmp_path, "p", "q", "x", "y", tables=pool), relationships=[rel])
    assert _entry(result, "p", "account_id") == _hash("account_id", "customer_id")
    assert _entry(result, "x", "customer_id") == _hash("customer_id", "customer_id-2")
    assert _entry(result, "y", "customer_id") == _hash("customer_id", "customer_id-2")


# --- AT-E20 (shared half) -------------------------------------------------------------------------


def test_inferred_key_evidence_does_not_say_regex_kept(tmp_path: Path) -> None:
    pool = _tables()
    pool["customers"]["code"] = CUSTOMER_IDS
    scan = _scan(tmp_path, "customers", "orders", tables=pool)
    other = (_classifier("email"),)
    scan = _patch(scan, "customers", "customer_id", hits=other)
    scan = _patch(scan, "customers", "code", hits=other)
    result = starter_config(scan)
    note = result.notes[("customers", "customer_id")]
    assert _entry(result, "customers", "customer_id")["strategy"] == "hash"
    assert "regex says icd10" in note and "regex kept" not in note
    assert "regex kept" in result.notes[("customers", "code")]


# --- AT-E21, AT-E22 -------------------------------------------------------------------------------


def test_decided_by_values_are_published_once() -> None:
    hint = typing.get_type_hints(ColumnSuggestion.decided_by.fget)["return"]  # type: ignore[union-attr]
    assert typing.get_args(hint) == profiling.DECIDED_BY
    assert profiling.DECIDED_BY == (
        "regex",
        "classifier",
        "declared_key",
        "shared_key",
        "unique_key",
        "integer_key",
        "fallback",
    )


def test_names_with_a_dot_or_slash_join_no_group(tmp_path: Path) -> None:
    values = [f"C{i:03d}" for i in range(30)]
    pool = {
        "a": {"a.customer_id": values, "a/customer_id": values},
        "b": {"a.customer_id": values, "a/customer_id": values},
    }
    result = starter_config(_scan(tmp_path, "a", "b", tables=pool))
    assert result.shared_keys == ()
    assert all(s.inferred_key is None for s in result.suggestions)


# --- G1 (shared half) -----------------------------------------------------------------------------


def _never_key_destroying(result: StarterConfig) -> None:
    for table in ("customers", "orders"):
        strategy = _entry(result, table, "customer_id")["strategy"]
        assert distribution_behavior_for(strategy) not in ("coarsens", "collapses"), strategy


@pytest.mark.parametrize("detector_id", [*DETECTOR_DESCRIPTORS, ""])
def test_no_shared_key_candidate_gets_a_key_destroying_strategy(
    tmp_path: Path, detector_id: str
) -> None:
    base = _scan(tmp_path, "customers", "orders")
    match = [DetectorMatch(detector_id=detector_id, match_rate=0.95)] if detector_id else []
    regex = base
    classifier = base
    for table in ("customers", "orders"):
        regex = _patch(regex, table, "customer_id", matches=match)
        classifier = _patch(
            classifier,
            table,
            "customer_id",
            matches=[],
            hits=(_classifier(detector_id),) if detector_id else (),
        )
    _never_key_destroying(starter_config(regex))
    _never_key_destroying(starter_config(classifier))


# --- fixed-width sources never join a shared key group --------------------------------------------


def _fwf(tmp_path: Path, name: str, values: list[Any], kind: str, width: int) -> dict[str, Any]:
    layout = {
        "columns": [
            {"name": "customer_id", "start": 0, "width": width, "type": kind, "align": "right"}
        ]
    }
    path = tmp_path / f"{name}.fwf"
    write_fixed_width(pd.DataFrame({"customer_id": values}), layout, path)
    return {
        "type": "file",
        "format": "fixed_width",
        "path": str(path),
        "layout": layout,
    }


def _csv_source(tmp_path: Path, name: str, values: list[Any]) -> dict[str, Any]:
    path = tmp_path / f"{name}.csv"
    pd.DataFrame({"customer_id": values}).to_csv(path, index=False)
    return {"type": "file", "format": "csv", "path": str(path), "has_header": True}


def _alone(source: dict[str, Any], table: str) -> StarterConfig:
    return starter_config(scan_sources({table: source}))


def test_a_float_fixed_width_key_pair_gets_no_shared_hash(tmp_path: Path) -> None:
    floats = [float(i) + 0.5 for i in range(1, 31)]
    sources = {n: _fwf(tmp_path, n, floats, "float", 8) for n in ("a", "b")}
    result = starter_config(scan_sources(sources))
    assert result.shared_keys == ()
    for table, source in sources.items():
        assert _entry(result, table, "customer_id") == _entry(
            _alone(source, table), table, "customer_id"
        )
        assert _entry(result, table, "customer_id")["strategy"] != "hash"


def test_an_integer_fixed_width_key_and_a_csv_text_key_form_no_group(tmp_path: Path) -> None:
    sources = {
        "a": _fwf(tmp_path, "a", list(range(1, 31)), "int", 4),
        "b": _csv_source(tmp_path, "b", [str(i) for i in range(1, 31)] * 2),
    }
    result = starter_config(scan_sources(sources))
    assert result.shared_keys == ()
    assert all(s.inferred_key is None for s in result.suggestions)
    for table, source in sources.items():
        assert _entry(result, table, "customer_id") == _entry(
            _alone(source, table), table, "customer_id"
        )


def test_a_twelve_character_fixed_width_text_key_pair_gets_no_shared_hash(tmp_path: Path) -> None:
    text = [f"CUST-{i:07d}" for i in range(1, 31)]
    sources = {n: _fwf(tmp_path, n, text, "str", 12) for n in ("a", "b")}
    result = starter_config(scan_sources(sources))
    assert result.shared_keys == ()
    for table, source in sources.items():
        assert _sug(result, table, "customer_id").inferred_key is None
        assert (
            result.notes[(table, "customer_id")]
            == _alone(source, table).notes[(table, "customer_id")]
        )


def test_a_fixed_width_table_leaves_the_other_tables_group_alone(tmp_path: Path) -> None:
    text = [f"C{i:03d}" for i in range(1, 31)]
    sources = {
        "a": _csv_source(tmp_path, "a", text),
        "b": _csv_source(tmp_path, "b", text * 2),
        "c": _fwf(tmp_path, "c", text, "str", 4),
    }
    result = starter_config(scan_sources(sources))
    assert [g.columns for g in result.shared_keys] == [(("a", "customer_id"), ("b", "customer_id"))]
    assert _entry(result, "c", "customer_id") == _entry(
        _alone(sources["c"], "c"), "c", "customer_id"
    )


def test_an_excluded_key_named_column_does_not_make_ordinary_columns_a_group(
    tmp_path: Path,
) -> None:
    values = ["yes", "no"] * 15
    sources = {n: _csv_source(tmp_path, n, values) for n in ("a", "b")}
    for source in sources.values():
        pd.DataFrame({"paid": values}).to_csv(source["path"], index=False)
    layout = {"columns": [{"name": "pa_id", "start": 0, "width": 3, "type": "str"}]}
    path = tmp_path / "c.fwf"
    write_fixed_width(pd.DataFrame({"pa_id": values}), layout, path)
    sources["c"] = {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout}
    result = starter_config(scan_sources(sources))
    assert result.shared_keys == ()
    assert all(s.inferred_key is None for s in result.suggestions)


def test_a_malformed_target_format_is_a_config_error(tmp_path: Path) -> None:
    scan = _scan(tmp_path, "customers")
    bad = {"type": "file", "format": ["csv"], "path": str(tmp_path / "out.csv")}
    with pytest.raises(PipelineConfigError):
        starter_config(scan, targets={"customers": bad})


# --- E1b: a likely-unique key is flagged, never rewritten ------------------------------------------

BAD_LABELS = ("coarsens", "collapses")
ORD_UNIQUE = ORDER_IDS[:30]
# Matches no detector, so a key of these is `redact`.
PLAIN_UNIQUE = [f"k{i}-zz" for i in range(30)]
CODES = [f"C{n:02d}0" for n in range(1, 31)]
OFFER = (
    "Likely key: the column name is a key name and the values look unique in the scanned rows. "
    "The suggestion below can make keys collide."
)
GENERIC_NAMES = ["pk", "rowid", "id", "key", "uuid", "guid"]


def _bad(strategy: str) -> bool:
    return distribution_behavior_for(strategy) in BAD_LABELS


def _one(tmp_path: Path, column: str, values: list[Any] = CUSTOMER_IDS) -> ScanSet:
    return _scan(tmp_path, "t", tables={"t": {column: values}})


def _main(monkeypatch: pytest.MonkeyPatch, scan: ScanSet) -> list[dict[str, Any]]:
    """The tables of a scan with the unique-key flag switched off: what main writes."""
    with monkeypatch.context() as m:
        m.setattr(KeyRules, "unique_call", lambda *a, **k: None)
        return starter_config(scan).config["tables"]  # type: ignore[no-any-return]


def _assert_offer(
    result: StarterConfig, parent: tuple[str, str], child: tuple[str, str], groups: int = 0
) -> None:
    p, c = _entry(result, *parent), _entry(result, *child)
    assert p["strategy"] == c["strategy"] in ("truncate", "redact")
    assert p.get("provider_config") == c.get("provider_config")
    assert "namespace" not in p and "namespace" not in c
    assert _sug(result, *parent).inferred_key is None and _sug(result, *child).inferred_key is None
    assert result.notes[parent].startswith(OFFER)
    assert not result.notes[child].startswith("Likely key")
    assert len(result.shared_keys) == groups


def test_a_redacted_unique_key_keeps_redact_and_gets_the_offer(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "orders"))
    assert _entry(result, "orders", "order_id") == {"name": "order_id", "strategy": "redact"}
    sug = _sug(result, "orders", "order_id")
    assert (sug.decided_by, sug.inferred_key) == ("fallback", None)
    assert result.notes[("orders", "order_id")].startswith(OFFER)
    assert result.shared_keys == ()


def test_a_redacted_unique_key_is_not_rewritten_in_a_two_table_scan(tmp_path: Path) -> None:
    pool = {"a": {"order_id": ORD_UNIQUE}, "b": {"note": [f"n {i}" for i in range(30)]}}
    result = starter_config(_scan(tmp_path, "a", "b", tables=pool))
    assert _entry(result, "a", "order_id")["strategy"] != "hash"
    assert result.notes[("a", "order_id")].startswith(OFFER)


@pytest.mark.parametrize("name", GENERIC_NAMES)
@pytest.mark.parametrize(
    ("values", "strategy"), [(PLAIN_UNIQUE, "redact"), (CUSTOMER_IDS, "truncate")]
)
def test_a_bare_generic_name_keeps_its_strategy_and_gets_the_offer(
    tmp_path: Path, name: str, values: list[Any], strategy: str
) -> None:
    result = starter_config(_one(tmp_path, name, values))
    assert _entry(result, "t", name)["strategy"] == strategy
    assert "namespace" not in _entry(result, "t", name)
    assert _sug(result, "t", name).inferred_key is None
    assert result.notes[("t", name)].startswith(OFFER)


def test_codex_r1_two_csv_tables_keep_truncate_and_offer(tmp_path: Path) -> None:
    # `diagnosis.id` is unique, but `claims.diagnosis_id` refers to it. Hashing one side alone
    # takes the join from 60 matches to none, so both keep the strategy main gave them.
    pool = {"diagnosis": {"id": CODES}, "claims": {"diagnosis_id": CODES * 2}}
    result = starter_config(_scan(tmp_path, "diagnosis", "claims", tables=pool))
    _assert_offer(result, ("diagnosis", "id"), ("claims", "diagnosis_id"))
    assert _entry(result, "diagnosis", "id")["strategy"] == "truncate"


def _fwf_claims(tmp_path: Path) -> dict[str, Any]:
    layout = {
        "columns": [
            {"name": "diagnosis_id", "start": 0, "width": 4, "type": "str", "align": "right"}
        ]
    }
    path = tmp_path / "claims.fwf"
    write_fixed_width(pd.DataFrame({"diagnosis_id": CODES * 2}), layout, path)
    return {"type": "file", "format": "fixed_width", "path": str(path), "layout": layout}


def _csv_diagnosis(tmp_path: Path) -> dict[str, Any]:
    path = tmp_path / "diagnosis.csv"
    pd.DataFrame({"id": CODES}).to_csv(path, index=False)
    return {"type": "file", "format": "csv", "path": str(path), "has_header": True}


def test_codex_r2_a_fixed_width_child_keeps_truncate_and_the_offer(tmp_path: Path) -> None:
    sources = {"diagnosis": _csv_diagnosis(tmp_path), "claims": _fwf_claims(tmp_path)}
    result = starter_config(scan_sources(sources))
    _assert_offer(result, ("diagnosis", "id"), ("claims", "diagnosis_id"))


def test_codex_r2_a_one_file_self_join_keeps_truncate_and_the_offer(tmp_path: Path) -> None:
    pool = {"t": {"id": CODES, "parent_id": CODES[:10] * 3}}
    result = starter_config(_scan(tmp_path, "t", tables=pool))
    _assert_offer(result, ("t", "id"), ("t", "parent_id"))


def test_codex_r3_a_composite_join_through_redacted_revisions_keeps_redact(
    tmp_path: Path,
) -> None:
    # current_revisions(document_id, id) joins events(document_id, revision_id). Both revision
    # columns are redacted on main, and hashing only `id` would split a composite join that works.
    docs = [f"d{i}-zz" for i in range(30)]
    pool = {
        "current_revisions": {"document_id": docs, "id": PLAIN_UNIQUE},
        "events": {"document_id": docs * 2, "revision_id": PLAIN_UNIQUE[:10] * 6},
    }
    result = starter_config(_scan(tmp_path, "current_revisions", "events", tables=pool))
    # `document_id` is a shared key (E1), so it is hashed in one namespace on both sides.
    _assert_offer(result, ("current_revisions", "id"), ("events", "revision_id"), groups=1)
    assert _entry(result, "current_revisions", "id") == {"name": "id", "strategy": "redact"}


def _parquet(tmp_path: Path, name: str, column: str, values: list[Any]) -> dict[str, Any]:
    path = tmp_path / f"{name}.parquet"
    pd.DataFrame({column: values}).to_parquet(path, index=False)
    return {"type": "file", "format": "parquet", "path": str(path)}


def test_the_flag_never_changes_a_strategy_in_any_format(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mixed = scan_sources(
        {
            "diagnosis": _parquet(tmp_path, "diagnosis", "id", CODES),
            "claims": _fwf_claims(tmp_path),
            "pq": _parquet(tmp_path, "pq", "order_id", PLAIN_UNIQUE),
        }
    )
    selfjoin = _scan(tmp_path, "t", tables={"t": {"id": CODES, "parent_id": CODES[:10] * 3}})
    csvs = _scan(
        tmp_path,
        "diagnosis",
        "claims",
        tables={"diagnosis": {"id": CODES}, "claims": {"diagnosis_id": CODES * 2}},
    )
    for scan in (mixed, selfjoin, csvs):
        assert starter_config(scan).config["tables"] == _main(monkeypatch, scan)
    flagged = starter_config(mixed)
    assert flagged.notes[("diagnosis", "id")].startswith(OFFER)
    assert flagged.notes[("pq", "order_id")].startswith(OFFER)


def test_non_unique_key_in_one_table_is_unchanged(tmp_path: Path) -> None:
    result = starter_config(_scan(tmp_path, "orders"))
    stats = next(
        f
        for t in _scan(tmp_path, "orders").tables
        for f in t.profile.fields
        if f.name == "customer_id"
    )
    today = infer_starter_strategy(stats)
    assert _entry(result, "orders", "customer_id")["strategy"] == today.strategy
    assert result.notes[("orders", "customer_id")] == today.review
    assert _sug(result, "orders", "customer_id").inferred_key is None


def test_a_unique_column_that_is_not_key_named_is_unchanged(tmp_path: Path) -> None:
    result = starter_config(_one(tmp_path, "notes"))
    assert _sug(result, "t", "notes").inferred_key is None
    assert not result.notes[("t", "notes")].startswith("Likely key:")


def test_a_unique_integer_key_keeps_its_integer_key_hash_and_note(tmp_path: Path) -> None:
    scan = _scan(tmp_path, "t", tables={"t": {"order_id": list(range(1, 21))}})
    result = starter_config(scan)
    today = infer_starter_strategy(scan.tables[0].profile.fields[0])
    assert _sug(result, "t", "order_id").decided_by == "integer_key"
    assert result.notes[("t", "order_id")] == today.review


@pytest.mark.parametrize("detector_id", sorted(DETECTOR_DESCRIPTORS))
def test_a_classifier_choice_on_a_unique_key_is_kept_and_flagged(
    tmp_path: Path, detector_id: str
) -> None:
    hit = (_classifier(detector_id),)
    plain = _patch(_one(tmp_path, "notes"), "t", "notes", matches=[], hits=hit)
    keyed = _patch(_one(tmp_path, "customer_id"), "t", "customer_id", matches=[], hits=hit)
    today = _entry(starter_config(plain), "t", "notes")["strategy"]
    result = starter_config(keyed)
    assert _sug(result, "t", "customer_id").inferred_key is None
    assert _entry(result, "t", "customer_id")["strategy"] == today
    assert result.notes[("t", "customer_id")].startswith(OFFER) == _bad(today)
    assert (
        f"classifier lgbm-v1 0.1.0: {detector_id} (band high)" in result.notes[("t", "customer_id")]
    )


@pytest.mark.parametrize("shape", NOT_HASHABLE)
def test_a_not_hashable_unique_key_never_gets_hash(tmp_path: Path, shape: ColumnShape) -> None:
    mrn = _classifier("mrn")
    for hits in ((), (mrn,)):
        scan = _patch(_one(tmp_path, "customer_id"), "t", "customer_id", shape=shape, hits=hits)
        result = starter_config(scan)
        assert _entry(result, "t", "customer_id")["strategy"] != "hash"
        assert SENTENCE in result.notes[("t", "customer_id")]
        assert result.shared_keys == ()
        _compile(result.config)
    ints = _patch(_one(tmp_path, "order_id", list(range(1, 21))), "t", "order_id", shape=shape)
    again = starter_config(ints)
    assert _entry(again, "t", "order_id") == {"name": "order_id", "strategy": "redact"}
    assert _sug(again, "t", "order_id").decided_by == "fallback"
    assert SENTENCE in again.notes[("t", "order_id")]


def test_a_classifier_hash_on_a_not_hashable_unique_key_becomes_redact(tmp_path: Path) -> None:
    scan = _patch(_one(tmp_path, "customer_id"), "t", "customer_id", shape=S.FLOAT, matches=[])
    scan = _patch(scan, "t", "customer_id", hits=(_classifier("mrn"),))
    result = starter_config(scan)
    assert _entry(result, "t", "customer_id") == {"name": "customer_id", "strategy": "redact"}
    assert _sug(result, "t", "customer_id").decided_by == "fallback"
    assert SENTENCE in result.notes[("t", "customer_id")]


def test_a_flagged_key_still_says_regex_kept(tmp_path: Path) -> None:
    # The key rule rewrites nothing, so the regex choice really was kept.
    scan = _patch(
        _scan(tmp_path, "customers"), "customers", "customer_id", hits=(_classifier("email"),)
    )
    result = starter_config(scan)
    note = result.notes[("customers", "customer_id")]
    assert _entry(result, "customers", "customer_id")["strategy"] == "truncate"
    assert "regex says icd10" in note and "regex kept" in note


def test_a_unique_key_with_the_reserved_name_is_flagged_and_valid(tmp_path: Path) -> None:
    reserved = "decoy-set-namespace-customer_id"
    scan = _patch(_one(tmp_path, reserved, PLAIN_UNIQUE), "t", reserved, matches=[])
    result = starter_config(scan)
    assert _entry(result, "t", reserved) == {"name": reserved, "strategy": "redact"}
    assert result.notes[("t", reserved)].startswith(OFFER)
    parse_pipeline_config(result.config)


@pytest.mark.parametrize("detector_id", [*DETECTOR_DESCRIPTORS, ""])
def test_a_key_destroying_unique_key_strategy_is_kept_and_flagged(
    tmp_path: Path, detector_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _one(tmp_path, "customer_id")
    match = [DetectorMatch(detector_id=detector_id, match_rate=0.95)] if detector_id else []
    hit = (_classifier(detector_id),) if detector_id else ()
    for scan in (
        _patch(base, "t", "customer_id", matches=match),
        _patch(base, "t", "customer_id", matches=match, hits=hit),
        _patch(base, "t", "customer_id", matches=[], hits=hit),
    ):
        result = starter_config(scan)
        assert result.config["tables"] == _main(monkeypatch, scan)
        strategy = _entry(result, "t", "customer_id")["strategy"]
        assert not _bad(strategy) or result.notes[("t", "customer_id")].startswith(OFFER)


def test_a_unique_key_in_a_fixed_width_table_keeps_its_suggestion(tmp_path: Path) -> None:
    source = _fwf(tmp_path, "c", [f"C{i:03d}" for i in range(1, 31)], "str", 4)
    result = starter_config(scan_sources({"c": source}))
    assert _sug(result, "c", "customer_id").inferred_key is None
    assert _entry(result, "c", "customer_id")["strategy"] != "hash"
