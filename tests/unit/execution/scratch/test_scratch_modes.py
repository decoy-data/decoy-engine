"""The out-of-core run's scratch root is a private arena: a fresh 0700 child of a caller's
`temp_dir` (ambient only, the caller directory's own mode untouched), an engine-rooted arena when
none is named, or the arena a caller hands in, which the route uses and never reclaims.

The root is observed at the run's per-table budget walk, while the run is live. There the whole
tree is walked too (T-MODES): under any umask every directory is 0700 and every file Python created
is 0600, in both lanes, with a table that has an incoming and an outgoing FK edge.
"""

from __future__ import annotations

import dataclasses
import gc
import os
import stat
import sys
import tempfile
import uuid
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import fileaccess, reasons
from decoy_engine.execution import ExecutionError
from decoy_engine.execution.out_of_core import _batch_join as batch_mod
from decoy_engine.execution.out_of_core import _join as join_mod
from decoy_engine.execution.out_of_core import _multi_parent as merge_mod
from decoy_engine.execution.out_of_core import _relation as relation_mod
from decoy_engine.execution.out_of_core import _runner, run_fk_out_of_core
from decoy_engine.execution.out_of_core import _scratch as scratch_mod
from decoy_engine.execution.out_of_core._relation import ParentKeyRelation
from decoy_engine.fileaccess import ProtectedDirUnsafe, ScratchArena
from decoy_engine.fileaccess import adapters as adapters_pkg
from decoy_engine.fileaccess._scratch import ARENA_PREFIX, ARENA_RECLAIM_PREFIX
from decoy_engine.plan._types import TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph
from tests._declared_schema import UNDECLARED_ON_PURPOSE
from tests.fileaccess.protected_dir.test_protected_dir import _Strict
from tests.fileaccess.support import fd_path
from tests.parity.test_out_of_core_fk_parity import _plan as _seeded_plan
from tests.parity.test_out_of_core_fk_parity import _seed_for
from tests.unit.execution.test_out_of_core_join_chunked import _edge, _plan
from tests.unit.execution.test_out_of_core_relation import _plan_from_columns, _rel

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows lane is L0.1w")


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


def _run(monkeypatch: pytest.MonkeyPatch, **kwargs: Any) -> list[dict[str, Any]]:
    """Run a two-table FK job; return what each budget walk saw of the root it measured."""
    if os.geteuid() == 0:
        pytest.fail("run as a non-root user: root ignores directory modes, so this is vacuous")
    real = _runner.check_temp_disk_budget
    walks: list[dict[str, Any]] = []

    def walk(root: Path, **kw: Any) -> None:
        walks.append({"root": Path(root), "mode": _mode(Path(root))})
        real(root, **kw)

    monkeypatch.setattr(_runner, "check_temp_disk_budget", walk)
    graph = RelationshipGraph(edges=(_edge(),), ordering=())
    sources = {
        "customers": pa.table({"customer_id": ["c1", "c2"]}),
        "orders": pa.table({"customer_id": ["c1", "c2", "c1"], "amount": [1, 2, 3]}),
    }
    run_fk_out_of_core(
        _plan(),
        sources,
        registry=get_default_registry(),
        relationship_graph=graph,
        temp_disk_budget_bytes=1 << 40,
        config={},
        unconfigured_column_policy=UNDECLARED_ON_PURPOSE,
        **kwargs,
    )
    assert len(walks) == 2, walks  # non-vacuity: one walk per table
    return walks


def _assert_arena_child(walks: list[dict[str, Any]], caller: Path) -> None:
    roots = {w["root"] for w in walks}
    assert len(roots) == 1, roots
    (root,) = roots
    assert root.parent == caller and root.name.startswith(ARENA_PREFIX), root
    assert {w["mode"] for w in walks} == {0o700}, walks
    assert not root.exists(), "the run reclaims the arena it opened"


@pytest.mark.parametrize(
    "cell", ["mode_untouched", "missing_created", "symlink_followed", "strict_refused"]
)
def test_caller_temp_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cell: str) -> None:
    caller = tmp_path / "caller"
    if cell == "mode_untouched":
        caller.mkdir()
        os.chmod(caller, 0o755)  # noqa: S103 - a caller directory others may search
        _assert_arena_child(_run(monkeypatch, temp_dir=caller), caller)
        assert _mode(caller) == 0o755, oct(_mode(caller))
        assert list(caller.iterdir()) == []
    elif cell == "missing_created":
        _assert_arena_child(_run(monkeypatch, temp_dir=caller), caller)
        assert caller.is_dir() and _mode(caller) == 0o700
        assert list(caller.iterdir()) == []
    elif cell == "symlink_followed":
        # A symlinked caller `temp_dir` is followed, as S1a's `_open_base` does.
        target = tmp_path / "target"
        target.mkdir(mode=0o700)
        caller.symlink_to(target)
        walks = _run(monkeypatch, temp_dir=caller)
        roots = {w["root"] for w in walks}
        assert len(roots) == 1, roots
        (root,) = roots
        assert root.name.startswith(ARENA_PREFIX), root
        assert os.path.realpath(root.parent) == os.path.realpath(target), root
        assert {w["mode"] for w in walks} == {0o700}, walks
        assert caller.is_symlink()
        assert list(target.iterdir()) == []
    else:
        jail = tmp_path / "jail"
        jail.mkdir()
        policy = _Strict(jail)
        try:
            with fileaccess.scope(policy), pytest.raises(fileaccess.FileAccessUnavailable):
                _run(monkeypatch, temp_dir=caller)
        finally:
            policy.close()
        assert not caller.exists(), "refused before anything is created"


def test_handed_arena_is_the_route_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """A route given `_arena` spills into it and walks it: no fresh child, no reclaim."""
    with ScratchArena.fresh() as arena:
        opens: list[Any] = []
        real_open = ScratchArena.fresh

        def spy(**kw: Any) -> ScratchArena:
            opens.append(kw)
            return real_open(**kw)

        monkeypatch.setattr(ScratchArena, "fresh", spy)
        walks = _run(monkeypatch, _arena=arena)
        root = Path(arena.local_path())
        assert opens == [], "the route opened a second arena"
        assert {w["root"] for w in walks} == {root}, walks
        assert root.is_dir() and (root / ".decoy-arena").is_file(), "the route reclaimed it"
        assert sorted(p.name for p in root.iterdir()) == [".decoy-arena"]
    assert not root.exists()


# -- T-MODES (T01-T05): the scratch tree under any umask, both lanes ---------------------------


class _Created:
    """Every directory `os.mkdir` makes and every file `os.open` creates, as absolute paths kept
    current across `os.rename` (the arena is renamed from its pending name, not to its reclaim name).

    Recorded, not judged at the call: a creator restores the mode on the new descriptor after
    the umask-masked call returns, so the mode is read on the tree while the run is live."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.dirs: set[str] = set()
        self.files: set[str] = set()
        real_mkdir, real_open = os.mkdir, os.open

        def at(path: Any, dir_fd: int | None) -> str:
            name = os.fsdecode(path)
            return (
                os.path.join(fd_path(dir_fd), name) if dir_fd is not None else os.path.abspath(name)
            )

        def mkdir(path: Any, mode: int = 0o777, *, dir_fd: int | None = None) -> None:
            real_mkdir(path, mode, dir_fd=dir_fd)
            self.dirs.add(at(path, dir_fd))

        def open_(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
            fd = real_open(path, flags, mode, dir_fd=dir_fd)
            if flags & os.O_CREAT:
                self.files.add(at(path, dir_fd))
            return fd

        def rename(src: Any, dst: Any, **fds: int | None) -> None:
            real_rename(src, dst, **fds)
            if os.fsdecode(dst).startswith(ARENA_RECLAIM_PREFIX):
                return  # the run's own removal rename: the walks saw the tree under its live name
            old, new = at(src, fds.get("src_dir_fd")), at(dst, fds.get("dst_dir_fd"))

            def moved(p: str) -> str:
                return new + p[len(old) :] if p == old or p.startswith(old + "/") else p

            self.dirs, self.files = {moved(p) for p in self.dirs}, {moved(p) for p in self.files}

        real_rename = os.rename
        monkeypatch.setattr(os, "mkdir", mkdir)
        monkeypatch.setattr(os, "open", open_)
        monkeypatch.setattr(os, "rename", rename)


class _MemorySink:
    """Keeps the output in memory: under umask 0777 an output stage is born 0000 (L8), and the
    sink is not what this test observes."""

    def __init__(self) -> None:
        self.tables: dict[str, pa.Table] = {}

    def write(self, table: str, data: pa.Table) -> None:
        self.tables[table] = data

    def write_batches(
        self, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        self.tables[table] = pa.Table.from_batches(list(batches), schema=schema)

    def commit(self) -> None:
        pass

    def abort(self) -> None:
        pass


def _chain() -> tuple[Any, dict[str, pa.Table], RelationshipGraph]:
    """customers -> orders -> items: `orders` has an incoming and an outgoing FK edge."""

    def seed(*columns: tuple[str, str]) -> TableSeed:
        return TableSeed(
            per_column=tuple((c, _seed_for("hash", ns)) for c, ns in columns), per_group=()
        )

    def edge(parent: str, child: str, column: str, ns: str) -> RelationshipEdge:
        return RelationshipEdge(
            parent_table=parent,
            parent_columns=(column,),
            child_table=child,
            child_columns=(column,),
            namespace=ns,
            orphan_policy=OrphanPolicy.PRESERVE,
        )

    plan = _seeded_plan(
        (
            ("customers", seed(("customer_id", "c"))),
            ("orders", seed(("order_id", "o"), ("customer_id", "c"))),
            ("items", seed(("order_id", "o"))),
        )
    )
    graph = RelationshipGraph(
        edges=(
            edge("customers", "orders", "customer_id", "c"),
            edge("orders", "items", "order_id", "o"),
        ),
        ordering=(),
    )
    sources = {
        "customers": pa.table({"customer_id": [f"c{i}" for i in range(8)]}),
        "orders": pa.table(
            {
                "order_id": [f"o{i}" for i in range(12)],
                "customer_id": [f"c{i % 9}" for i in range(12)],
            }
        ),
        "items": pa.table({"order_id": [f"o{i % 13}" for i in range(20)]}),
    }
    return plan, sources, graph


def _walk(root: Path) -> dict[str, os.stat_result]:
    """Every entry beneath `root`, and `root`, by descriptor, named as `fd_path` names them."""
    root = Path(os.path.realpath(root))
    seen = {str(root): os.stat(root, follow_symlinks=False)}
    for top, dirs, files, top_fd in os.fwalk(root):
        for name in (*dirs, *files):
            seen[os.path.join(top, name)] = os.stat(name, dir_fd=top_fd, follow_symlinks=False)
    return seen


@pytest.mark.usefixtures("scratch_env_clean")
@pytest.mark.parametrize("umask", [0o000, 0o077, 0o777], ids=lambda m: f"umask{m:04o}")
@pytest.mark.parametrize("lane", ["batch", "reorder"])
def test_ooc_scratch_modes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, lane: str, umask: int
) -> None:
    if os.geteuid() == 0:
        pytest.fail("run as a non-root user: root ignores directory modes, so this is vacuous")
    temp_root = tmp_path / "tmp"
    temp_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_root))
    lanes: dict[str, str] = {}
    for attr, name in (("_stream_table", "batch"), ("stream_table", "reorder")):
        real = getattr(_runner, attr)

        def driver(*a: Any, _real: Any = real, _name: str = name, **k: Any) -> Any:
            lanes[k["table_name"]] = _name
            return _real(*a, **k)

        monkeypatch.setattr(_runner, attr, driver)
    walks: list[dict[str, os.stat_result]] = []
    real_walk = _runner.check_temp_disk_budget

    def walk(root: Path, **kw: Any) -> None:
        walks.append(_walk(Path(root)))  # before the run removes its subtrees and the arena
        real_walk(root, **kw)

    monkeypatch.setattr(_runner, "check_temp_disk_budget", walk)
    plan, sources, graph = _chain()
    sink = _MemorySink()
    created = _Created(monkeypatch)
    old = os.umask(umask)
    try:
        run_fk_out_of_core(
            plan,
            sources,
            registry=get_default_registry(),
            relationship_graph=graph,
            sink=sink,
            budget_bytes=1 << 30,
            temp_disk_budget_bytes=1 << 40,
            out_of_core_reorder_threshold_rows=0 if lane == "reorder" else None,
            config={},
        )
    finally:
        os.umask(old)
        monkeypatch.undo()
    assert lanes["orders"] == lane and lanes["customers"] == "batch", lanes
    assert set(sink.tables) == {"customers", "orders", "items"}
    assert len(walks) == 3, len(walks)  # non-vacuity: one walk per table
    seen = {path: st for w in walks for path, st in w.items()}
    euid = os.geteuid()
    dirs = {p: stat.S_IMODE(st.st_mode) for p, st in seen.items() if stat.S_ISDIR(st.st_mode)}
    files = {p: stat.S_IMODE(st.st_mode) for p, st in seen.items() if stat.S_ISREG(st.st_mode)}
    assert set(seen) == set(dirs) | set(files), "only directories and regular files"
    assert {p for p, st in seen.items() if st.st_uid != euid} == set()
    assert {p: oct(m) for p, m in dirs.items() if m != 0o700} == {}, oct(umask)
    python = {p: m for p, m in files.items() if p in created.files}
    assert {p: oct(m) for p, m in python.items() if m != 0o600} == {}, oct(umask)
    # The rest are DuckDB's own files, inside its temp directory (named limit L1).
    native = set(files) - set(python)
    assert {p for p in native if "duckdb" not in Path(p).parts} == set(), native
    # Non-vacuity: the subtrees of every row this test covers were walked with Python files in them.
    names = {Path(p).name for p in python}
    assert {".decoy-arena", "masked_keys.parquet"} <= names, sorted(names)
    assert any(n.endswith("_key_relation.parquet") for n in names), sorted(names)
    rel = {str(Path(p).relative_to(Path(next(iter(walks[0]))))) for p in dirs}
    assert {"relations/t0000", "relations/t0001", "staged/t0000", "staged/t0001"} <= rel, rel


# -- the transitional Path arm owns nothing (plan 3.1.1, arm (d); S2a-1b-ii) ------------------


def _key_edge() -> RelationshipEdge:
    return RelationshipEdge(
        parent_table="parents",
        parent_columns=("key",),
        child_table="children",
        child_columns=("key",),
        namespace="rel",
        orphan_policy=OrphanPolicy.PRESERVE,
    )


@pytest.mark.parametrize(
    "cell",
    ["reorder_spill", "relation_survives_gc", "relation_survives_gc_arena", "reclaim_refused"],
)
@pytest.mark.usefixtures("scratch_env_clean")
def test_adopted_arena_is_non_owning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, cell: str
) -> None:
    """Only the opener's root reclaims: an adopted arena and a `create_dir` child, collected
    while the root is open, leave every file under them for the run that is still using it."""
    if os.geteuid() == 0:
        pytest.fail("run as a non-root user: root ignores directory modes, so this is vacuous")
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    with ScratchArena.fresh() as root:
        base = Path(root.local_path())
        if cell == "reorder_spill":
            _reorder_spill(base / "joins" / "t0001" / "duckdb")  # the leaf the reorder joiner names
        elif cell == "reclaim_refused":
            with ScratchArena._adopt(tmp_path / "adopted") as adopted:
                with pytest.raises(fileaccess.FileAccessUnavailable):
                    adopted.reclaim()
                with pytest.raises(fileaccess.FileAccessUnavailable):
                    adopted.create_dir("c").reclaim()
            assert (tmp_path / "adopted" / "c").is_dir()
        else:
            _relation_survives(root, base, cell)
        assert (base / ".decoy-arena").is_file()
    assert not base.exists()


def _reorder_spill(leaf: Path) -> None:
    from decoy_engine.execution.out_of_core._duckdb import connect_duckdb

    old = os.umask(0o022)
    try:
        adopted = ScratchArena._adopt(leaf)  # arm (c)'s shape: a missing leaf made 0700
        conn = connect_duckdb(temp_dir=Path(adopted.local_path()), memory_limit="16MB")
        try:
            conn.execute("SET preserve_insertion_order = false")
            conn.execute(
                "CREATE TEMP TABLE spill AS SELECT range AS i, repeat('x', 96) AS s"
                " FROM range(600000)"
            )
            spilled = [Path(r[0]) for r in conn.execute("FROM duckdb_temporary_files()").fetchall()]
            assert spilled and {p.parent for p in spilled} == {leaf}, spilled  # non-vacuity
            del adopted
            gc.collect()  # the spill must outlive the adopted arena object
            assert all(p.is_file() for p in spilled), spilled
            total = conn.execute("SELECT count(*), sum(length(s)) FROM spill").fetchone()
            assert total == (600000, 600000 * 96)
            assert _mode(leaf) == _mode(leaf.parent) == 0o700
        finally:
            conn.close()
    finally:
        os.umask(old)


def _relation_survives(root: ScratchArena, base: Path, cell: str) -> None:
    from decoy_engine.execution.out_of_core._batch_join import ChildFkBatchJoiner
    from decoy_engine.execution.out_of_core._relation import build_parent_key_relation_aligned
    from decoy_engine.execution.out_of_core._stage import MaskedKeyStager

    edge = _key_edge()
    parent = pa.table({"key": ["c1", "c2"]})
    masked = pa.table({"key": ["m1", "m2"]})
    stager = MaskedKeyStager(  # the Path arm (arm (d)), adopting staged/t0000
        base / "staged" / "t0000" / "masked_keys.parquet",
        columns=("key",),
        fixed_schema=masked.schema,
    )
    batch = masked.to_batches()[0]
    stager.add(batch, batch)
    stager.close()
    relations = None if cell == "relation_survives_gc" else root.create_dir("relations")
    holder = (
        ScratchArena._adopt(base / "relations" / "t0000")
        if relations is None
        else relations.create_dir("t0000")
    )
    relation = build_parent_key_relation_aligned(
        source_parent=parent,
        masked_parent=stager.source(),
        edge=edge,
        temp_dir=Path(holder.local_path()),
    )
    del holder, relations, stager
    gc.collect()
    assert relation.path.is_file() and relation.path.name.endswith("_key_relation.parquet")
    child = pa.table({"key": ["c2", "c1", "x"]}).to_batches()[0]
    with ChildFkBatchJoiner(
        edge=edge, parent_relation=relation, child_key_types=(pa.string(),), temp_dir=base / "j"
    ) as joiner:
        out, orphans = joiner.join_batch(child)
    assert out.column(0).to_pylist() == ["m2", "m1", "x"] and orphans == 1


# -- connections on the arena (T05, arm (c); S2a-1c) -------------------------------------------


@pytest.mark.usefixtures("scratch_env_clean")
@pytest.mark.parametrize("arm", ["path", "arena"])
def test_connect_duckdb_spills_into_its_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, arm: str
) -> None:
    """`temp_directory` is the handed arena child, or (arm (c)) the adopted path: 0700 under
    umask 0777, made before DuckDB is asked to spill there."""
    from decoy_engine.execution.out_of_core._duckdb import connect_duckdb

    if os.geteuid() == 0:
        pytest.fail("run as a non-root user: root ignores directory modes, so this is vacuous")
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    with ScratchArena.fresh() as root:
        spill = Path(root.local_path()) / "joins" / "duckdb"
        old = os.umask(0o777)
        try:
            where = root.create_dir("joins").create_dir("duckdb") if arm == "arena" else spill
            conn = connect_duckdb(temp_dir=where, memory_limit="64MB")
        finally:
            os.umask(old)
        try:
            (setting,) = conn.execute("SELECT current_setting('temp_directory')").fetchone()
        finally:
            conn.close()
        assert Path(setting) == spill and _mode(spill) == 0o700, (setting, oct(_mode(spill)))


@pytest.mark.usefixtures("scratch_env_clean")
def test_connect_duckdb_refuses_a_loose_spill_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An existing spill directory others can enter is refused, value-free, and left as it was:
    a directory the engine did not create is checked, never chmodded (plan 4.2, arm (c))."""
    from decoy_engine.execution.out_of_core._duckdb import connect_duckdb

    if os.geteuid() == 0:
        pytest.fail("run as a non-root user: root ignores directory modes, so this is vacuous")
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    with ScratchArena.fresh() as root:
        loose = Path(root.local_path()) / "patients_tbl"
        loose.mkdir()
        os.chmod(loose, 0o755)  # noqa: S103 - the loose directory under test
        with pytest.raises(ProtectedDirUnsafe) as info:
            connect_duckdb(temp_dir=loose, memory_limit="64MB")
        assert "patients_tbl" not in f"{info.value!s} {info.value!r}", repr(info.value)
        assert _mode(loose) == 0o755, oct(_mode(loose))
        assert list(loose.iterdir()) == []


# -- relation builds spill into a child of their own (AT-1, S2a-1c-ii-a) ------------------------


def _relation_parent() -> pa.Table:
    return pa.table({"customer_id": ["c1", "c2", "c1"], "region": ["r1", "r2", "r1"]})


def _relation_plan() -> Any:
    return _plan_from_columns(
        {
            "customers": [("customer_id", "cust"), ("region", "reg")],
            "orders": [("customer_id", "cust")],
        }
    )


def _region_edge() -> RelationshipEdge:
    return _rel("customers", "region", "orders", "region", "reg")


class _SpillSpy:
    """What `_build_relation` handed `connect_duckdb` and which targets its COPY calls wrote."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.dirs: list[Path] = []
        self.existed: list[bool] = []
        self.targets: list[str] = []
        real_connect = relation_mod.connect_duckdb
        real_native = relation_mod.scratch_native

        def connect(*, temp_dir: Any, memory_limit: str | None = None) -> Any:
            where = Path(temp_dir.local_path())
            self.dirs.append(where)
            self.existed.append(where.is_dir())
            return real_connect(temp_dir=temp_dir, memory_limit=memory_limit)

        def native(fn: Any, /, *args: Any, **kwargs: Any) -> Any:
            if getattr(fn, "__name__", "") == "execute" and len(args) > 1:
                self.targets.append(args[1][0])
            return real_native(fn, *args, **kwargs)

        monkeypatch.setattr(relation_mod, "connect_duckdb", connect)
        monkeypatch.setattr(relation_mod, "scratch_native", native)


@pytest.fixture
def relation_base(
    monkeypatch: pytest.MonkeyPatch, scratch_env_clean: None, tmp_path: Path
) -> Iterator[Path]:
    """A private directory under a live arena, as the runner's relation directory is."""
    if os.geteuid() == 0:
        pytest.fail("run as a non-root user: root ignores directory modes, so this is vacuous")
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    with ScratchArena.fresh() as root:
        base = Path(root.local_path()) / "rel"
        base.mkdir(mode=0o700)
        yield base


def test_relation_build_spills_into_a_child_that_is_gone_after(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    spy = _SpillSpy(monkeypatch)
    relation = relation_mod.build_parent_key_relation(
        plan=_relation_plan(), parent=_relation_parent(), edge=_edge(), temp_dir=relation_base
    )
    (spill,) = spy.dirs
    assert spy.existed == [True] and spill.parent == relation_base, spill
    assert spill.name.startswith("duckdb-") and len(spill.name) == len("duckdb-") + 32
    staged, winners, out = spy.targets
    assert Path(staged).parent == spill and Path(winners).parent == spill, spy.targets
    assert (
        Path(out).parent == relation_base
        and Path(out).name.startswith(relation.path.stem + ".")
        and relation.path.parent == relation_base
    )
    assert not spill.exists(), "the build removes its spill child, staged and winners files with it"
    assert sorted(p.name for p in relation_base.iterdir()) == [relation.path.name]


def test_relation_builds_of_two_edges_get_distinct_children(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    spy = _SpillSpy(monkeypatch)
    for edge in (_edge(), _region_edge()):
        relation_mod.build_parent_key_relation(
            plan=_relation_plan(), parent=_relation_parent(), edge=edge, temp_dir=relation_base
        )
    first, second = spy.dirs
    assert first.name != second.name and first.parent == second.parent == relation_base
    assert sorted(p.suffix for p in relation_base.iterdir()) == [".parquet", ".parquet"]


def test_relation_build_never_reuses_an_existing_child(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    fixed = uuid.UUID(int=7)
    monkeypatch.setattr(scratch_mod, "uuid4", lambda: fixed)
    stale = relation_base / f"duckdb-{fixed.hex}"
    stale.mkdir(mode=0o700)
    (stale / "left_over").write_bytes(b"x")
    spy = _SpillSpy(monkeypatch)
    with pytest.raises(FileExistsError):
        relation_mod.build_parent_key_relation(
            plan=_relation_plan(), parent=_relation_parent(), edge=_edge(), temp_dir=relation_base
        )
    assert spy.dirs == [] and spy.targets == [], "nothing ran against the stale tree"
    assert (stale / "left_over").exists(), "a tree the build did not make is not its to remove"
    assert not list(relation_base.glob("*_key_relation.parquet"))


def test_relation_build_keeps_the_backend_reason(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    monkeypatch.delattr(adapters_pkg, "duckdb")
    monkeypatch.setitem(sys.modules, "decoy_engine.fileaccess.adapters.duckdb", None)
    with pytest.raises(ExecutionError) as info:
        relation_mod.build_parent_key_relation(
            plan=_relation_plan(), parent=_relation_parent(), edge=_edge(), temp_dir=relation_base
        )
    assert info.value.code == reasons.runtime.OUT_OF_CORE_BACKEND_UNAVAILABLE
    assert not list(relation_base.iterdir()), "the failed build leaves no spill child behind"


# -- merged relations spill into a child of their own (S2a-1c-ii-b) ---------------------------


def _merge_members(base: Path) -> tuple[ParentKeyRelation, ParentKeyRelation]:
    import pyarrow.parquet as pq

    made = []
    for i, keys in enumerate((["a", "shared"], ["b", "shared"])):
        path = base / f"member{i}.parquet"
        pq.write_table(
            pa.table({"__decoy_fk_join_key": keys, "__decoy_masked_key": [k + "x" for k in keys]}),
            path,
        )
        made.append(ParentKeyRelation(path=path))
    return made[0], made[1]


class _MergeSpy:
    """What `merge_parent_relations` handed `connect_duckdb` and which targets its COPY wrote."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.dirs: list[Path] = []
        self.existed: list[bool] = []
        self.targets: list[str] = []
        real_connect = merge_mod.connect_duckdb
        real_native = merge_mod.scratch_native

        def connect(*, temp_dir: Any, memory_limit: str | None = None) -> Any:
            where = Path(temp_dir.local_path())
            self.dirs.append(where)
            self.existed.append(where.is_dir())
            return real_connect(temp_dir=temp_dir, memory_limit=memory_limit)

        def native(fn: Any, /, *args: Any, **kwargs: Any) -> Any:
            if getattr(fn, "__name__", "") == "execute" and len(args) > 1:
                self.targets.append(args[1][0])
            return real_native(fn, *args, **kwargs)

        monkeypatch.setattr(merge_mod, "connect_duckdb", connect)
        monkeypatch.setattr(merge_mod, "scratch_native", native)


def test_merge_spills_into_a_child_that_is_gone_after(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    members = _merge_members(relation_base)
    group = relation_base / "group_0"
    spy = _MergeSpy(monkeypatch)
    merged = merge_mod.merge_parent_relations(members, temp_dir=group, memory_limit=None)
    (spill,) = spy.dirs
    assert spy.existed == [True] and spill.parent == group, spill
    assert spill.name.startswith("duckdb-") and len(spill.name) == len("duckdb-") + 32
    staged, winners, out = spy.targets
    assert Path(staged).parent == spill and Path(winners).parent == spill, spy.targets
    assert Path(out).parent == group and Path(out).name.endswith(".part"), out
    assert merged.path == group / "merged_key_relation.parquet"
    assert not spill.exists(), "the build removes its spill child, staged and winners files with it"
    assert sorted(p.name for p in group.iterdir()) == [merged.path.name]


def test_two_merges_into_one_directory_get_distinct_children(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    members = _merge_members(relation_base)
    spy = _MergeSpy(monkeypatch)
    for _ in range(2):
        merge_mod.merge_parent_relations(
            members, temp_dir=relation_base / "group_0", memory_limit=None
        )
    first, second = spy.dirs
    assert first.name != second.name and first.parent == second.parent


def test_merge_never_reuses_an_existing_child(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    members = _merge_members(relation_base)
    group = relation_base / "group_0"
    group.mkdir(mode=0o700)
    fixed = uuid.UUID(int=9)
    monkeypatch.setattr(scratch_mod, "uuid4", lambda: fixed)
    stale = group / f"duckdb-{fixed.hex}"
    stale.mkdir(mode=0o700)
    (stale / "left_over").write_bytes(b"x")
    spy = _MergeSpy(monkeypatch)
    with pytest.raises(FileExistsError):
        merge_mod.merge_parent_relations(members, temp_dir=group, memory_limit=None)
    assert spy.dirs == [] and spy.targets == [], "nothing ran against the stale tree"
    assert (stale / "left_over").exists(), "a tree the build did not make is not its to remove"
    assert sorted(p.name for p in group.iterdir()) == [stale.name]


def test_merge_keeps_the_backend_reason(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    members = _merge_members(relation_base)
    monkeypatch.delattr(adapters_pkg, "duckdb")
    monkeypatch.setitem(sys.modules, "decoy_engine.fileaccess.adapters.duckdb", None)
    group = relation_base / "group_0"
    with pytest.raises(ExecutionError) as info:
        merge_mod.merge_parent_relations(members, temp_dir=group, memory_limit=None)
    assert info.value.code == reasons.runtime.OUT_OF_CORE_BACKEND_UNAVAILABLE
    assert list(group.iterdir()) == [], "the failed build leaves no spill child or part file"


# -- the batch joiners spill into a child of their own (S2a-2) --------------------------------


def _joiner_relation(base: Path) -> ParentKeyRelation:
    import pyarrow.parquet as pq

    path = base / "parents.parquet"
    pq.write_table(
        pa.table({"__decoy_fk_join_key": ["a", "b"], "__decoy_masked_key": ["ax", "bx"]}), path
    )
    return ParentKeyRelation(path=path)


class _ConnectSpy:
    """The spill directory each joiner or whole-child join handed `connect_duckdb`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, module: Any) -> None:
        self.dirs: list[Path] = []
        self.existed: list[bool] = []
        real = module.connect_duckdb

        def connect(*, temp_dir: Any, memory_limit: str | None = None) -> Any:
            where = Path(temp_dir.local_path())
            self.dirs.append(where)
            self.existed.append(where.is_dir())
            return real(temp_dir=temp_dir, memory_limit=memory_limit)

        monkeypatch.setattr(module, "connect_duckdb", connect)


def _open_joiner(relation: ParentKeyRelation, temp_dir: Path) -> Any:
    return batch_mod.ChildFkBatchJoiner(
        edge=_key_edge(),
        parent_relation=relation,
        child_key_types=(pa.string(),),
        temp_dir=temp_dir,
    )


def test_batch_joiner_spills_into_a_child_gone_after_close(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    relation = _joiner_relation(relation_base)
    group = relation_base / "group_0"
    spy = _ConnectSpy(monkeypatch, batch_mod)
    with _open_joiner(relation, group) as joiner:
        (spill,) = spy.dirs
        assert spy.existed == [True] and spill.parent == group, spill
        assert spill.name.startswith("duckdb-") and len(spill.name) == len("duckdb-") + 32
        joiner.join_batch(pa.record_batch({"key": ["a", "zz"]}))
        assert spill.is_dir(), "the spill child lives as long as the joiner"
    assert not spill.exists()
    assert list(group.iterdir()) == []


def test_two_batch_joiners_in_one_directory_get_distinct_children(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    relation = _joiner_relation(relation_base)
    group = relation_base / "group_0"
    spy = _ConnectSpy(monkeypatch, batch_mod)
    with _open_joiner(relation, group), _open_joiner(relation, group):
        first, second = spy.dirs
        assert first.name != second.name and first.parent == second.parent
        assert first.is_dir() and second.is_dir()
    assert list(group.iterdir()) == []


def test_batch_joiner_never_reuses_an_existing_child(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    relation = _joiner_relation(relation_base)
    group = relation_base / "group_0"
    group.mkdir(mode=0o700)
    fixed = uuid.UUID(int=11)
    monkeypatch.setattr(scratch_mod, "uuid4", lambda: fixed)
    stale = group / f"duckdb-{fixed.hex}"
    stale.mkdir(mode=0o700)
    (stale / "left_over").write_bytes(b"x")
    spy = _ConnectSpy(monkeypatch, batch_mod)
    with pytest.raises(FileExistsError):
        _open_joiner(relation, group)
    assert spy.dirs == []
    assert (stale / "left_over").exists(), "a tree the joiner did not make is not its to remove"


def test_batch_joiner_that_fails_to_open_leaves_no_spill_child(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    group = relation_base / "group_0"
    missing = ParentKeyRelation(path=relation_base / "missing.parquet")
    with pytest.raises(fileaccess.FileAccessReadError):  # the footer of a file that is not there
        _open_joiner(missing, group)
    relation = _joiner_relation(relation_base)
    real = batch_mod.connect_duckdb

    class FailingTable:
        def __init__(self, conn: Any) -> None:
            self._conn = conn

        def execute(self, sql: str, params: object = None) -> object:
            raise RuntimeError("table build failed")

        def __getattr__(self, name: str) -> object:
            return getattr(self._conn, name)

    monkeypatch.setattr(
        batch_mod,
        "connect_duckdb",
        lambda *, temp_dir, memory_limit=None: FailingTable(
            real(temp_dir=temp_dir, memory_limit=memory_limit)
        ),
    )
    with pytest.raises(fileaccess.FileAccessReadError):
        _open_joiner(relation, group)
    assert list(group.iterdir()) == [], "the failed open leaves no spill child behind"


def test_batch_joiner_keeps_the_backend_reason(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    relation = _joiner_relation(relation_base)
    monkeypatch.delattr(adapters_pkg, "duckdb")
    monkeypatch.setitem(sys.modules, "decoy_engine.fileaccess.adapters.duckdb", None)
    group = relation_base / "group_0"
    with pytest.raises(ExecutionError) as info:
        _open_joiner(relation, group)
    assert info.value.code == reasons.runtime.OUT_OF_CORE_BACKEND_UNAVAILABLE
    assert list(group.iterdir()) == []


def test_whole_child_join_spills_into_a_child_gone_after(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    relation = _joiner_relation(relation_base)
    group = relation_base / "group_0"
    spy = _ConnectSpy(monkeypatch, join_mod)
    out, _warnings = join_mod.mask_child_fk(
        child=pa.table({"key": ["a", "zz"]}),
        source_child=None,
        edge=_key_edge(),
        parent_relation=relation,
        temp_dir=group,
    )
    assert out.num_rows == 2
    (spill,) = spy.dirs
    assert spy.existed == [True] and spill.parent == group
    assert spill.name.startswith("duckdb-") and len(spill.name) == len("duckdb-") + 32
    assert list(group.iterdir()) == [], "the join removes its spill child"


def test_whole_child_join_removes_its_child_on_failure(
    monkeypatch: pytest.MonkeyPatch, relation_base: Path
) -> None:
    relation = _joiner_relation(relation_base)
    group = relation_base / "group_0"
    edge = dataclasses.replace(_key_edge(), orphan_policy=OrphanPolicy.FAIL)
    with pytest.raises(ExecutionError):
        join_mod.mask_child_fk(
            child=pa.table({"key": ["a", "zz"]}),
            source_child=None,
            edge=edge,
            parent_relation=relation,
            temp_dir=group,
        )
    assert list(group.iterdir()) == []
