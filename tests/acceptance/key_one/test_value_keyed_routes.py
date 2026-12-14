"""KEY-ONE E3 (AT-E12, AT-E13): the value-keyed default runs native on every route and ignores
row order and row subsets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._pipeline_routing_signals import out_of_core_admission
from decoy_engine.plan import compile_plan
from decoy_engine.profile import profile_source
from tests import _route_ledger
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.key_one._helpers import (
    CITY,
    FIRST,
    k_columns,
    one_table_config,
    rows_by_id,
    write_people,
)
from tests.parity import _d2b_shapes as s
from tests.parity._d2b_shapes import strs
from tests.parity._d2c_cat_data import payload_shape
from tests.parity._faker_seq_data import SRC


def _ledger_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **run_kwargs: Any
) -> list[dict[str, Any]]:
    ledger = tmp_path / "ledger"
    monkeypatch.setenv(_route_ledger.LEDGER_ENV, str(ledger))
    assert _route_ledger.install()
    try:
        rows_by_id(k_columns(), tmp_path, **run_kwargs)
    finally:
        _route_ledger.uninstall()
    return [json.loads(line) for f in ledger.glob("*.jsonl") for line in f.read_text().splitlines()]


def test_default_faker_runs_sequentially(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-E12: the route ledger names the sequential route for the default rule, which needs a
    foreign key, and the values equal the single-table run's."""
    people = write_people(tmp_path)
    orders = pa.table({"order_id": ["a", "b", "c"], "person_id": ["1", "2", "3"]})
    pacsv.write_csv(orders, tmp_path / "orders.csv")
    config = one_table_config(
        [{"name": "id", "strategy": "hash", "namespace": "pid"}, FIRST, CITY], tmp_path
    )
    config["sources"]["orders"] = {
        **config["sources"]["people"],
        "path": str(tmp_path / "orders.csv"),
    }
    config["tables"].append(
        {
            "name": "orders",
            "columns": [
                {"name": "order_id", "strategy": "passthrough"},
                {"name": "person_id", "strategy": "hash", "namespace": "pid"},
            ],
        }
    )
    config["targets"]["orders"] = {
        "type": "file",
        "format": "csv",
        "path": str(tmp_path / "o2.csv"),
    }
    config["relationships"] = [
        {
            "parent": {"table": "people", "columns": ["id"]},
            "children": [{"table": "orders", "columns": ["person_id"]}],
            "orphan_policy": "preserve",
            "namespace": "pid",
        }
    ]
    dump = PipelineConfig.model_validate(config).model_dump()
    ledger = tmp_path / "ledger"
    monkeypatch.setenv(_route_ledger.LEDGER_ENV, str(ledger))
    assert _route_ledger.install()
    try:
        result = run_pipeline(
            dump,
            sources={"people": people, "orders": orders},
            engine_version="key-one-e3",
            key_provider=THROWAWAY_KEY_PROVIDER,
            execution_mode="sequential",
        )
    finally:
        _route_ledger.uninstall()
    records = [
        json.loads(line) for f in ledger.glob("*.jsonl") for line in f.read_text().splitlines()
    ]
    assert "sequential" in [r["route"] for r in records if "route" in r], records
    out = result.outputs["people"].to_pylist()
    assert out[0]["first_name"] == out[2]["first_name"]
    assert out[0]["city"] == out[2]["city"]
    assert out[3]["city"] is None


def test_default_faker_runs_chunked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-E12: the route ledger names the chunked lane for the default rule."""
    records = _ledger_records(tmp_path, monkeypatch, auto_chunk_threshold_rows=1, chunk_size_rows=2)
    assert any(r.get("chunked") for r in records), records


def test_out_of_core_gate_admits_the_default_and_declines_position(tmp_path: Path) -> None:
    """AT-E12: the out-of-core gate admits the compiled default rule. A position-mode `faker`
    rule stays declined there, so the default is what gains the route."""
    write_people(tmp_path)

    def gate(columns: list[dict[str, Any]]) -> tuple[bool, str | None]:
        dump = PipelineConfig.model_validate(one_table_config(columns, tmp_path)).model_dump()
        plan = compile_plan(
            dump, profile_source(dump, seed=1), decoy_engine_version="test", sources=NO_SOURCES
        )
        [(_, table_seed)] = plan.seed_envelope.per_table
        seed = dict(table_seed.per_column)["first_name"]
        shape = payload_shape({"f": (strs(SRC), seed)})
        return out_of_core_admission(shape.plan, registry=s.REGISTRY, graph=shape.graph)

    assert gate(k_columns()) == (True, None)
    declined = gate(k_columns(first_name={"deterministic": False}))
    assert declined == (False, "out_of_core_faker_pool_unsupported")


NAME_POOL = [f"n{i}" for i in range(12)]


@settings(
    derandomize=True,
    database=None,
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    names=st.lists(st.sampled_from(NAME_POOL), min_size=1, max_size=200),
    seed=st.randoms(use_true_random=False),
)
def test_order_and_subset_invariance(names: list[str], seed: Any, tmp_path_factory: Any) -> None:
    """AT-E13: any permutation and any subset keep each row's values from the full run."""
    tmp = tmp_path_factory.mktemp("e13")
    n = len(names)
    table = {
        "id": [str(i) for i in range(n)],
        "first_name": names,
        "city": [f"c{ord(x[-1]) % 5}" for x in names],
    }
    full = rows_by_id(k_columns(), tmp, data=table)
    order = list(range(n))
    seed.shuffle(order)
    keep = order[: max(1, n // 2)]
    part = {k: [v[i] for i in keep] for k, v in table.items()}
    got = rows_by_id(k_columns(), tmp, data=part)
    assert got == {i: full[i] for i in got}
    assert set(got) == {table["id"][i] for i in keep}


def _bound_pair_config(tmp_path: Path, *, written: bool) -> dict[str, Any]:
    """Two tables whose `first_name` rules join through a config relationship namespace, or by
    writing that namespace on both rules."""
    rule = {"name": "first_name", "strategy": "faker", "provider": "person_first_name"}
    if written:
        rule["namespace"] = "person_name"
    names = ("people", "staff")
    config: dict[str, Any] = {
        "version": 2,
        "global_settings": {},
        "sources": {
            n: {
                "type": "file",
                "format": "csv",
                "has_header": True,
                "path": str(tmp_path / f"{n}.csv"),
            }
            for n in names
        },
        "tables": [
            {"name": n, "columns": [{"name": "id", "strategy": "passthrough"}, dict(rule)]}
            for n in names
        ],
        "targets": {
            n: {"type": "file", "format": "csv", "path": str(tmp_path / f"{n}_out.csv")}
            for n in names
        },
    }
    if not written:
        config["relationships"] = [
            {
                "parent": {"table": "people", "columns": ["first_name"]},
                "children": [{"table": "staff", "columns": ["first_name"]}],
                "orphan_policy": "preserve",
                "namespace": "person_name",
            }
        ]
    return config


def _bound_pair_rows(tmp_path: Path, *, written: bool, **run_kwargs: Any) -> Any:
    tables = {
        n: pa.table(
            {"id": [str(i) for i in range(8)], "first_name": [f"n{i % 3}" for i in range(8)]}
        )
        for n in ("people", "staff")
    }
    for n, t in tables.items():
        pacsv.write_csv(t, tmp_path / f"{n}.csv")
    dump = PipelineConfig.model_validate(_bound_pair_config(tmp_path, written=written)).model_dump()
    result = run_pipeline(
        dump,
        sources=tables,
        engine_version="key-one-e3",
        key_provider=THROWAWAY_KEY_PROVIDER,
        **run_kwargs,
    )
    return {n: result.outputs[n].to_pylist() for n in tables}


@pytest.mark.parametrize(
    "run_kwargs",
    [
        {},
        {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 3},
    ],
    ids=["whole-frame", "chunked"],
)
def test_a_relationship_bound_rule_masks_as_the_written_namespace(
    tmp_path: Path, run_kwargs: dict[str, Any]
) -> None:
    """Route equality: the relationship-bound config and the written-namespace config give the
    same rows, and the two tables agree."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    via_relationship = _bound_pair_rows(tmp_path / "a", written=False, **run_kwargs)
    via_written = _bound_pair_rows(tmp_path / "b", written=True, **run_kwargs)
    assert via_relationship == via_written
    assert [r["first_name"] for r in via_relationship["people"]] == [
        r["first_name"] for r in via_relationship["staff"]
    ]


def test_out_of_core_gate_sees_the_bound_namespace_in_the_seed(tmp_path: Path) -> None:
    write_people(tmp_path)
    for n in ("people", "staff"):
        pacsv.write_csv(pa.table({"id": ["1"], "first_name": ["a"]}), tmp_path / f"{n}.csv")
    dump = PipelineConfig.model_validate(_bound_pair_config(tmp_path, written=False)).model_dump()
    plan = compile_plan(
        dump, profile_source(dump, seed=1), decoy_engine_version="test", sources=NO_SOURCES
    )
    for _, table_seed in plan.seed_envelope.per_table:
        seed = dict(table_seed.per_column)["first_name"]
        assert seed.namespace == "person_name"
        shape = payload_shape({"f": (strs(SRC), seed)})
        assert out_of_core_admission(shape.plan, registry=s.REGISTRY, graph=shape.graph) == (
            True,
            None,
        )
