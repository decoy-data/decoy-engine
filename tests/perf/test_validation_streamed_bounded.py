"""EXPECT-OFF-ROUTE V6: validator state on a streamed run is bounded, whatever the table size.

A 2M-row table streams to the reference sink with `leak_check` and `regex_match`, both failing on
every row. The session keeps at most `FINDING_INDEX_CAP` positions per finding, so its retained state
stays under a fixed bound, and the run's peak RSS stays near the same run with no validators. Each run
is its own process so one peak does not hide in the other. The wall time of both runs is printed for
the slice record; the lazy source is read a second time, scoped to the compared columns.

Excluded from the default suite (`benchmark`); run with `-m benchmark`.
"""

from __future__ import annotations

import multiprocessing as mp
import resource
import time
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytestmark = pytest.mark.benchmark

ROWS = 2_000_000
BATCH = 250_000
RSS_SLACK_MB = 64  # growth allowed when the table doubles; batch-sized working memory is constant
BASE_ROUTE = ("full_frame", "no_relationships")  # recorded on the a1 ledger commit, all three runs
STATE_BOUND = 2 * 10_000 * 8 + 64 * 1024  # two findings at the index cap, plus 64 KiB


def _write_source(path: Path, rows: int = ROWS) -> None:
    writer: pq.ParquetWriter | None = None
    for start in range(0, rows, BATCH):
        ids = [f"v{i}" for i in range(start, min(start + BATCH, rows))]
        table = pa.table({"h": ids, "r": ids})
        writer = writer or pq.ParquetWriter(path, table.schema)
        writer.write_table(table)
    assert writer is not None
    writer.close()


def _worker(path: str, out: str, validators: bool, queue: Any) -> None:
    from decoy_engine.execution import _pipeline_routing, run_pipeline
    from decoy_engine.execution._errors import ExecutionError
    from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
    from decoy_engine.profile._readers import LazySource
    from decoy_engine.validators import ValidationSession, ValidatorFailedError
    from tests._routing_overrides import override_routing

    held: list[int] = []
    real = ValidationSession.finish

    def finish(self: ValidationSession) -> Any:
        held.append(self.retained_bytes())
        return real(self)

    ValidationSession.finish = finish  # type: ignore[method-assign]

    # The validator run raises before an ExecutionResult exists, so read the route at decision time.
    decided: list[tuple[str, str]] = []
    real_resolve = _pipeline_routing.resolve_execution_route

    def resolve(*args: Any, **kwargs: Any) -> Any:
        try:
            route, reason = real_resolve(*args, **kwargs)
        except ExecutionError as exc:
            decided.append(("raised", exc.code))
            raise
        decided.append((route, reason))
        return route, reason

    _pipeline_routing.resolve_execution_route = resolve  # type: ignore[assignment]
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t": {"type": "file", "format": "parquet", "path": path}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "h",
                        "strategy": "truncate",
                        "provider_config": {"length": 100, "keep": "head"},
                    },
                    {"name": "r", "strategy": "passthrough"},
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "/dev/null"}},
    }
    if validators:
        cfg["validators"] = [
            {"name": "leak_check", "params": {"min_rows": 1}},
            {"name": "regex_match", "columns": {"t": ["r"]}, "params": {"pattern": "^$"}},
        ]
    started = time.perf_counter()
    failed = False
    try:
        # A spawned child imports a fresh module, so it applies its own override.
        with override_routing(byte_estimate=False):
            run_pipeline(
                cfg,
                sources={"t": LazySource(Path(path))},
                sink=ParquetTransactionalSink(Path(out)),
                engine_version="v6",
                chunk_size_rows=BATCH,
                auto_chunk_threshold_rows=1,
            )
    except ValidatorFailedError:
        failed = True
    queue.put(
        {
            "seconds": time.perf_counter() - started,
            "rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
            "failed": failed,
            "retained": max(held) if held else 0,
            "route": decided,
        }
    )


def _run(path: Path, out: Path, validators: bool) -> dict[str, Any]:
    ctx = mp.get_context("spawn")
    queue = ctx.Queue()
    proc = ctx.Process(target=_worker, args=(str(path), str(out), validators, queue))
    proc.start()
    record = queue.get(timeout=1700)
    proc.join()
    assert proc.exitcode == 0
    return record


def test_validator_state_and_memory_stay_bounded_on_a_streamed_run(tmp_path: Path) -> None:
    half, full = tmp_path / "half.parquet", tmp_path / "full.parquet"
    _write_source(half, ROWS // 2)
    _write_source(full)
    bare = _run(full, tmp_path / "out_bare", validators=False)
    small = _run(half, tmp_path / "out_half", validators=True)
    big = _run(full, tmp_path / "out_full", validators=True)
    print(f"V6 bare_s={bare['seconds']:.1f} checked_s={big['seconds']:.1f}")
    print(f"V6 bare_rss_mb={bare['rss_mb']:.0f} half_rss_mb={small['rss_mb']:.0f}")
    print(f"V6 full_rss_mb={big['rss_mb']:.0f} retained_bytes={big['retained']}")
    for record in (bare, small, big):
        assert record["route"] == [BASE_ROUTE], "the override must keep the pre-migration route"
    assert big["failed"] is True, "every row fails both checks"
    assert big["retained"] <= STATE_BOUND
    assert big["retained"] <= small["retained"] + 1024, "state must not grow with the table"
    assert big["rss_mb"] <= small["rss_mb"] + RSS_SLACK_MB
