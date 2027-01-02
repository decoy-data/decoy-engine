"""What a run still holds of its source spellings when it seals is what the check still has to read,
which is nothing. A cast keeps the text of its own batch or table, never for the run: a route that
writes its batches to a sink keeps none, whatever would keep a chunked lane's output resident, and
one table cast whole does not turn capture on for another. Sequential with a sink keeps the text of
the table it holds until that table's judge has run, then nothing. All values are made up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from decoy_engine.declared_casting import DeclaredCastRun, profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.profile import build_lazy_source
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.execution._r3_scenarios import without_companion
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import _texts
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _job
from tests.unit.execution.run_stream import test_declared_stream_shapes as shapes

CASES = [(r, s) for r in ROUTES for s in (True, False) if not (r == "chunked" and not s)]


@pytest.mark.parametrize("quarantine", [False, True], ids=["plain", "quarantine-on"])
@pytest.mark.parametrize(
    "route, sink", CASES, ids=[f"{r}-{'sink' if s else 'collected'}" for r, s in CASES]
)
def test_a_finished_run_holds_no_source_spelling(
    route: str, sink: bool, quarantine: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: list[bool] = []
    real = DeclaredCastRun.finish

    def finish(self: DeclaredCastRun) -> Any:
        held.append(bool(getattr(self, "_texts", None)))
        return real(self)

    monkeypatch.setattr(DeclaredCastRun, "finish", finish)
    config = _job(tmp_path, route, _texts())
    if quarantine:  # a consumer that keeps a chunked lane's output resident
        config["quarantine"] = {
            "enabled": True,
            "output_path": str(tmp_path / "q.jsonl"),
            "triggers": ["format_error"],
        }
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    knobs = dict(ROUTES[route])
    if sink:
        knobs["sink"] = ParquetTransactionalSink(tmp_path / "out")

    with without_companion():
        if route == "chunked" and quarantine:  # a stream run cannot keep its output resident
            with pytest.raises(ExecutionError) as refused:
                run_pipeline(config, sources, engine_version="held", **knobs)
            assert refused.value.code == reasons.runtime.STREAMING_UNAVAILABLE
            return
        run_pipeline(config, sources, engine_version="held", **knobs)

    assert held == [False]


def _held_at_finish(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """The rows of source text each table still holds when the cast run seals."""
    held: dict[str, int] = {}
    real = DeclaredCastRun.finish

    def finish(self: DeclaredCastRun) -> Any:
        texts = getattr(self, "_texts", None)
        if texts:
            held.update({name: len(rows) for name, rows in texts._rows.items()})
        return real(self)

    monkeypatch.setattr(DeclaredCastRun, "finish", finish)
    return held


def _declared_tables(rows: int, shared: str | None = None) -> dict[str, Any]:
    data = pa.table({"v": [f"{i:06d}" for i in range(rows)]})
    return {
        name: (data, {**shapes.INTEGER, "strategy": "hash", "namespace": shared or name})
        for name in ("a", "b")
    }


def test_two_streamed_tables_of_a_split_keep_no_spelling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = _held_at_finish(monkeypatch)
    config = shapes._config(tmp_path, _declared_tables(40))
    config["post_scan"] = {"integrity": True}
    sink, target = shapes.rs.engine_sink(tmp_path)

    result = shapes._streamed(config, sink, "stream")

    assert result.outputs == {}
    assert all((target / f"{name}.parquet").exists() for name in ("a", "b"))
    assert held == {}


def test_a_small_resident_table_does_not_turn_capture_on_for_a_lazy_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Out of core stages its declared tables in name order: the resident `c` is cast whole, then
    the lazy `t` is cast batch by batch into a sink."""
    held = _held_at_finish(monkeypatch)
    texts = _texts()
    config = _job(tmp_path, "out-of-core", texts)
    numbers = [f"{i:06d}" for i in range(len(texts["s"]))]
    (tmp_path / "c.csv").write_text(
        "ref,m\n" + "".join(f"{k},{m}\n" for k, m in zip(texts["s"], numbers, strict=True))
    )
    declared = {"logical_type": "integer", "parse_format": {"id": "integer/ascii/v1"}}
    next(t for t in config["tables"] if t["name"] == "c")["columns"].append(
        {"name": "m", "strategy": "hash", "namespace": "m", **declared}
    )
    config = PipelineConfig.model_validate(config).model_dump()
    lazy = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    types = pacsv.ConvertOptions(column_types={"ref": pa.string(), "m": pa.string()})
    sources = {"c": pacsv.read_csv(tmp_path / "c.csv", convert_options=types), "t": lazy["t"]}

    with without_companion():
        run_pipeline(
            config,
            sources,
            engine_version="held",
            execution_mode="out_of_core",
            sink=ParquetTransactionalSink(tmp_path / "out"),
            key_provider=THROWAWAY_KEY_PROVIDER,
        )

    assert held == {}
