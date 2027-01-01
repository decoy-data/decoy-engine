"""A linked job with a declared column type does not write to a sink that asks for its written
keys to be checked: it is not admitted, and a run that asks anyway is refused before any write.
A caller keeps such a job on the resident path. The out_of_core route takes no declared type, so
the job that would stream through it without types is a sequential one with them. All values are
made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig, written_keys_admitted
from decoy_engine.execution import _pipeline_route_dispatch as dispatch
from decoy_engine.execution._errors import ExecutionError
from tests.unit.execution.post_scan import test_written_keys as written

INTEGER: dict[str, Any] = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(written.SECRET_VAR, "5a" * 32)


def _config(tmp_path: Path, *, orphan: bool, typed: bool = True) -> dict[str, Any]:
    """The keys are spelled "000003" in the source; the declared type reads them as 3."""
    parents = [f"{i:06d}" for i in range(40)]
    children = [parents[i % 40] for i in range(400)]
    if orphan:
        children[-1] = "000999"
    tables = {"p": pa.table({"id": parents}), "c": pa.table({"pid": children})}
    sources = {}
    for name, table in tables.items():
        pq.write_table(table, tmp_path / f"{name}.parquet")
        sources[name] = {
            "type": "file",
            "format": "parquet",
            "path": str(tmp_path / f"{name}.parquet"),
        }
    key = {"strategy": "hash", "namespace": "k", **(INTEGER if typed else {})}
    raw = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": f"env:{written.SECRET_VAR}"},
        "sources": sources,
        "tables": [
            {"name": "p", "columns": [{"name": "id", **key}]},
            {"name": "c", "columns": [{"name": "pid", **key}]},
        ],
        "relationships": [written._link("p", "id", "c", "pid", "k")],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"{tmp_path}/o-{n}.parquet"}
            for n in tables
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _routes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    taken: list[str] = []
    real = dispatch._checks_written_keys

    def spy(ctx: Any, decision: Any, gate: Any) -> bool:
        taken.append(decision.route)
        return real(ctx, decision, gate)

    monkeypatch.setattr(dispatch, "_checks_written_keys", spy)
    return taken


def _outcome(config: dict[str, Any], **kw: Any) -> str:
    try:
        written._run(config, **kw)
    except ExecutionError as error:
        return str(error.code)
    return "published"


@pytest.mark.parametrize("orphan", [False, True], ids=["clean", "orphan"])
def test_a_typed_linked_job_is_refused_before_any_write(
    orphan: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, orphan=orphan)
    assert not written_keys_admitted(config, written._lazy(config))
    taken = _routes(monkeypatch)
    sink = written.WrittenSink()

    outcome = _outcome(config, sink=sink)

    refusal = str(reasons.runtime.POST_SCAN_INTEGRITY_SINK_UNREADABLE)
    assert (taken, outcome) == (["sequential"], refusal)
    assert sink.tables == {} and not sink.committed


def test_the_same_job_without_types_is_admitted_and_goes_out_of_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, orphan=False, typed=False)
    assert written_keys_admitted(config, written._lazy(config))
    taken = _routes(monkeypatch)
    sink = written.WrittenSink()

    assert _outcome(config, sink=sink) == "published"
    assert taken == ["out_of_core"] and sink.committed
