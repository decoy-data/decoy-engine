"""DuckDB helper for out-of-core relational operators."""

from __future__ import annotations

import contextlib
import contextvars
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._safe_text import fresh_resource_failure
from decoy_engine.errors import DecoyError
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core._scratch import scratch_arena
from decoy_engine.execution.pipeline import detect_usable_cpus
from decoy_engine.fileaccess import ScratchArena, ScratchDir, scratch_native
from decoy_engine.fileaccess._protected_dir import Win32Scratch
from decoy_engine.internal.memory_limit import parse_megabytes

# `_budget.py` (`resolve_budget` / `resolve_ooc_memory_limit`) is the only
# producer of the `memory_limit` string this module consumes, and it always
# emits `f"{mib}MB"` (decimal MiB count, base-10 "MB" suffix DuckDB reads
# literally). Parsing that shape back to bytes here is exact for every
# in-repo caller; an unrecognized shape (a hand-written literal outside that
# contract) degrades to no thread override rather than guessing.
# COPY options for a scratch Parquet file `precreate_private` made 0600: DuckDB writes that file
# in place instead of a sibling temp file renamed over it with an umask-derived mode.
PRIVATE_COPY = "FORMAT PARQUET, USE_TMP_FILE false"

# Per-thread working-set estimate DuckDB's own threads config is sized
# against: each thread holds its own scan/build buffers on top of the shared
# buffer manager, so an unthrottled thread count (DuckDB's own default is the
# CPU count) can multiply that per-thread overhead past a small memory_limit
# before any operator even spills.
_THREAD_BYTES_PER_THREAD = 2 * 1024 * 1024 * 1024  # 2 GiB


@dataclass(frozen=True, order=True)
class AppliedConnection:
    """What one connection was opened with; a None field was left to DuckDB's own default."""

    memory_limit_bytes: int | None
    threads: int | None


class DuckDBRunRecorder:
    """The thread cap bound for one run and the settings every connection of it applied."""

    def __init__(self, thread_cap: int | None) -> None:
        self.thread_cap = thread_cap
        self._applied: set[AppliedConnection] = set()
        self._lock = threading.Lock()

    def record(self, applied: AppliedConnection) -> None:
        with self._lock:
            self._applied.add(applied)

    def applied(self) -> list[AppliedConnection]:
        with self._lock:
            return sorted(self._applied, key=lambda a: (a.memory_limit_bytes or 0, a.threads or 0))


# Run-scoped, not process-global: `connect_duckdb` has six nested callers that never see the
# run's arguments, and two runs in one process must not read each other's cap.
_RUN: contextvars.ContextVar[DuckDBRunRecorder | None] = contextvars.ContextVar(
    "decoy_duckdb_run", default=None
)


@contextlib.contextmanager
def bind_duckdb_run(thread_cap: int | None) -> Iterator[DuckDBRunRecorder]:
    """Bind `thread_cap` for every `connect_duckdb` call made inside the block."""
    recorder = DuckDBRunRecorder(thread_cap)
    token = _RUN.set(recorder)
    try:
        yield recorder
    finally:
        _RUN.reset(token)


def current_duckdb_run() -> DuckDBRunRecorder | None:
    """The recorder bound for this run, or `None` outside `bind_duckdb_run`."""
    return _RUN.get()


def connect_duckdb(
    *, temp_dir: ScratchArena | ScratchDir | Win32Scratch | Path, memory_limit: str | None = None
):
    """Open an in-memory DuckDB connection that spills into ``temp_dir``: an arena child or any
    other `ScratchDir`, or a path adopted as one (transition arm (c)). Building it goes through the native boundary."""
    try:
        from decoy_engine.fileaccess.adapters import duckdb as duckdb_adapter
    except ModuleNotFoundError as exc:  # pragma: no cover - covered in no-duckdb envs
        raise ExecutionError(
            code=reasons.runtime.OUT_OF_CORE_BACKEND_UNAVAILABLE,
            message="DuckDB is required for the out-of-core relationship route.",
        ) from exc

    spill = scratch_arena(temp_dir)
    # duckdb.connect's config maps str keys to a union value type; widen the
    # annotation to that surface even though every value here is a str/bool/int.
    # DuckDB's spill is the engine's own native call, so an arena under a caller's issued root gives
    # its path up here (`engine=True`); a path released to a caller stays refused.
    if isinstance(spill, Win32Scratch):
        path = spill.spill_path()
    elif isinstance(spill, ScratchArena):
        path = spill.local_path(engine=True)
    else:
        path = spill.local_path()
    config: dict[str, str | bool | int | float | list[str]] = {"temp_directory": path}
    # preserve_insertion_order=False lets DuckDB's window/sort/aggregate
    # operators spill their state instead of pinning it all in memory to
    # preserve row order it does not need to guarantee on its own -- SAFE
    # here only because of a route-wide invariant this connection's callers
    # all honor: any DuckDB result whose row order reaches this route's
    # OUTPUT carries an explicit `ORDER BY` at the point it is read back
    # (`_batch_join.py` and `_join.py` both `ORDER BY __decoy_row_nr`), and
    # `_relation.py`'s dedup result is consumed only as a hash-join build
    # side (`_batch_join.py`'s `parent_keys` view), never order-sensitively.
    # A future caller of `connect_duckdb` that reads unordered output would
    # violate this invariant, not this setting.
    config["preserve_insertion_order"] = False
    run = _RUN.get()
    if memory_limit is not None:
        config["memory_limit"] = memory_limit
    threads = _threads_for_memory_limit(memory_limit, thread_cap=run.thread_cap if run else None)
    if threads is not None:
        config["threads"] = threads
    conn = scratch_native(duckdb_adapter.connect_internal, config)
    if run is not None:
        run.record(AppliedConnection(_memory_limit_bytes(memory_limit), threads))
    return conn


@contextlib.contextmanager
def register_stream(conn: Any, name: str, reader: pa.RecordBatchReader) -> Iterator[None]:
    """Register `reader` as `name` for the block, so DuckDB pulls each batch only when it needs it.

    Given the reader object, DuckDB wraps it in a `pyarrow.dataset` scanner to push filters and
    projections down. That scanner reads ahead on background threads up to its own limit, which
    `memory_limit` does not cover: about 200 MB of a child-key spill was resident before the join
    had used a fifth of it. Given the reader's C stream, DuckDB pulls from it directly. It then
    converts every column, so pass a reader that holds only the columns the query needs.

    Run and drain the query inside the block. The C interface carries only a message, so DuckDB
    reports a failure of the reader as its own error with the reader's text in it. The block raises
    the reader's failure instead: typed as `scratch_native` types it, and without that text. The
    caller unregisters `name`.
    """
    failed: list[BaseException] = []
    # An error the caller is already handling becomes the context of ours; it says nothing here.
    handling = sys.exc_info()[1]
    inherited_id = None if handling is None else id(handling)

    def pulled() -> Iterator[pa.RecordBatch]:
        try:
            yield from reader
            return
        except GeneratorExit:
            raise
        except BaseException as exc:
            failure = _value_free(exc, inherited_id)
        failed.append(failure)
        raise failure

    schema = reader.schema.remove_metadata()
    stream = pa.RecordBatchReader.from_batches(schema, pulled())
    scratch_native(conn.register, name, stream.__arrow_c_stream__())
    try:
        yield
    except Exception:
        if not failed:
            raise
    if failed:
        raise failed[0] from None


def _value_free(exc: BaseException, inherited_id: int | None) -> BaseException:
    """The reader failure `exc` as the typed error that may leave the engine, with no chain: Arrow
    prints the whole chain into the text DuckDB reports.

    A memory failure is read from the chain first, because Arrow can surface one as an interrupt.
    A coded refusal holds no free text, so it keeps its code where `scratch_native` would make it
    a read error."""
    typed = fresh_resource_failure(exc, inherited_id=inherited_id)
    if typed is None:
        typed = exc
        if isinstance(exc, Exception) and not isinstance(exc, ExecutionError):
            try:
                scratch_native(_raise, exc)
            except DecoyError as mapped:
                typed = mapped
    typed.__cause__ = typed.__context__ = None
    return typed


def _raise(exc: Exception) -> None:
    raise exc


def _memory_limit_bytes(memory_limit: str | None) -> int | None:
    megabytes = parse_megabytes(memory_limit)
    return None if megabytes is None else megabytes * 1024 * 1024


def _threads_for_memory_limit(
    memory_limit: str | None, *, thread_cap: int | None = None
) -> int | None:
    """DuckDB thread count: ``max(1, min(cap or usable CPUs, memory_limit // 2 GiB))``.

    The memory term is ~2 GiB per thread of the `"<MiB>MB"` limit `_budget.py` always emits. A
    `memory_limit` that is missing or not that shape has no memory term: with a cap the result is
    ``max(1, min(cap, usable CPUs))``, and without one it is None, leaving DuckDB's own default
    (the CPU count) in place rather than mis-deriving a figure.

    When a cap is given and CPU detection raises, the cap stands in for the CPU term, so the
    documented `out_of_core_threads` workaround for an unreadable cgroup works. Without a cap the
    detection error is not swallowed.
    """
    memory_limit_bytes = _memory_limit_bytes(memory_limit)
    if memory_limit_bytes is None and thread_cap is None:
        return None
    ceilings: list[int] = []
    try:
        ceilings.append(detect_usable_cpus())
    except ExecutionError:
        if thread_cap is None:
            raise
    if thread_cap is not None:
        ceilings.append(thread_cap)
    if memory_limit_bytes is not None:
        ceilings.append(memory_limit_bytes // _THREAD_BYTES_PER_THREAD)
    return max(1, min(ceilings))


__all__ = [
    "AppliedConnection",
    "DuckDBRunRecorder",
    "bind_duckdb_run",
    "connect_duckdb",
    "current_duckdb_run",
    "register_stream",
]
