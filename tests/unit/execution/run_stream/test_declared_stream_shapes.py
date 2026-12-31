"""A streamed declared job writes the types of the whole-table run, streams several tables one by
one, stages in plan order, and keeps no state per bad cell."""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
import textwrap
import tracemalloc
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import declared_needs_resident, profile_descriptors
from decoy_engine.declared_casting._boundary import DeclaredCastRun
from decoy_engine.declared_casting._eligibility import chunk_stability
from decoy_engine.execution import _pipeline_full_frame as full_frame
from decoy_engine.execution import run_pipeline, stream_precheck
from decoy_engine.execution._errors import DeclaredCastValueError
from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract
from decoy_engine.profile import build_lazy_source
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution.run_stream import _support as rs

CHUNK = 7
INTEGER: dict[str, Any] = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
TEXT: dict[str, Any] = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}


def _config(folder: Path, tables: dict[str, tuple[pa.Table, dict[str, Any]]]) -> dict[str, Any]:
    """One Parquet source per table; `v` is the declared passthrough column."""
    sources, targets, entries = {}, {}, []
    for name, (data, declared) in tables.items():
        path = folder / f"{name}.parquet"
        pq.write_table(data, path)
        sources[name] = {"type": "file", "format": "parquet", "path": str(path)}
        targets[name] = {"type": "file", "format": "parquet", "path": f"/dev/null.{name}"}
        entries.append(
            {"name": name, "columns": [{"name": "v", "strategy": "passthrough", **declared}]}
        )
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": sources,
        "tables": entries,
        "targets": targets,
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _run(cfg: dict[str, Any], **knobs: Any) -> Any:
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(cfg).items()}
    knobs.setdefault("key_provider", THROWAWAY_KEY_PROVIDER)
    return run_pipeline(cfg, sources, engine_version=rs.ENGINE_VERSION, **knobs)


def _resident(cfg: dict[str, Any]) -> Any:
    return _run(
        cfg, execution_mode="full_frame", auto_chunk=False, tuning=RunTuning(unified_slice=False)
    )


def _streamed(cfg: dict[str, Any], sink: Any, mode: str) -> Any:
    return _run(
        cfg,
        sink=sink,
        execution_mode=mode,
        chunk_size_rows=CHUNK,
        auto_chunk_threshold_rows=1 if mode == "auto" else 10,
    )


@pytest.mark.parametrize("mode", ["auto", "stream"])
@pytest.mark.parametrize(
    ("data", "declared"),
    [
        (pa.table({"v": pa.array([], pa.string())}), INTEGER),
        (pa.table({"v": pa.array(["a", "bb"] * 20, pa.large_string())}), TEXT),
        (pa.table({"v": pa.array([], pa.large_string())}), TEXT),
    ],
    ids=["empty-declared-integer", "large-string-declared-text", "empty-large-string-text"],
)
def test_the_written_types_are_those_of_the_whole_table_run(
    data: pa.Table, declared: dict[str, Any], mode: str, tmp_path: Path
) -> None:
    cfg = _config(tmp_path, {"t": (data, declared)})
    sink, target = rs.real_sink(tmp_path)
    result = _streamed(cfg, sink, mode)
    # An `auto` run of no rows is below every threshold, so it returns the table as before.
    streamed = mode == "stream" or data.num_rows > 0
    assert (result.outputs == {}) is streamed
    written = pq.read_table(target / "t.parquet") if streamed else result.outputs["t"]
    expected = _resident(cfg).outputs["t"]
    assert written.schema.types == expected.schema.types
    assert written.to_pydict() == expected.to_pydict()


@pytest.mark.parametrize("mode", ["auto", "stream"])
def test_unlinked_declared_tables_stream_one_by_one(
    mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = {
        "a": (pa.table({"v": [str(i) for i in range(50)]}), INTEGER),
        "b": (pa.table({"v": [str(-i) for i in range(60)]}), INTEGER),
    }
    cfg = _config(tmp_path, data)
    whole = _resident(cfg)
    sink, target = rs.real_sink(tmp_path)

    pre_mask = DeclaredCastRun.pre_mask

    def no_whole_table(self: Any, sources: Any, split: Any = None) -> Any:
        out = pre_mask(self, sources, split)
        assert split is not None and set(split.dispatched) == set(data)
        assert not self._whole, "a streamed table was cast as a whole"
        return out

    monkeypatch.setattr(DeclaredCastRun, "pre_mask", no_whole_table)
    result = _streamed(cfg, sink, mode)

    assert result.outputs == {}
    assert sink.batches["a"] and sink.batches["b"]
    for name in data:
        got = pq.read_table(target / f"{name}.parquet")
        assert got.schema.types == whole.outputs[name].schema.types
        assert got.to_pydict() == whole.outputs[name].to_pydict()
    assert result.quality_metrics["declared_casting"] == whole.quality_metrics["declared_casting"]


def test_the_executor_runs_the_split_that_routing_decided(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With declared tables too: the cast run goes along in the same object."""
    data = {
        "a": (pa.table({"v": [str(i) for i in range(50)]}), INTEGER),
        "b": (pa.table({"v": [str(i) for i in range(50)]}), INTEGER),
    }
    cfg = _config(tmp_path, data)
    decided: list[Any] = []
    real = full_frame.run_full_frame_route

    def spy(ctx: Any, decision: Any, **kwargs: Any) -> Any:
        decided.append(decision.split)
        return real(ctx, decision, **kwargs)

    monkeypatch.setattr(full_frame, "run_full_frame_route", spy)
    ran = mt.spy_split(monkeypatch)
    sink, _target = rs.real_sink(tmp_path)
    _streamed(cfg, sink, "auto")

    ((split,),) = [decided]
    ((args, _kwargs),) = ran
    assert split is not None and args[0] is split
    assert set(split.shared["cast_run"].tables()) == set(data)


@pytest.mark.parametrize("mode", ["auto", "stream"])
def test_a_late_bad_value_in_the_second_table_publishes_neither(mode: str, tmp_path: Path) -> None:
    data = {
        "a": (pa.table({"v": [str(i) for i in range(50)]}), INTEGER),
        "b": (pa.table({"v": [str(i) for i in range(50)] + ["x"]}), INTEGER),
    }
    cfg = _config(tmp_path, data)
    sink, target = rs.real_sink(tmp_path)

    with pytest.raises(DeclaredCastValueError):
        _streamed(cfg, sink, mode)

    assert sink.batches["a"], "the first table was not staged"
    assert ("commit",) not in sink.calls and ("abort",) in sink.calls
    assert not list(target.glob("*.parquet"))


@pytest.mark.parametrize(
    "declared", [{"error_policy": []}, {"logical_type": []}], ids=["policy", "type"]
)
def test_a_value_that_cannot_be_hashed_gets_the_refusal(declared: dict[str, Any]) -> None:
    column = {"name": "v", "logical_type": "integer", **declared}
    assert stream_precheck({"tables": [{"name": "t", "columns": [column]}]}) is not None


_SEEDED = textwrap.dedent(
    """
    import json, sys
    from tests.unit.execution.run_stream.test_declared_stream_shapes import _first_refusal
    print(json.dumps(_first_refusal(sys.argv[1])))
    """
)


def _linked(folder: Path) -> dict[str, Any]:
    keys = [f"k{i}" for i in range(20)]
    tables = {}
    for name, column in (("p", "id"), ("c", "pid")):
        path = folder / f"{name}.parquet"
        pq.write_table(pa.table({column: keys, "v": ["1"] * 9 + ["x"] + ["2"] * 10}), path)
        tables[name] = (column, str(path))
    raw = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": p} for n, (_, p) in tables.items()
        },
        "tables": [
            {
                "name": n,
                "columns": [
                    {"name": c, "strategy": "hash", "namespace": "k"},
                    {"name": "v", "strategy": "passthrough", **INTEGER},
                ],
            }
            for n, (c, _) in tables.items()
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["pid"]}],
                "orphan_policy": "fail",
                "namespace": "k",
            }
        ],
        "targets": {
            n: {"type": "file", "format": "parquet", "path": f"/dev/null.{n}"} for n in tables
        },
    }
    return PipelineConfig.model_validate(raw).model_dump()


def _first_refusal(folder: str) -> dict[str, Any]:
    cfg = _linked(Path(folder))
    sink, _ = rs.real_sink(Path(folder), "out")
    try:
        _run(cfg, sink=sink, execution_mode="out_of_core")
    except Exception as exc:
        return {"counts": exc.declared_casting_counts}  # type: ignore[attr-defined]
    return {}


def test_linked_tables_are_staged_in_plan_order_whatever_the_hash_seed(tmp_path: Path) -> None:
    seen = []
    for seed in ("0", "1", "2", "3"):
        folder = tmp_path / seed
        folder.mkdir()
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run(  # noqa: S603 (this interpreter, fixed arguments)
            [sys.executable, "-c", _SEEDED, str(folder)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert done.returncode == 0, done.stderr[-2000:]
        seen.append(json.loads(done.stdout.strip().splitlines()[-1]))
    assert seen[0]["counts"]["by_table"].keys() == {"c"}
    assert all(other == seen[0] for other in seen)


@pytest.mark.serial
def test_bad_cells_under_null_leave_no_state_behind(tmp_path: Path) -> None:
    cfg = _config(tmp_path, {"t": (pa.table({"v": ["x"]}), {**INTEGER, "error_policy": "null"})})
    plan = compile_declared_casting_contract(cfg)
    chunk = pa.table({"v": ["x"] * 2_000})

    def retained(chunks: int) -> int:
        run = DeclaredCastRun(plan)
        gc.collect()
        tracemalloc.start()
        try:
            for n in range(chunks):
                run.cast_batch("t", chunk, offset=n * chunk.num_rows)
            gc.collect()
            return tracemalloc.get_traced_memory()[0]
        finally:
            tracemalloc.stop()

    small, large = retained(10), retained(80)
    assert large < small + 500_000


@pytest.mark.parametrize("policy", [None, "fail", "null"])
def test_the_policies_that_stream(policy: str | None) -> None:
    column = {"name": "v", "logical_type": "integer"}
    if policy is not None:
        column["error_policy"] = policy
    assert stream_precheck({"tables": [{"name": "t", "columns": [column]}]}) is None


def test_an_unknown_policy_is_not_admitted_as_streaming() -> None:
    column = {"name": "v", "logical_type": "integer", "error_policy": "skip"}
    assert stream_precheck({"tables": [{"name": "t", "columns": [column]}]}) is not None


@pytest.mark.parametrize(
    "declared",
    [
        TEXT,
        INTEGER,
        {"logical_type": "date", "parse_format": {"id": "date/iso8601/v1"}},
        {
            "logical_type": "decimal",
            "parse_format": {"id": "decimal/plain/v1", "precision": 10, "scale": 2},
        },
    ],
    ids=["string", "integer", "date", "decimal"],
)
def test_the_types_that_stream_are_the_chunk_stable_ones(declared: dict[str, Any]) -> None:
    config = {"tables": [{"name": "t", "columns": [{"name": "v", **declared}]}]}
    stable, _ = chunk_stability(config, "t")
    assert declared_needs_resident(config) == ("v" not in stable)
