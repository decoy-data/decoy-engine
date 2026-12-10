"""Boundary-corpus scenarios added on top of the two R3 baselines.

Plan: docs/plans/2026-12-10-routing-1x.md section 4.2. Every scenario drives the public
`run_pipeline` and is recorded by the R3 wrappers (`snapshot`, `failure_snapshot`), so the
projection, the companion hiding and the temp-path relocation are the ones the older
baselines use. A scenario is added in a tests-only change; a behavior slice never edits one.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.profile._readers import LazySource
from tests._routing_overrides import override_routing
from tests.parity import _f2_mixed_support as mixed
from tests.unit.execution import _r3_scenarios as r3

KEYS = [str(i % 5) for i in range(40)]
# A null probability of 1.0 on a generated parent column is a shape the mixed route declines
# only after it has generated (tests/parity/test_phase_f_f2_mixed_admission.py, DIRTY).
_DIRTY_PARENT = [
    {"name": "id", "type": "sequence", "start": 0, "step": 1},
    {"name": "tier", "type": "categorical", "categories": ["A", "B"], "null_probability": 1.0},
]


@dataclass(frozen=True)
class Witness:
    """The path a scenario must take: layer-1 route, an optional lane marker and reason."""

    mode: str
    marker: tuple[str, bool] | None = None
    route_reason: str | None = None


def _mixed_run(tmp: Path, **config_kw: Any) -> r3.Run:
    child = mixed.child_table(pa.array(KEYS, pa.string()))
    config = mixed.mixed_config(tmp, child, **config_kw)
    return r3.Run(mixed.run(config, {mixed.CHILD: child}, native_threads=1))


def mixed_success(tmp: Path) -> r3.Run:
    return _mixed_run(tmp)


def mixed_declines_at_run_time(tmp: Path) -> r3.Run:
    """Generation ran, the mixed route declined, and the full-frame route finished the job."""
    return _mixed_run(tmp, parent_columns=_DIRTY_PARENT)


@override_routing(byte_estimate=False)
def stream_no_fk(tmp: Path) -> r3.Run:
    """Strict stream on lazy sources with a streaming sink: the masked rows are in the sink."""
    cfg, _ = r3.single_table(tmp)
    out = tmp / "sink_out"
    lazy = LazySource(Path(cfg["sources"]["t"]["path"]))
    sink = ParquetTransactionalSink(out)
    result = r3._go(
        cfg,
        {"t": lazy},
        sink=sink,
        execution_mode="stream",
        auto_chunk_threshold_rows=10,
        chunk_size_rows=8,
    )
    return r3.Run(result, out)


BOUNDARY_SUCCESS: dict[str, Callable[[Path], r3.Run]] = {
    f.__name__: f for f in (mixed_success, mixed_declines_at_run_time, stream_no_fk)
}

# Scenarios that record a stream split must assert their committed sink tables are not empty.
STREAM_SCENARIOS: frozenset[str] = frozenset({"stream_no_fk"})

WITNESSES: dict[str, Witness] = {
    "mixed_success": Witness("mixed", ("mixed_route", True)),
    "mixed_declines_at_run_time": Witness(
        "full_frame",
        ("mixed_route", False),
        "mixed_runtime_declined:generation-shape-unsupported",
    ),
    "stream_no_fk": Witness("full_frame", ("chunked_route", True), "chunked_admitted"),
}

# No new failure trace in C0 (plan 4.2): F0, P0 and U0 add theirs.
BOUNDARY_FAILURE: dict[str, Callable[[Path], dict[str, Any]]] = {}


@dataclass(frozen=True)
class StageWitness:
    """For a run that raises: the route `execute_route` was called with (None = never called)
    and, for a failure inside a lane, the success scenario that shows the lane running."""

    route: str | None
    twin: str | None = None


# Existing traces whose stage the C0 test checks; later slices add their own failure traces.
STAGE_WITNESSES: dict[str, StageWitness] = {
    "f_reject_before_read": StageWitness(None),
    "f_row_error_fails_closed": StageWitness("full_frame", "ff_legacy_single"),
    "f_row_error_fails_closed_streamed": StageWitness("full_frame", "ff_streamed_sink"),
}


def success_snapshot(name: str, tmp: Path) -> dict[str, Any]:
    with r3.without_companion():
        return r3._relocate(r3.snapshot(BOUNDARY_SUCCESS[name](tmp)), tmp)


def failure_snapshot(name: str, tmp: Path) -> Any:
    with r3.without_companion():
        return r3._relocate(r3.canon(BOUNDARY_FAILURE[name](tmp)), tmp)


def sink_files(run_dir: Path) -> list[Path]:
    return sorted(run_dir.glob("*.parquet")) if run_dir.exists() else []


def read_sink_rows(run_dir: Path) -> int:
    return sum(pq.read_table(p).num_rows for p in sink_files(run_dir))
