"""A leaking column never leaves a clean report because nothing judged it. For each route, source
kind and sink, a run ends blocked, refused, or carries the explicit deferred mark; a run that
returns no mark and no block has judged the leak. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from decoy_engine._execution_error import ExecutionError
from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.errors import PipelineValidationError
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.out_of_core import _mask
from decoy_engine.profile import build_lazy_source
from decoy_engine.verification.postmask import PostScanBlockedError
from tests._declared_schema import file_schemas
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import _texts, _unchanged
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _job

KINDS = ("lazy", "resident", "loader")


def _leak(monkeypatch: pytest.MonkeyPatch, fired: list[str]) -> None:
    """The mask of `s` does not fire, in the handlers and in the out-of-core masker."""
    _unchanged(monkeypatch, "s")
    from decoy_engine.execution._strategies._hash import HashStrategyHandler

    real_run = HashStrategyHandler.run

    def run(self: Any, df: Any, name: str, plan: Any, ctx: Any) -> Any:
        if name == "s":
            fired.append(name)
        return real_run(self, df, name, plan, ctx)

    monkeypatch.setattr(HashStrategyHandler, "run", run)
    real_column = _mask.mask_column

    def column(values: Any, seed: Any, mask_key: bytes, **kwargs: Any) -> Any:
        if kwargs.get("column") == "s":
            fired.append("s")
            return values
        return real_column(values, seed, mask_key, **kwargs)

    monkeypatch.setattr(_mask, "mask_column", column)


def _table(config: dict[str, Any], schemas: dict[str, pa.Schema], name: str) -> pa.Table:
    types = pacsv.ConvertOptions(column_types=schemas[name])
    return pacsv.read_csv(config["sources"][name]["path"], convert_options=types)


def _inputs(config: dict[str, Any], kind: str) -> dict[str, Any]:
    schemas = file_schemas(config)
    if kind == "lazy":
        return {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    if kind == "resident":
        return {n: _table(config, schemas, n) for n in config["sources"]}
    return {}


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("route", ROUTES)
def test_a_leaking_column_is_never_reported_clean_without_a_judgement(
    route: str, kind: str, sink: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if route == "chunked" and not sink:
        pytest.skip("a stream run needs a sink")
    fired: list[str] = []
    _leak(monkeypatch, fired)
    config = _job(tmp_path, route, _texts())
    knobs = dict(ROUTES[route])
    if sink:
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "out")
    if kind == "loader":
        schemas = file_schemas(config)
        knobs["source_loader"] = lambda name: _table(config, schemas, name)
        knobs["source_loader_schemas"] = schemas

    try:
        result = run_pipeline(config, _inputs(config, kind), engine_version="judged", **knobs)
    except (PostScanBlockedError, ExecutionError, PipelineValidationError):
        return  # blocked or refused: honest
    if not fired:
        pytest.skip("the leak did not fire on this lane")
    # Nothing blocked: the run must say it was not judged.
    assert "post_scan_gate_deferred" in result.quality_metrics
