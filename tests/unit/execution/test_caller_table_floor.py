"""A caller-held `pa.Table` adds no input bytes to the resident-fit floor.

The caller's buffers can be a memory map or a small slice of a large allocation, so their size
proves nothing about what is resident. The floor counts only bytes the engine allocates itself: a
lazy table it reads, and the pandas copy. A caller table is priced for its pandas reread alone,
where the conversion shape is proven, and the estimate stays incomplete.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import run_pipeline
from decoy_engine.execution._fk_keys import LosslessInts
from decoy_engine.execution.pipeline import _resident_fit as rf
from decoy_engine.execution.pipeline import _sequential_fit as sf
from decoy_engine.execution.pipeline._resident_bytes import (
    caller_table_spec,
    input_bytes,
    lower_bound_bytes,
    resident_spec,
)
from tests.unit.execution import _sample_run_support as sr

pytestmark = pytest.mark.filterwarnings("ignore")

BACKING_ROWS = 4_000_000  # 32 MiB of int64
CEILING = 1 << 20  # above the real need, far below the backing size
EDGES: list[sr.Edge] = [("p", ("id",), "c1", ("pid",)), ("p", ("id",), "c2", ("pid",))]
KW: dict[str, Any] = {"engine_version": "caller-floor-test", "out_of_core_threshold_rows": 1_000}


def _mapped_slice(tmp_path: Path, column: str, values: list[int]) -> pa.Table:
    """A table of `values` that is the head of a memory-mapped array `BACKING_ROWS` long."""
    path = tmp_path / f"{column}.arrow"
    backing = pa.array([*values, *([0] * (BACKING_ROWS - len(values)))], pa.int64())
    schema = pa.schema([(column, pa.int64())])
    with pa.OSFile(str(path), "wb") as sink, pa.ipc.new_file(sink, schema) as writer:
        writer.write_table(pa.table({column: backing}))
    mapped = pa.ipc.open_file(pa.memory_map(str(path))).read_all()
    return mapped.slice(0, len(values))


def _ctx(sources: dict[str, Any]) -> Any:
    return SimpleNamespace(
        caller_sources=sources,
        table_kinds=dict.fromkeys(sources, "mask"),
        source_loader=None,
        prepared=SimpleNamespace(prepared=frozenset(), lazy=frozenset()),
        plan=SimpleNamespace(declared_casting=None),
        config={},
        registry=None,
        graph=None,
    )


def _select_v(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rf, "ctx_lossless", lambda ctx: LosslessInts({"t": frozenset({"v"})}, {}))


def test_a_caller_spec_adds_no_input_bytes() -> None:
    table = pa.table({"v": pa.array(range(100), pa.int64())})
    assert input_bytes([resident_spec(table)]) == 800  # an engine-held table keeps its charge
    assert input_bytes([caller_table_spec(table)]) == 0


def test_a_caller_spec_keeps_its_reread_in_the_floor() -> None:
    table = pa.table({"v": pa.array(range(100), pa.int64())})
    assert lower_bound_bytes([caller_table_spec(table, exact_ints={"v"})]) == 100 * 9


def test_full_frame_pricing_adds_no_input_for_a_caller_table_and_stays_complete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _select_v(monkeypatch)
    table = pa.table({"v": pa.array(range(100), pa.int64())})
    priced = rf._priced_tables(_ctx({"t": table}), ("t",))
    assert priced.complete is True  # the estimate is exact; only the floor term is 0
    assert input_bytes(priced.specs) == 0
    assert lower_bound_bytes(priced.specs) == 100 * 9  # the reread only


def test_sequential_pricing_adds_no_input_for_a_caller_table_and_never_fits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rf, "kill_ceiling", lambda: 1 << 40)
    _select_v(monkeypatch)
    table = pa.table({"v": pa.array(range(100), pa.int64())})
    fit = sf.gather_sequential_fit(_ctx({"t": table}))
    assert fit is not None
    assert fit.lower_bound_bytes == 100 * 9  # the reread only, not the 800 input bytes
    assert fit.verdict == rf.UNKNOWN  # incomplete: the bound alone never proves a fit


def test_a_linked_auto_job_on_a_mapped_slice_does_not_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, routing_overrides: Any
) -> None:
    """A 2-row slice of a 32 MB mapping, under a ceiling smaller than the mapping."""
    monkeypatch.setenv(sr.VAR, "ab" * 32)
    routing_overrides(byte_estimate=False)
    data = {
        "p": pa.table({"id": pa.array([1, 2], pa.int64())}),
        "c1": _mapped_slice(tmp_path, "pid", [1, 2]),
        "c2": pa.table({"pid": pa.array([1, 2, 1, 2], pa.int64())}),
    }
    backing = max(b.size for b in data["c1"].column("pid").chunk(0).buffers() if b)
    assert backing >= 16 << 20
    cfg, _lazy = sr.build(tmp_path, data, EDGES)
    monkeypatch.setattr(rf, "kill_ceiling", lambda: CEILING)
    result = run_pipeline(cfg, data, **KW)  # would raise FK_SEQUENTIAL_CAPACITY_EXCEEDED
    assert set(result.outputs) == set(data)
