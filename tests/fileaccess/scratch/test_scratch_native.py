"""The scratch native boundary (F25 S1b): DuckDB and pyarrow failures leave value-free.

S1b holds the helper cells; each producer slice adds its own call-site cell here, where the
producer itself wraps the call (S2a-1c: `connect`).
"""

from __future__ import annotations

import errno
import os
import sys
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import fileaccess
from decoy_engine.execution._isolated_common import is_memory_failure
from decoy_engine.fileaccess import (
    FileAccessDenied,
    FileAccessReadError,
    FileRole,
    Root,
    RootedFileAccess,
    ScratchArena,
    ScratchDir,
    scratch_native,
)
from decoy_engine.fileaccess._scratch import scratch_native_iter
from tests.fileaccess.support import ALL_ACCESS

if TYPE_CHECKING:
    from decoy_engine.profiling._scan_integrity import KeyBatches

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the win32 arena is S1w")
SECRET = "/srv/secret-path"
SENTINELS = (SECRET, "patients_tbl", "ssn_col", "123-45-6789")


@pytest.fixture(params=["ambient", "strict"])
def policy(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Iterator[AbstractContextManager[object]]:
    if request.param == "ambient":
        yield nullcontext()
        return
    fd = os.open(tmp_path, os.O_RDONLY)
    roots = [Root("tmp", fd, frozenset(FileRole), ALL_ACCESS)]
    yield fileaccess.scope(RootedFileAccess(roots, allow_portable_fallback=True))
    os.close(fd)


def _copy_into_removed_dir(arena: ScratchArena) -> Callable[[], object]:
    conn = duckdb.connect()
    target = os.path.join(arena.local_path(), "patients_tbl", "ssn_col.parquet")
    return lambda: conn.execute(f"COPY (SELECT '123-45-6789' AS v) TO '{target}'")


def _cell_cast(arena: ScratchArena) -> Callable[[], object]:
    return lambda: duckdb.connect().execute("SELECT CAST('123-45-6789' AS INTEGER) AS ssn_col")


def _catalog(arena: ScratchArena) -> Callable[[], object]:
    return lambda: duckdb.connect().execute("SELECT ssn_col FROM patients_tbl")


def _arrow_cast(arena: ScratchArena) -> Callable[[], object]:
    return lambda: pa.array(["123-45-6789"]).cast(pa.int64())


def _arrow_read(arena: ScratchArena) -> Callable[[], object]:
    return lambda: pq.read_table(os.path.join(arena.local_path(), "patients_tbl.parquet"))


def _raw_os(arena: ScratchArena) -> Callable[[], object]:
    def fail() -> object:
        raise OSError(errno.EACCES, "Permission denied", f"{SECRET}/patients_tbl")

    return fail


# Each call fails inside a native library with a sentinel in its own text.
NATIVE = {
    "duckdb_copy_io": _copy_into_removed_dir,
    "duckdb_catalog": _catalog,
    "duckdb_conversion": _cell_cast,
    "arrow_cast": _arrow_cast,
    "arrow_read": _arrow_read,
    "os_error": _raw_os,
}


def _raw(call: Callable[[], object]) -> BaseException:
    with pytest.raises(Exception) as info:
        call()
    return info.value


def _assert_value_free(exc: BaseException) -> None:
    assert isinstance(exc, FileAccessReadError), repr(exc)
    assert exc.field_key == "engine.scratch"
    assert not any(s in f"{exc!s} {exc!r}" for s in SENTINELS), repr(exc)
    assert exc.__cause__ is None and exc.__context__ is None


# -- call-site cells: each producer wraps its own native calls (S2a-1c on) ------------------


def _site_connect(base: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], object]:
    from decoy_engine.execution.out_of_core._duckdb import connect_duckdb
    from decoy_engine.fileaccess.adapters import duckdb as adapter

    def refuse(config: dict[str, object]) -> object:
        raise duckdb.IOException(f"Cannot create {config['temp_directory']}/ssn_col.tmp")

    monkeypatch.setattr(adapter, "connect_internal", refuse)
    return lambda: connect_duckdb(temp_dir=base / "patients_tbl")


def _site_relation_copy(base: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], object]:
    from decoy_engine.execution.out_of_core import _relation
    from tests.unit.execution.test_out_of_core_relation import _edge, _plan

    class FailingCopy:
        def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
            self._conn = conn

        def execute(self, sql: str, params: object = None) -> object:
            raise duckdb.IOException(f"Cannot write {SECRET}/ssn_col 123-45-6789 for patients_tbl")

        def __getattr__(self, name: str) -> object:
            return getattr(self._conn, name)

    real = _relation.connect_duckdb
    monkeypatch.setattr(
        _relation,
        "connect_duckdb",
        lambda *, temp_dir, memory_limit=None: FailingCopy(
            real(temp_dir=temp_dir, memory_limit=memory_limit)
        ),
    )
    parent = pa.table({"customer_id": ["c1", "c2"]})
    return lambda: _relation.build_parent_key_relation(
        plan=_plan(), parent=parent, edge=_edge(), temp_dir=base / "patients_tbl"
    )


def _merge_members(base: Path) -> tuple[object, object]:
    from decoy_engine.execution.out_of_core._relation import ParentKeyRelation

    made = []
    for i, keys in enumerate((["a", "shared"], ["b", "shared"])):
        path = base / f"member{i}.parquet"
        pq.write_table(
            pa.table({"__decoy_fk_join_key": keys, "__decoy_masked_key": [k + "x" for k in keys]}),
            path,
        )
        made.append(ParentKeyRelation(path=path))
    return made[0], made[1]


def _site_merged_copy(base: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], object]:
    from decoy_engine.execution.out_of_core import _multi_parent

    class FailingCopy:
        def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
            self._conn = conn

        def execute(self, sql: str, params: object = None) -> object:
            raise duckdb.IOException(f"Cannot write {SECRET}/ssn_col 123-45-6789 for patients_tbl")

        def __getattr__(self, name: str) -> object:
            return getattr(self._conn, name)

    real = _multi_parent.connect_duckdb
    monkeypatch.setattr(
        _multi_parent,
        "connect_duckdb",
        lambda *, temp_dir, memory_limit=None: FailingCopy(
            real(temp_dir=temp_dir, memory_limit=memory_limit)
        ),
    )
    members = _merge_members(base)
    return lambda: _multi_parent.merge_parent_relations(
        members, temp_dir=base / "patients_tbl", memory_limit=None
    )


class _FailingCursor:
    """What a DuckDB result is when its drain fails: `fetchall` carries the sentinels."""

    def fetchall(self) -> object:
        raise duckdb.IOException(f"Cannot read {SECRET}/ssn_col 123-45-6789 for patients_tbl")


class _FailingJoinConn:
    """A real connection whose `execute` fails (`only=None`) or, for the count query alone,
    returns a result that fails when drained (`only="count(*)"`)."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, only: str | None) -> None:
        self._conn = conn
        self._only = only

    def execute(self, sql: str, params: object = None) -> object:
        if self._only is None:
            raise duckdb.IOException(f"Cannot read {SECRET}/ssn_col 123-45-6789 for patients_tbl")
        if self._only in sql:
            return _FailingCursor()
        return self._conn.execute(sql) if params is None else self._conn.execute(sql, params)

    def __getattr__(self, name: str) -> object:
        return getattr(self._conn, name)


def _failing_joins(module: object, only: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    real = module.connect_duckdb  # type: ignore[attr-defined]
    monkeypatch.setattr(
        module,
        "connect_duckdb",
        lambda *, temp_dir, memory_limit=None: _FailingJoinConn(
            real(temp_dir=temp_dir, memory_limit=memory_limit), only
        ),
    )


def _joiner_inputs(base: Path, policy: str = "preserve") -> dict[str, object]:
    from decoy_engine.execution.out_of_core._relation import ParentKeyRelation
    from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge

    path = base / "parents.parquet"
    pq.write_table(
        pa.table({"__decoy_fk_join_key": ["a", "b"], "__decoy_masked_key": ["ax", "bx"]}), path
    )
    edge = RelationshipEdge(
        parent_table="parents",
        parent_columns=("key",),
        child_table="children",
        child_columns=("key",),
        namespace="rel",
        orphan_policy=OrphanPolicy(policy),
    )
    return {"edge": edge, "parent_relation": ParentKeyRelation(path=path)}


def _site_batch_join_read(base: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], object]:
    from decoy_engine.execution.out_of_core import _batch_join

    _failing_joins(_batch_join, None, monkeypatch)
    inputs = _joiner_inputs(base)
    return lambda: _batch_join.ChildFkBatchJoiner(
        **inputs, child_key_types=(pa.string(),), temp_dir=base / "patients_tbl"
    )


def _site_batch_join_count(base: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], object]:
    from decoy_engine.execution.out_of_core import _batch_join

    _failing_joins(_batch_join, "count(*)", monkeypatch)
    inputs = _joiner_inputs(base)

    def count() -> object:
        with _batch_join.ChildFkBatchJoiner(
            **inputs, child_key_types=(pa.string(),), temp_dir=base / "patients_tbl"
        ) as joiner:
            return joiner.count_batch_orphans(pa.record_batch({"key": ["a", "zz"]}))

    return count


def _site_join_read(base: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], object]:
    from decoy_engine.execution.out_of_core import _join

    _failing_joins(_join, None, monkeypatch)
    inputs = _joiner_inputs(base)
    return lambda: _join.mask_child_fk(
        child=pa.table({"key": ["a"]}),
        source_child=None,
        temp_dir=base / "patients_tbl",
        **inputs,
    )


def _site_join_count(base: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[], object]:
    from decoy_engine.execution.out_of_core import _join

    _failing_joins(_join, "count(*)", monkeypatch)
    inputs = _joiner_inputs(base, policy="fail")
    return lambda: _join.mask_child_fk(
        child=pa.table({"key": ["a"]}),
        source_child=None,
        temp_dir=base / "patients_tbl",
        **inputs,
    )


# The module whose own `scratch_native` wraps the call, and the call failing inside it.
SITES = {
    "connect": ("decoy_engine.execution.out_of_core._duckdb", _site_connect),
    "relation_copy": ("decoy_engine.execution.out_of_core._relation", _site_relation_copy),
    "merged_copy": ("decoy_engine.execution.out_of_core._multi_parent", _site_merged_copy),
    "batch_join_read": ("decoy_engine.execution.out_of_core._batch_join", _site_batch_join_read),
    "batch_join_count": ("decoy_engine.execution.out_of_core._batch_join", _site_batch_join_count),
    "join_read": ("decoy_engine.execution.out_of_core._join", _site_join_read),
    "join_count": ("decoy_engine.execution.out_of_core._join", _site_join_count),
}


def _site_cell(arena: ScratchArena, monkeypatch: pytest.MonkeyPatch, cell: str) -> None:
    module, build = SITES[cell]
    call = build(Path(arena.local_path()), monkeypatch)
    with monkeypatch.context() as raw_only:  # the site's own boundary lifted: the library's text
        raw_only.setattr(f"{module}.scratch_native", lambda fn, *a, **k: fn(*a, **k), raising=False)
        raw = _raw(call)
    assert any(s in str(raw) for s in SENTINELS), f"non-vacuity: {raw!r}"
    with pytest.raises(FileAccessReadError) as info:
        call()
    _assert_value_free(info.value)


@pytest.mark.usefixtures("scratch_env_clean")
@pytest.mark.parametrize("cell", sorted({*NATIVE, *SITES}))
def test_native_failure_text_is_value_free(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: AbstractContextManager[object],
    cell: str,
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with ScratchArena.fresh() as arena, policy:
        if cell in SITES:
            _site_cell(arena, monkeypatch, cell)
            return
        call = NATIVE[cell](arena)
        raw = _raw(call)
        assert any(s in str(raw) for s in SENTINELS), f"non-vacuity: {raw!r}"
        with pytest.raises(FileAccessReadError) as info:
            scratch_native(call)
        _assert_value_free(info.value)


def test_batch_pulls_take_the_same_mapping(policy: AbstractContextManager[object]) -> None:
    def batches() -> Iterator[int]:
        yield 1
        pa.array(["123-45-6789"]).cast(pa.int64())
        yield 2  # pragma: no cover - the cast fails first

    pulled: list[int] = []
    with policy, pytest.raises(FileAccessReadError) as info:
        pulled.extend(scratch_native_iter(batches()))
    assert pulled == [1]
    _assert_value_free(info.value)
    assert list(scratch_native_iter(iter([3, 4]))) == [3, 4]


def _raise(exc: BaseException) -> Callable[[], object]:
    def fail() -> object:
        raise exc

    return fail


@pytest.mark.parametrize(
    "cell", ["memory_error", "duckdb_out_of_memory", "text_recognised_memory", "enospc", "denial"]
)
def test_classified_failures_keep_their_class(
    policy: AbstractContextManager[object], cell: str
) -> None:
    raised = {
        "memory_error": MemoryError(),
        "duckdb_out_of_memory": duckdb.OutOfMemoryException("out of memory"),
        "text_recognised_memory": pa.ArrowException("Unknown error: Wrapping 123-45-6789 failed"),
        "enospc": OSError(errno.ENOSPC, "No space left on device", f"{SECRET}/ssn_col"),
        "denial": FileAccessDenied("sources.patients"),
    }[cell]
    with policy, pytest.raises(BaseException) as info:
        scratch_native(_raise(raised))
    out = info.value
    if cell in ("memory_error", "duckdb_out_of_memory", "denial"):
        assert out is raised  # classified by type: the same object, untouched
        return
    assert type(out) is type(raised) and out is not raised
    assert not any(s in f"{out!s} {out!r}" for s in SENTINELS), repr(out)
    assert out.__cause__ is None and out.__context__ is None
    if cell == "enospc":
        assert isinstance(out, OSError) and out.errno == errno.ENOSPC and out.filename is None
    else:
        assert is_memory_failure(out)


# -- AT-0: a text-recognised memory failure is fixed text at the strict boundary (S2a-0) -----

_MARKED_CELL = "digital envelope routines 123-45-6789"


def _marked_cast(arena: ScratchArena) -> Callable[[], object]:
    return lambda: pa.array([_MARKED_CELL]).cast(pa.int64())


def _marked_drain(arena: ScratchArena) -> Callable[[], object]:
    con = duckdb.connect()
    con.execute(f"CREATE TABLE t AS SELECT '{_MARKED_CELL}' AS ssn_col")
    rel = con.sql("SELECT CAST(ssn_col AS INTEGER) FROM t")  # lazy: only the fetch fails
    return lambda: rel.fetch_arrow_table()


@pytest.mark.usefixtures("scratch_env_clean")
@pytest.mark.parametrize("cell", ["cast", "drain"])
def test_text_memory_failure_is_fixed_text(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    policy: AbstractContextManager[object],
    cell: str,
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    build = {"cast": _marked_cast, "drain": _marked_drain}[cell]
    with ScratchArena.fresh() as arena, policy:
        call = build(arena)
        raw = _raw(call)
        # Non-vacuity: the library text quotes the cell and carries a memory marker.
        assert "123-45-6789" in str(raw) and is_memory_failure(raw), repr(raw)
        with pytest.raises(type(raw)) as info:
            scratch_native(call)
    out = info.value
    assert is_memory_failure(out)
    assert str(out) == fileaccess.MEMORY_TEXT
    assert not any(s in f"{out!s} {out!r} {out.args!r}" for s in SENTINELS), repr(out)
    assert out.__cause__ is None and out.__context__ is None


@pytest.mark.usefixtures("scratch_env_clean")
def test_marker_free_cast_is_not_a_memory_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: AbstractContextManager[object]
) -> None:
    # The ordinary control of AT-0: the same cast without a marker is a read error.
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with ScratchArena.fresh() as arena, policy:
        call = _arrow_cast(arena)
        with pytest.raises(FileAccessReadError) as info:
            scratch_native(call)
    assert not is_memory_failure(info.value)
    _assert_value_free(info.value)


# -- AT-3: footer reads go through `read_footer` and leave value-free (S2a-1c-ii-b) ------------


def _footer_failure(*_: object, **__: object) -> object:
    raise pa.ArrowInvalid(f"Could not open Parquet input source '{SECRET}/patients_tbl': ssn_col")


def _footer_read(cell: str, path: Path) -> object:
    from decoy_engine.execution.out_of_core import _batch_join, _multi_parent, _route_policy
    from decoy_engine.execution.out_of_core._relation import ParentKeyRelation
    from decoy_engine.execution.out_of_core._scratch import read_footer

    relation = ParentKeyRelation(path=path)
    inputs = _joiner_inputs(path.parent)
    return {
        "batch_join": lambda: _batch_join.ChildFkBatchJoiner(
            **inputs, child_key_types=(pa.string(),), temp_dir=path.parent / "joiner"
        ),
        "read_footer": lambda: read_footer(path),
        "route_policy": lambda: _route_policy._parent_key_count(relation),
        "multi_parent": lambda: _multi_parent._masked_types(relation),
    }[cell]()


def test_footer_injection_carries_the_sentinel(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(pq, "read_metadata", _footer_failure)
    raw = _raw(lambda: pq.read_metadata(tmp_path / "x.parquet"))
    assert any(s in str(raw) for s in SENTINELS), repr(raw)


@pytest.mark.parametrize("cell", ["read_footer", "route_policy", "multi_parent", "batch_join"])
def test_footer_read_is_value_free(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    policy: AbstractContextManager[object],
    cell: str,
) -> None:
    monkeypatch.setattr(pq, "read_metadata", _footer_failure)
    with policy, pytest.raises(FileAccessReadError) as info:
        _footer_read(cell, tmp_path / "x.parquet")
    _assert_value_free(info.value)


def test_read_footer_returns_the_metadata(tmp_path: Path) -> None:
    from decoy_engine.execution.out_of_core._scratch import read_footer

    path = tmp_path / "t.parquet"
    pq.write_table(pa.table({"a": [1, 2, 3]}), path)
    assert read_footer(path).num_rows == 3


# -- scan integrity (S2a-1c-iii-a): each bare DuckDB call there goes through `scratch_native` ----


class _FailingConn:
    """A real connection whose named call fails with a DuckDB error that carries the sentinels."""

    def __init__(self, conn: duckdb.DuckDBPyConnection, fail_on: str, nth: int = 1) -> None:
        self._conn, self._fail_on, self._left = conn, fail_on, nth

    def _hit(self, name: str) -> bool:
        if name != self._fail_on:
            return False
        self._left -= 1
        return self._left <= 0

    def register(self, name: str, source: object) -> object:
        if self._hit("register"):
            raise duckdb.IOException(f"Cannot read {SECRET}/ssn_col 123-45-6789 in patients_tbl")
        return self._conn.register(name, source)

    def execute(self, sql: str, *params: object) -> object:
        if self._hit("drop" if sql.startswith("DROP") else "execute"):
            raise duckdb.IOException(f"Cannot write {SECRET}/ssn_col 123-45-6789 in patients_tbl")
        if self._fail_on == "fetchall" and sql.startswith("SELECT count(*) FROM parent"):
            return _FailingCursor()
        return self._conn.execute(sql, *params)

    def __getattr__(self, name: str) -> object:
        return getattr(self._conn, name)


class _FailingCursor:
    def fetchall(self) -> object:
        raise duckdb.IOException(f"Cannot read {SECRET}/ssn_col 123-45-6789 in patients_tbl")


def _scan_keys() -> KeyBatches:
    from decoy_engine.profiling._scan_integrity import KeyBatches

    table = pa.table({"k0": [1, 2, 3]})
    return KeyBatches(table.schema, lambda: iter(table.to_batches()), bounded=True)


def _scan_integrity_call(
    cell: str, scratch: ScratchDir, monkeypatch: pytest.MonkeyPatch
) -> Callable[[], object]:
    from decoy_engine.execution.out_of_core import _duckdb
    from decoy_engine.profiling import _scan_integrity

    fail_on, nth = {
        "load": ("register", 1),
        "count": ("fetchall", 1),
        "key_facts": ("drop", 1),  # the bare `DROP TABLE child` after the first child's counts
        "column_distinct": ("register", 1),
    }[cell]
    real = _duckdb.connect_duckdb
    monkeypatch.setattr(
        _duckdb,
        "connect_duckdb",
        lambda *, temp_dir, memory_limit=None: _FailingConn(
            real(temp_dir=temp_dir, memory_limit=memory_limit), fail_on, nth
        ),
    )
    keys = _scan_keys()
    if cell == "column_distinct":
        return lambda: _scan_integrity.column_distinct(keys, scratch=scratch, memory_limit="1GB")
    return lambda: _scan_integrity.key_facts(keys, [keys], scratch=scratch, memory_limit="1GB")


@pytest.mark.usefixtures("scratch_env_clean")
@pytest.mark.parametrize("cell", ["load", "count", "key_facts", "column_distinct"])
def test_scan_integrity_failure_text_is_value_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cell: str
) -> None:
    from decoy_engine.fileaccess.adapters import duckdb as duckdb_adapter
    from decoy_engine.profiling import _scan_integrity

    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with fileaccess.stage_scratch() as stage:
        call = _scan_integrity_call(cell, stage.create_dir("r0"), monkeypatch)
        with monkeypatch.context() as raw_only:  # the module's own boundary lifted
            # `column_distinct` registers through `register_stream`, whose boundary is the adapter's.
            for module in (_scan_integrity, duckdb_adapter):
                raw_only.setattr(module, "scratch_native", lambda fn, *a, **k: fn(*a, **k))
            raw = _raw(call)
        assert any(s in str(raw) for s in SENTINELS), f"non-vacuity: {raw!r}"
        with pytest.raises(FileAccessReadError) as info:
            call()
        _assert_value_free(info.value)
