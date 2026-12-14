"""MASK-VALUE-KEYED: the one delivery choke point of the acceptance package.

`run_case` is the only function here that calls `run_pipeline` or reads output (the package
guard in `test_delivery_guard.py` fails on any other module that does). It checks, before it
returns rows, that

- every source row came back once, with a null where the source was null;
- Rule A: no delivered value is a source value of the whole job, by typed value or by text;
- Rule B: every delivered value satisfies `case.allowed` for its target;
- with `post_validation`, the product validation passed and, for an ungated scalar `unique` or
  `match` case, evaluated a distinct count for the column.

Tests apply their strict `xfail` only after `run_case` returns, so a delivery defect is never
hidden by an expected failure.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile._readers import LazySource
from tests import _route_ledger
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.mask_value_keyed._cases import Case, Target, cleartext_forms

ROUTES: dict[str, dict[str, Any]] = {
    "whole": {"execution_mode": "full_frame"},
    "chunked": {"auto_chunk_threshold_rows": 1, "chunk_size_rows": 3},
    "sequential": {"execution_mode": "sequential"},
    "out_of_core": {"execution_mode": "out_of_core"},
}

TABLE = "t"
_NESTED_KEEP = "KEEP"


class DeliveryError(AssertionError):
    """A delivered row broke Rule A, Rule B or a shape check. Names the row and target only."""


@dataclass
class Delivered:
    case: Case
    keys: list[Any]
    rows: dict[str, dict[str, Any]]  # rid -> target label -> value (a list for a nested leaf)
    result: Any = None
    records: list[dict[str, Any]] = field(default_factory=list)

    def values(self, target: Target | None = None) -> list[Any]:
        """One delivered value per row in source order; a nested leaf gives its first match."""
        label = (target or self.case.targets[0]).label
        out = []
        for i in range(len(self.keys)):
            cell = self.rows[f"r{i:03d}"][label]
            out.append(cell[0] if isinstance(cell, list) else cell)
        return out

    def by_key(self, target: Target | None = None) -> dict[Any, Any]:
        """key -> delivered value; the same key must always map to one value."""
        mapping: dict[Any, Any] = {}
        for key, value in zip(self.keys, self.values(target), strict=True):
            if key is None:
                continue
            if key in mapping and mapping[key] != value:
                raise DeliveryError(f"key {key!r} delivered two values")
            mapping[key] = value
        return mapping


def _config(
    case: Case,
    tmp: Path,
    table: pa.Table,
    *,
    seed: int | None,
    name: str,
    mutate: Callable[[list[dict[str, Any]]], None] | None,
    with_fk: bool = False,
) -> dict[str, Any]:
    columns = [{"name": "rid", "strategy": "passthrough"}, *case.build(tmp)]
    if mutate is not None:
        mutate(columns)
    if with_fk:
        columns.append({"name": "fk", "strategy": "hash", "namespace": "fk_ns"})
    raw = {
        "version": 2,
        "global_settings": {} if seed is None else {"seed": seed},
        "sources": {name: {"type": "file", "format": "parquet", "path": str(tmp / "t.parquet")}},
        "tables": [{"name": name, "columns": columns}],
        "targets": {
            name: {"type": "file", "format": "parquet", "path": str(tmp / "t.out.parquet")}
        },
    }
    pq.write_table(table, tmp / "t.parquet")
    if with_fk:
        # The sequential and out-of-core routes run only a job with a relationship (a string key on
        # both ends, the pair the out-of-core route admits). `dim` is that parent; the masked column under test is unrelated to it.
        pq.write_table(pa.table({"k": pa.array(["1", "2", "3", "4"])}), tmp / "dim.parquet")
        raw["sources"]["dim"] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / "dim.parquet"),
        }
        raw["targets"]["dim"] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp / "dim.out.parquet"),
        }
        raw["tables"].append(
            {"name": "dim", "columns": [{"name": "k", "strategy": "hash", "namespace": "fk_ns"}]}
        )
        raw["relationships"] = [
            {
                "parent": {"table": "dim", "columns": ["k"]},
                "children": [{"table": name, "columns": ["fk"]}],
                "orphan_policy": "preserve",
                "namespace": "fk_ns",
            }
        ]
    return PipelineConfig.model_validate(raw).model_dump()


def job_cleartext(tables: dict[str, pa.Table], case: Case) -> set[Any]:
    """Every non-null source cell of every masked target, typed and as text. Nested leaves too."""
    found: set[Any] = set()
    for target in case.targets:
        for cell in tables[TABLE].column(target.column).to_pylist():
            if cell is None:
                continue
            if target.leaf is None:
                found |= cleartext_forms(cell)
            else:
                for item in json.loads(cell)["items"]:
                    found |= cleartext_forms(item[target.leaf])
    return found


def _cells(case: Case, target: Target, cell: Any) -> Any:
    if target.leaf is None:
        return cell
    if cell is None:
        return None
    doc = json.loads(cell)
    if doc.get("keep") != _NESTED_KEEP:
        raise DeliveryError(f"{target.label}: the untouched sibling moved")
    leaves = [item.get(target.leaf) for item in doc["items"]]
    if len(leaves) != 2 or any(v is None for v in leaves):
        raise DeliveryError(f"{target.label}: expected both matched leaves, got {len(leaves)}")
    return leaves


def _check(case: Case, source: pa.Table, out_rows: list[dict[str, Any]]) -> dict[str, Any]:
    expected = source.column("rid").to_pylist()
    got = [r["rid"] for r in out_rows]
    if sorted(got) != sorted(expected):
        raise DeliveryError(f"row ids differ: expected {len(expected)} got {len(got)}")
    by_rid = {r["rid"]: r for r in out_rows}
    cleartext = job_cleartext({TABLE: source}, case)
    delivered: dict[str, dict[str, Any]] = {}
    for i, rid in enumerate(expected):
        row = by_rid[rid]
        delivered[rid] = {}
        for target in case.targets:
            src = source.column(target.column)[i].as_py()
            cell = _cells(case, target, row[target.column])
            delivered[rid][target.label] = cell
            if src is None:
                if cell is not None:
                    raise DeliveryError(f"{rid} {target.label}: a null source got a value")
                continue
            for value in cell if isinstance(cell, list) else [cell]:
                if value is None:
                    raise DeliveryError(f"{rid} {target.label}: a populated source went null")
                if value in cleartext or str(value) in cleartext:
                    raise DeliveryError(
                        f"{rid} {target.label}: Rule A, a source value was delivered"
                    )
                if not case.allowed(target, value):
                    raise DeliveryError(f"{rid} {target.label}: Rule B, a value outside the domain")
    return delivered


def _read_output(result: Any, tmp: Path, route: str, name: str) -> list[dict[str, Any]]:
    if route == "out_of_core":
        return pq.read_table(tmp / "published" / f"{name}.parquet").to_pylist()
    return result.outputs[name].to_pylist()


def _product_validation(case: Case, result: Any, expected_distinct: int, name: str) -> None:
    metrics = result.quality_metrics
    failed = [c["code"] for c in metrics.get("failed_checks", [])]
    if failed:
        raise DeliveryError(f"product validation failed: {failed}")
    if case.family in {"U", "M"}:
        counts = metrics["quality_summary"]["distinct_counts"]
        record = counts.get(f"{name}.{case.targets[0].column}")
        if record is None:
            raise DeliveryError("no evaluated distinct count for the unique or match column")
        source_distinct = getattr(record, "source_distinct", None)
        if source_distinct is None:
            source_distinct = record["source_distinct"]
        if source_distinct != expected_distinct:
            raise DeliveryError("the distinct count was not taken over the delivered source")


def run_case(
    case: Case,
    route: str,
    tmp: Path,
    *,
    keys: Sequence[Any] | None = None,
    key_type: pa.DataType | None = None,
    post_validation: bool = False,
    seed: int | None = None,
    key_provider: Any = THROWAWAY_KEY_PROVIDER,
    ledger: bool = False,
    table: pa.Table | None = None,
    table_name: str = TABLE,
    mutate: Callable[[list[dict[str, Any]]], None] | None = None,
    **run_kwargs: Any,
) -> Delivered:
    """Run one case on one route, check the delivery, and return the rows by source key."""
    tmp.mkdir(parents=True, exist_ok=True)
    key_list = list(keys) if keys is not None else _default_keys(case)
    source = table if table is not None else case.source_table(key_list, key_type)
    with_fk = route in {"sequential", "out_of_core"}
    if with_fk:
        source = source.append_column(
            "fk", pa.array([str(1 + i % 4) for i in range(source.num_rows)])
        )
    config = _config(case, tmp, source, seed=seed, name=table_name, mutate=mutate, with_fk=with_fk)
    kwargs: dict[str, Any] = {**ROUTES[route], **run_kwargs}
    sources: dict[str, Any] = {table_name: source}
    if with_fk:
        sources["dim"] = pq.read_table(tmp / "dim.parquet")
    if route == "out_of_core":
        sources = {
            table_name: LazySource(path=tmp / "t.parquet"),
            "dim": LazySource(path=tmp / "dim.parquet"),
        }
        kwargs["sink"] = ParquetTransactionalSink(tmp / "published")
    records: list[dict[str, Any]] = []
    ledger_dir = tmp / "ledger"
    previous = os.environ.get(_route_ledger.LEDGER_ENV)
    if ledger:
        os.environ[_route_ledger.LEDGER_ENV] = str(ledger_dir)
        _route_ledger.install()
    try:
        result = run_pipeline(
            config,
            sources=sources,
            engine_version="mask-value-keyed",
            key_provider=key_provider,
            post_validation=post_validation,
            **kwargs,
        )
    finally:
        if ledger:
            _route_ledger.uninstall()
            if previous is None:
                os.environ.pop(_route_ledger.LEDGER_ENV, None)
            else:
                os.environ[_route_ledger.LEDGER_ENV] = previous
    if ledger:
        records = [
            json.loads(line)
            for f in ledger_dir.glob("*.jsonl")
            for line in f.read_text().splitlines()
        ]
    rows = _check(case, source, _read_output(result, tmp, route, table_name))
    if post_validation:
        distinct = {k for k in key_list if k is not None}
        _product_validation(case, result, len(distinct), table_name)
    return Delivered(case=case, keys=key_list, rows=rows, result=result, records=records)


def _default_keys(case: Case) -> list[Any]:
    base, _ = case.keys("text", 4)
    keys: list[Any] = [base[0], base[1], base[0], None, base[2], base[1]]
    # E3 overwrites a null composite member, so S1 delivers composite groups on populated tuples.
    return [k for k in keys if k is not None] if case.extra.get("no_null") else keys
