"""Shared stage drivers for the stage-scratch tests: one post-scan run and one subset run.

The kill test runs them in a child process, the arena-count tests in this one. All values are
made up."""

from __future__ import annotations

from pathlib import Path

from decoy_engine import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.subset import sample_request
from tests.unit.execution import _sample_run_support as subset_sup
from tests.unit.execution.post_scan.test_loader_tee import _job, _loaded
from tests.unit.execution.post_scan.test_wiring import _config, _run

STAGES = ("post_scan", "post_scan_loader", "subset")


def run_stage(stage: str, work: Path) -> None:
    """One run that enters the named stage. `work` is a scratch directory the caller owns."""
    if stage == "post_scan":
        cfg = _config(work, integrity=True)
        _run(cfg, "sequential", sink=ParquetTransactionalSink(work / "published"))
    elif stage == "post_scan_loader":
        cfg, _parent, _child = _job(work)
        cfg["post_scan"] = {"integrity": True}
        _loaded(cfg)
    elif stage == "subset":
        cfg, _data, lazy = subset_sup.chain_job(work)
        run_pipeline(cfg, lazy, engine_version="t", subset_request=sample_request(cfg, rows=5))
    else:
        raise ValueError(stage)
