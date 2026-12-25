"""`register_stream`: a producer's failure keeps its type and never shows its text.

DuckDB pulls batches through the Arrow C interface, which carries only a message. A failure in
the producer therefore came back as `InvalidInputException` with the producer's text in it: a
memory failure was no longer one, and the text could hold a value.
"""

from __future__ import annotations

import contextlib
import errno
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import duckdb
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine._safe_text import is_memory_failure
from decoy_engine.errors import ConnectorError
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core import _relation as relation_mod
from decoy_engine.execution.out_of_core._payload_store import SpillChildKeys
from decoy_engine.execution.out_of_core._stream_join import StreamFkJoiner
from decoy_engine.fileaccess import FileAccessReadError
from decoy_engine.fileaccess.adapters import duckdb as duckdb_adapter
from decoy_engine.fileaccess.adapters.duckdb import register_stream
from decoy_engine.profiling import column_distinct
from decoy_engine.profiling._scan_integrity import KeyBatches
from decoy_engine.sdk import PermanentError, TransientError
from tests.unit.execution._ooc_fixtures import OocEdgeFixture, simple_edge_fixture

_SENTINEL = "SENTINEL-4111-1111"
_SCHEMA = pa.schema([("n", pa.int64())])
_CODE = reasons.runtime.OUT_OF_CORE_CHILD_COLUMN_MISSING


def _coded() -> ExecutionError:
    exc = ExecutionError(code=_CODE)
    exc.__cause__ = ValueError(_SENTINEL)
    return exc


def _interrupt(*, explicit: bool) -> KeyboardInterrupt:
    """Arrow can surface exhaustion as an interrupt raised over the memory error."""
    exc = KeyboardInterrupt()
    memory = pa.ArrowMemoryError(_SENTINEL)
    if explicit:
        exc.__cause__ = memory
    else:
        exc.__context__ = memory
    return exc


class _RateLimitedError(TransientError):
    """A connector author's own retryable error, whose constructor is not the base's."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail, kind="transient")


_CONNECTOR_KINDS = {
    "connector": "conflict",
    "connector_transient": "transient",
    "connector_permanent": "not_found",
    "connector_third_party": "transient",
    "connector_unknown_kind": "unexpected",
}


# producer failure -> the type the caller must see
_FAILURES: dict[str, tuple[Callable[[], BaseException], type[BaseException]]] = {
    "memory": (lambda: MemoryError(_SENTINEL), MemoryError),
    "arrow_memory": (lambda: pa.ArrowMemoryError(_SENTINEL), pa.ArrowMemoryError),
    "memory_cause_interrupt": (lambda: _interrupt(explicit=True), pa.ArrowMemoryError),
    "memory_context_interrupt": (lambda: _interrupt(explicit=False), pa.ArrowMemoryError),
    "arrow_invalid": (lambda: pa.ArrowInvalid(_SENTINEL), FileAccessReadError),
    "os_error": (lambda: OSError(_SENTINEL), FileAccessReadError),
    "disk_full": (lambda: OSError(errno.ENOSPC, _SENTINEL), OSError),
    "coded": (_coded, ExecutionError),
    "connector": (lambda: ConnectorError(_SENTINEL, kind="conflict"), ConnectorError),
    "connector_transient": (lambda: TransientError(_SENTINEL, kind="transient"), TransientError),
    "connector_permanent": (lambda: PermanentError(_SENTINEL, kind="not_found"), PermanentError),
    "connector_third_party": (lambda: _RateLimitedError(_SENTINEL), TransientError),
    "connector_unknown_kind": (
        lambda: TransientError(_SENTINEL, kind=_SENTINEL),  # type: ignore[arg-type]
        TransientError,
    ),
    "interrupt": (lambda: KeyboardInterrupt(_SENTINEL), KeyboardInterrupt),
}


def _assert_typed_and_value_free(name: str, exc: BaseException) -> None:
    assert isinstance(exc, _FAILURES[name][1]), repr(exc)
    assert exc.__cause__ is None and exc.__suppress_context__
    link: BaseException | None = exc
    while link is not None:
        assert _SENTINEL not in str(link)
        link = link.__cause__ or link.__context__
    assert is_memory_failure(exc) == ("memory" in name)
    if name == "disk_full":
        assert isinstance(exc, OSError) and exc.errno == errno.ENOSPC
    if name in _CONNECTOR_KINDS:
        assert type(exc) is _FAILURES[name][1]
        assert isinstance(exc, ConnectorError) and exc.kind == _CONNECTOR_KINDS[name]
    if name == "coded":
        assert isinstance(exc, ExecutionError) and exc.code == _CODE


def _failing(first: pa.RecordBatch, error: Callable[[], BaseException]) -> Iterator[pa.RecordBatch]:
    yield first
    raise error()


def _eager(conn: duckdb.DuckDBPyConnection) -> None:
    conn.execute("SELECT sum(n) FROM t").fetchall()


def _deferred(conn: duckdb.DuckDBPyConnection) -> None:
    for _ in conn.execute("SELECT n FROM t").to_arrow_reader(1000):
        pass


@pytest.mark.parametrize("consume", [_eager, _deferred])
@pytest.mark.parametrize("name", sorted(_FAILURES))
def test_producer_failure_keeps_its_type_and_drops_its_text(
    name: str, consume: Callable[[duckdb.DuckDBPyConnection], None]
) -> None:
    error, expected = _FAILURES[name]
    first = pa.record_batch([pa.array(range(100_000))], schema=_SCHEMA)
    reader = pa.RecordBatchReader.from_batches(_SCHEMA, _failing(first, error))
    with (
        duckdb.connect(config={"threads": 1}) as conn,
        pytest.raises(expected) as info,
        register_stream(conn, "t", reader),
    ):
        consume(conn)
    _assert_typed_and_value_free(name, info.value)


def test_a_memory_error_the_caller_is_handling_is_not_the_readers() -> None:
    """A retry runs inside the handler of the failure it retries."""
    first = pa.record_batch([pa.array([1])], schema=_SCHEMA)
    reader = pa.RecordBatchReader.from_batches(_SCHEMA, _failing(first, _FAILURES["coded"][0]))
    # One thread, so the pull runs on this one, under the handler.
    with duckdb.connect(config={"threads": 1}) as conn, pytest.raises(ExecutionError) as info:
        try:
            raise MemoryError
        except MemoryError:
            with register_stream(conn, "t", reader):
                _eager(conn)
    assert info.value.code == _CODE


def test_running_out_of_memory_while_typing_a_failure_is_a_memory_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def exhausted(*args: object, **kwargs: object) -> None:
        raise MemoryError(_SENTINEL)

    monkeypatch.setattr(duckdb_adapter, "fresh_resource_failure", exhausted)
    first = pa.record_batch([pa.array([1])], schema=_SCHEMA)
    reader = pa.RecordBatchReader.from_batches(_SCHEMA, _failing(first, lambda: OSError(_SENTINEL)))
    with (
        duckdb.connect(config={"threads": 1}) as conn,
        pytest.raises(MemoryError) as info,
        register_stream(conn, "t", reader),
    ):
        _eager(conn)
    _assert_typed_and_value_free("memory", info.value)


def test_a_missing_duckdb_keeps_its_coded_refusal(tmp_path: Path) -> None:
    script = """
import sys
sys.modules["duckdb"] = None
import pyarrow as pa
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.profiling import column_distinct
from decoy_engine.profiling._scan_integrity import KeyBatches
schema = pa.schema([("k0", pa.int64())])
try:
    column_distinct(
        KeyBatches(schema, lambda: iter(()), bounded=True), scratch=sys.argv[1], memory_limit="64MB"
    )
except ExecutionError as exc:
    print(exc.code)
"""
    proc = subprocess.run(  # noqa: S603 -- fixed script, this interpreter
        [sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True, check=False
    )
    assert proc.stdout.split() == [reasons.runtime.OUT_OF_CORE_BACKEND_UNAVAILABLE], proc.stderr


def test_a_query_error_of_its_own_passes_unchanged() -> None:
    reader = pa.RecordBatchReader.from_batches(_SCHEMA, iter(()))
    with (
        duckdb.connect() as conn,
        pytest.raises(duckdb.BinderException),
        register_stream(conn, "t", reader),
    ):
        conn.execute("SELECT missing FROM t")


def test_a_second_read_of_one_registration_raises() -> None:
    batch = pa.record_batch([pa.array([1, 2])], schema=_SCHEMA)
    reader = pa.RecordBatchReader.from_batches(_SCHEMA, iter([batch]))
    with duckdb.connect() as conn, register_stream(conn, "t", reader):
        assert conn.execute("SELECT count(*) FROM t").fetchall() == [(2,)]
        with pytest.raises(duckdb.InvalidInputException):
            conn.execute("SELECT count(*) FROM t").fetchall()


@pytest.fixture
def edge(tmp_path: Path) -> OocEdgeFixture:
    return simple_edge_fixture(tmp_path / "fx")


_SCANS: dict[str, Callable[[StreamFkJoiner], object]] = {
    "total_orphans": lambda j: j.total_orphans(),
    "iter_join_rows": lambda j: list(j.iter_join_rows(64)),
    "unordered": lambda j: list(j._iter_unordered_join_rows(64)),
}


@pytest.mark.parametrize("name", ["memory", "arrow_invalid", "os_error"])
@pytest.mark.parametrize("scan", sorted(_SCANS))
def test_every_joiner_scan_reports_a_spill_failure_typed(
    scan: str, name: str, edge: OocEdgeFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    error, expected = _FAILURES[name]
    original = SpillChildKeys.open_reader

    @contextlib.contextmanager
    def failing(self: SpillChildKeys, **kwargs: bool) -> Iterator[pa.RecordBatchReader]:
        with original(self, **kwargs) as reader:
            batches = _failing(reader.read_next_batch(), error)
            yield pa.RecordBatchReader.from_batches(reader.schema, batches)

    monkeypatch.setattr(SpillChildKeys, "open_reader", failing)
    with StreamFkJoiner(
        edge=edge.edge,
        parent_relation=edge.parent_relation,
        child_key_types=edge.child_key_types,
        temp_dir=tmp_path / "join",
    ) as joiner:
        joiner.stage_keys(edge.child.to_batches())
        with pytest.raises(expected) as info:
            _SCANS[scan](joiner)
        _assert_typed_and_value_free(name, info.value)
        assert joiner._conn is not None
        views = joiner._conn.execute("SELECT view_name FROM duckdb_views()").fetchall()
        assert ("child_keys",) not in views


@pytest.mark.parametrize("name", ["memory", "arrow_invalid", "disk_full", "coded"])
def test_parent_relation_build_reports_a_producer_failure_typed(
    name: str, edge: OocEdgeFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    error, expected = _FAILURES[name]
    original = relation_mod._relation_staging_batches
    monkeypatch.setattr(
        relation_mod,
        "_relation_staging_batches",
        lambda **kwargs: _failing(next(original(**kwargs)), error),
    )
    parent = pa.table({"key": ["c1", "c2"]})
    with pytest.raises(expected) as info:
        relation_mod.build_parent_key_relation_from_tables(
            source_parent=parent, masked_parent=parent, edge=edge.edge, temp_dir=tmp_path / "rel"
        )
    _assert_typed_and_value_free(name, info.value)


@pytest.mark.parametrize("name", ["memory", "arrow_invalid", "disk_full", "coded"])
def test_distinct_count_reports_a_producer_failure_typed(name: str, tmp_path: Path) -> None:
    error, expected = _FAILURES[name]
    first = pa.record_batch({"k0": pa.array(["a", "b"])})
    keys = KeyBatches(first.schema, lambda: _failing(first, error), bounded=True)
    with pytest.raises(expected) as info:
        column_distinct(keys, scratch=tmp_path, memory_limit="256MB")
    _assert_typed_and_value_free(name, info.value)


@pytest.mark.serial  # waits on background threads
def test_nothing_is_pulled_after_duckdb_runs_out_of_memory() -> None:
    pulls: list[int] = []
    total = 200
    schema = pa.schema([("k", pa.string())])

    def batches() -> Iterator[pa.RecordBatch]:
        for i in range(total):
            pulls.append(i)
            yield pa.record_batch(
                [pa.array([f"{i:06d}-{row:06d}-{'x' * 64}" for row in range(5000)])], schema=schema
            )

    config = {"threads": 1, "memory_limit": "16MB", "max_temp_directory_size": "0KB"}
    with duckdb.connect(config=config) as conn:
        reader = pa.RecordBatchReader.from_batches(schema, batches())
        with (
            pytest.raises(duckdb.OutOfMemoryException),
            register_stream(conn, "t", reader),
        ):
            conn.execute("SELECT count(DISTINCT k) FROM t")
        at_error = len(pulls)
        assert at_error < total
        time.sleep(0.5)
        assert len(pulls) == at_error
