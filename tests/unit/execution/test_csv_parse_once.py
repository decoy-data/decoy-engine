"""CSV-READ-ONCE C1 (AT-8): a linked job that takes the resident fallback parses each CSV once
before the `mask` phase, not once to count its rows and again to read it whole."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.execution import run_pipeline
from decoy_engine.execution.pipeline import _lazy_input
from decoy_engine.profile import _lazy_csv
from decoy_engine.progress import CallbackSink, PhaseEvent
from tests._declared_schema import declare_rest
from tests.unit.execution import _sample_run_support as sr

ROWS = 40


def chain_job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three CSV tables: `customers` <- `accounts` <- `orders`, all on one key namespace.

    `accounts.customer_id` is a child key and a parent key at once, which makes the FK dtype
    hazard fire, so bounded admission declines and the run takes the resident fallback."""
    data = _chain()
    descriptors: dict[str, Any] = {}
    for name, table in data.items():
        pacsv.write_csv(table, tmp_path / f"{name}.csv")
        descriptors[name] = {
            "type": "file",
            "format": "csv",
            "path": str(tmp_path / f"{name}.csv"),
            "has_header": True,
        }
    key = {"name": "customer_id", "strategy": "hash", "namespace": "cust"}
    raw: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": f"env:{sr.VAR}"},
        "sources": descriptors,
        "tables": [
            {"name": "customers", "columns": [key]},
            {"name": "accounts", "columns": [key, {"name": "acct", "strategy": "redact"}]},
            {"name": "orders", "columns": [key, {"name": "oid", "strategy": "redact"}]},
        ],
        "relationships": [
            _edge("customers", "accounts"),
            _edge("accounts", "orders"),
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"out_{n}.parquet")}
            for n in data
        },
    }
    cfg = PipelineConfig.model_validate(declare_rest(raw)).model_dump()
    return cfg, sr.lazy_sources(cfg)


def _edge(parent: str, child: str) -> dict[str, Any]:
    return {
        "parent": {"table": parent, "columns": ["customer_id"]},
        "children": [{"table": child, "columns": ["customer_id"]}],
        "orphan_policy": "preserve",
        "namespace": "cust",
    }


def _chain() -> dict[str, pa.Table]:
    ids = [f"C{i}" for i in range(ROWS)]
    return {
        "customers": pa.table({"customer_id": ids}),
        "accounts": pa.table({"customer_id": ids, "acct": [f"A{i}" for i in range(ROWS)]}),
        "orders": pa.table({"customer_id": ids, "oid": [f"O{i}" for i in range(ROWS)]}),
    }


def test_each_linked_csv_is_parsed_once_before_the_mask_phase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(sr.VAR, "ab" * 32)
    data = _chain()
    cfg, sources = chain_job(tmp_path)
    marker: list[str] = []
    full_reads: dict[str, int] = dict.fromkeys(data, 0)
    whole: list[str] = []

    real_read = _lazy_csv.read_csv_source

    def read_spy(path: Any, dialect: Any, *a: Any, **kw: Any) -> Any:
        chunks = real_read(path, dialect, *a, **kw)
        if kw.get("chunksize") is None or marker:
            return chunks
        table = kw["table"]

        def counted() -> Any:
            rows = 0
            for frame in chunks:
                rows += len(frame)
                yield frame
            if rows == ROWS:
                full_reads[table] += 1

        return counted()

    real_materialize = _lazy_input.materialize_source

    def materialize_spy(value: Any) -> Any:
        if hasattr(value, "table") and not marker:
            whole.append(value.table)
        return real_materialize(value)

    def on_event(event: Any) -> None:
        if isinstance(event, PhaseEvent) and event.name == "mask" and not marker:
            marker.append(event.name)

    monkeypatch.setattr(_lazy_csv, "read_csv_source", read_spy)
    monkeypatch.setattr(_lazy_input, "materialize_source", materialize_spy)
    run_pipeline(
        cfg,
        sources,
        engine_version="at8",
        tuning=RunTuning(resident_fallback=True),
        progress=CallbackSink(on_event),
    )
    assert marker, "the run never reached the mask phase"
    assert sorted(whole) == sorted(data), "the fixture did not take the resident fallback"
    assert full_reads == dict.fromkeys(data, 1)
