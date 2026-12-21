"""G6-3: the schema hold-back spills into the sink's scratch arena, under the one scratch root.

The Parquet sink and the isolated child's staging sink used to spill the hold-back into a
policy-issued `hold` stage beside the target. Each now supplies `open_spill_scratch`, a lazy
`stage_scratch()` opener its scope closes on commit or abort. One sink serves every table of a
run, so each spill takes its own child of the arena. All values are made up."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections import namedtuple
from collections.abc import Callable
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import fileaccess, reasons
from decoy_engine.execution import ExecutionError, run_pipeline
from decoy_engine.execution._isolated_common import StagingSink
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.fileaccess import ScratchArena
from tests.fileaccess.support import RecordingFileAccess, RootRelative
from tests.unit.execution import _auto_chunk_support as support
from tests.unit.execution import _b6a_support as b6a
from tests.unit.execution import _multi_table_support as mt
from tests.unit.execution.test_b6a_output import _LATE_NULL_CHUNKS, _LATE_ROWS

pytestmark = pytest.mark.usefixtures("scratch_env_clean")

ROUTES = ["parquet_sink", "isolated_child"]
TABLES = ("a", "b")


def _late_typed(name: str) -> mt.TableSpec:
    """A table whose `val` column stays null for `_LATE_NULL_CHUNKS` chunks, then resolves."""
    nulls = _LATE_NULL_CHUNKS * support.CHUNK
    dates = [f"2021-{1 + (i % 12):02d}-15" for i in range(_LATE_ROWS - nulls)]
    table = pa.table(
        {
            "h": pa.array([f"{name}{i}@x.example" for i in range(_LATE_ROWS)]),
            "val": pa.array([None] * nulls + dates, pa.string()),
        }
    )
    val = {
        "name": "val",
        "strategy": "bucket_perturb",
        "namespace": f"tier_{name}",
        "provider_config": {"date_format": "%Y-%m-%d", "bucket": "month"},
    }
    return [support.hash_col("h", f"ns_{name}"), val], table


def _job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    return mt.build_job(tmp_path, {name: _late_typed(name) for name in TABLES})


class Seen:
    """What the run did to scratch: arenas opened, their children, and each spill write."""

    def __init__(self, beside: Path) -> None:
        self.beside = beside
        self.arenas: list[ScratchArena] = []
        self.children: list[tuple[int, str]] = []
        self.arenas_at_first_add: int | None = None
        self.spilled: set[int] = set()
        # Keeps each spill alive so a freed spill's `id` cannot be handed to the next one.
        self.spills: list[Any] = []
        self.replayed = 0
        self.left_after_close: list[str] = []
        self.beside_names: set[str] = set()

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from decoy_engine.execution import _chunked_output_sink as sink_mod

        real_fresh = ScratchArena.fresh.__func__  # type: ignore[attr-defined]
        real_dir = ScratchArena.create_dir
        real_add, real_replay = sink_mod._Spill.add, sink_mod._Spill.replay
        real_close = sink_mod._Spill.close
        seen = self

        def fresh(cls: Any, **kwargs: Any) -> ScratchArena:
            arena = real_fresh(cls, **kwargs)
            seen.arenas.append(arena)
            return arena

        def create_dir(this: ScratchArena, component: str) -> ScratchArena:
            if not this._rel:
                seen.children.append((id(this), component))
            return real_dir(this, component)

        def add(this: Any, chunk: pa.Table) -> None:
            if seen.arenas_at_first_add is None:
                seen.arenas_at_first_add = len(seen.arenas)
            real_add(this, chunk)
            seen.spills.append(this)
            seen.spilled.add(id(this))
            seen.beside_names |= {p.name for p in seen.beside.iterdir()}

        def replay(this: Any) -> Any:
            for chunk in real_replay(this):
                seen.replayed += 1
                yield chunk

        def close(this: Any) -> None:
            parent = this.parent
            real_close(this)
            if parent is not None:  # the child goes with its spill, not only with the arena
                here = Path(parent.local_path())
                seen.left_after_close += [p.name for p in here.iterdir() if p.name == this.child]

        monkeypatch.setattr(sink_mod._Spill, "close", close)
        monkeypatch.setattr(ScratchArena, "fresh", classmethod(fresh))
        monkeypatch.setattr(ScratchArena, "create_dir", create_dir)
        monkeypatch.setattr(sink_mod._Spill, "add", add)
        monkeypatch.setattr(sink_mod._Spill, "replay", replay)


@pytest.fixture
def scratch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    root = tmp_path / "scratch-root"
    root.mkdir()
    monkeypatch.setenv("TMPDIR", str(root))
    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.setattr(b6a.sink_module(), "ROW_GROUP_ROWS", 20)
    return root


def _sink(route: str, tmp_path: Path) -> tuple[b6a.RecordingSink, Path]:
    """The sink for `route` and the directory it builds beside."""
    ground = tmp_path / "ground"
    ground.mkdir()
    if route == "parquet_sink":
        return b6a.RecordingSink(ParquetTransactionalSink(ground / "out")), ground
    return b6a.RecordingSink(StagingSink(str(ground / "stage"))), ground


def _run(cfg: dict[str, Any], sources: dict[str, pa.Table], sink: Any) -> Any:
    return run_pipeline(cfg, sources=sources, sink=sink, **mt.kw())


@pytest.mark.parametrize("route", ROUTES)
def test_hold_back_spills_into_arena(
    route: str, tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources = _job(tmp_path)
    expected = run_pipeline(cfg, sources=sources, **mt.kw()).outputs
    sink, ground = _sink(route, tmp_path)
    seen = Seen(ground)
    seen.install(monkeypatch)
    _run(cfg, sources, sink)
    assert seen.arenas_at_first_add == 0  # nothing is made before the first spill
    assert len(seen.spilled) == len(TABLES) and seen.replayed > 0
    assert len(seen.arenas) == 1  # one arena for the run, not one per table
    owners = {owner for owner, _ in seen.children}
    names = [name for _, name in seen.children]
    assert len(owners) == 1 and len(names) == len(TABLES) == len(set(names)), names
    assert all(name.startswith("hold-") for name in names), names
    assert seen.left_after_close == []
    assert not any("hold" in name for name in seen.beside_names), seen.beside_names
    assert sink.count("commit") == 1
    for name in TABLES:
        b6a.assert_streamed_equals(sink, expected[name], name)
    assert list(scratch.iterdir()) == []  # the scope closed on commit


def _fail_at(table: str, index: int) -> Callable[[str, int], None]:
    def before_pull(name: str, pulled: int) -> None:
        if name == table and pulled == index:
            raise RuntimeError("injected kernel failure")

    return before_pull


@pytest.mark.parametrize("route", ROUTES)
def test_hold_back_cleans_up_after_an_abort(
    route: str, tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources = _job(tmp_path)
    sink, ground = _sink(route, tmp_path)
    # The second table fails after the first has spilled and been replayed.
    b6a.ChunkSpy(monkeypatch, before_pull=_fail_at("b", _LATE_NULL_CHUNKS + 1))
    seen = Seen(ground)
    seen.install(monkeypatch)
    with pytest.raises(RuntimeError, match="injected kernel failure"):
        _run(cfg, sources, sink)
    assert len(seen.spilled) == len(TABLES) and len(seen.arenas) == 1
    assert sink.count("abort") == 1 and sink.count("commit") == 0
    assert list(scratch.iterdir()) == []
    assert b6a.leftovers(ground) == []


_Usage = namedtuple("_Usage", "total used free")


@pytest.mark.parametrize("route", ROUTES)
def test_hold_back_over_budget_refuses(
    route: str, tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, sources = _job(tmp_path)
    sink, ground = _sink(route, tmp_path)
    # Two free bytes make the 0.9 cap one byte: the first chunk to spill is over it.
    monkeypatch.setattr(shutil, "disk_usage", lambda path: _Usage(100, 98, 2))
    with pytest.raises(ExecutionError) as err:
        _run(cfg, sources, sink)
    assert err.value.code == "hold_back_spill_unavailable"
    assert str(err.value) == reasons.get("runtime", "hold_back_spill_unavailable").summary
    assert sink.count("abort") == 1 and sink.count("commit") == 0
    assert list(scratch.iterdir()) == []
    assert b6a.leftovers(ground) == []


def test_hold_back_not_policy_issued(
    tmp_path: Path, scratch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M11: a strict policy over the work tree is asked for the output and for no hold-back."""
    cfg, sources = _job(tmp_path)
    expected = run_pipeline(cfg, sources=sources, **mt.kw()).outputs
    policy = RecordingFileAccess(RootRelative(tmp_path))
    seen = Seen(tmp_path)
    seen.install(monkeypatch)
    with fileaccess.scope(policy):
        sink = b6a.RecordingSink(ParquetTransactionalSink(tmp_path / "out"))
        _run(cfg, sources, sink)
    assert len(seen.spilled) == len(TABLES)
    assert not [r for r in policy.requests if r[2] == "targets.spill"], policy.requests
    assert any(r[2] == "targets.path" for r in policy.requests)  # the output was issued
    for name in TABLES:
        b6a.assert_streamed_equals(sink, expected[name], name)


def test_a_sink_without_the_hook_refuses_on_the_first_spill(tmp_path: Path, scratch: Path) -> None:
    cfg, sources = _job(tmp_path)
    sink = b6a.RecordingSink()  # no inner sink, so no `open_spill_scratch`
    assert not hasattr(sink, "open_spill_scratch")
    with pytest.raises(ExecutionError) as err:
        _run(cfg, sources, sink)
    assert err.value.code == "hold_back_spill_unavailable"
    assert list(scratch.iterdir()) == []


def test_the_lazy_opener_makes_one_arena_on_first_use(scratch: Path) -> None:
    scope = ExitStack()
    opener = fileaccess.lazy_stage_scratch(scope)
    assert list(scratch.iterdir()) == []
    first = opener()
    assert opener() is first and len(list(scratch.iterdir())) == 1
    scope.close()
    assert os.listdir(scratch) == []
