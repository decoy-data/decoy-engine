"""DuckDB adapter: the only module that creates DuckDB connections, and the only one that hands
one an Arrow reader (`register_stream`).

Pattern: DuckDB's "Securing DuckDB" guidance for untrusted SQL: `enable_external_access =
false`, `lock_configuration = true`, extension auto-install and auto-load off, unsigned
extensions off. Two kinds of connection:

- Untrusted-SQL connections (`untrusted_session`): in-memory, tables registered as Arrow
  datasets over policy-issued handles, then the configuration locked, so no SQL text can read
  a file, write one, attach a database, load an extension or turn any of this back on.
- Engine-internal connections (`connect_internal`): never given caller SQL text; external
  access stays on because the engine reads and writes its own scratch Parquet through them.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.dataset as ds

from decoy_engine._error_base import fresh_connector_error
from decoy_engine._execution_error import ExecutionError
from decoy_engine._safe_text import MEMORY_TEXT, fresh_resource_failure
from decoy_engine.errors import ConnectorError, DecoyError
from decoy_engine.fileaccess._errors import guarded
from decoy_engine.fileaccess._scratch import scratch_native
from decoy_engine.fileaccess._types import FileHandle
from decoy_engine.fileaccess.adapters.arrow import PARQUET_IN_BATCHES

_UNTRUSTED_CONFIG: dict[str, Any] = {
    "enable_external_access": False,
    "autoinstall_known_extensions": False,
    "autoload_known_extensions": False,
    "allow_unsigned_extensions": False,
}


def statement_kinds(sql: str) -> list[str]:
    """The kind (`SELECT`, `COPY`, `ATTACH`, ...) of each statement DuckDB's own parser finds
    in `sql`, parsed on a throwaway connection that touches no file."""
    con = duckdb.connect(":memory:", config=_UNTRUSTED_CONFIG)
    try:
        return [str(s.type).rsplit(".", 1)[-1] for s in con.extract_statements(sql)]
    finally:
        con.close()


@contextmanager
def untrusted_session(handles: Mapping[str, FileHandle]) -> Iterator[duckdb.DuckDBPyConnection]:
    """A locked in-memory connection with each handle registered under its table name.

    The handles must stay open for the whole session: under a strict policy the scan reads
    the handle's descriptor."""
    con = duckdb.connect(":memory:", config=_UNTRUSTED_CONFIG)
    try:
        for name, handle in handles.items():
            strict = bool(getattr(handle, "strict", True))
            dataset = guarded(
                handle.display, strict, ds.dataset, handle.library_path(), format=PARQUET_IN_BATCHES
            )
            con.register(name, dataset)
        con.execute("SET lock_configuration = true")
        yield con
    finally:
        con.close()


def connect_internal(config: dict[str, Any]) -> duckdb.DuckDBPyConnection:
    """An in-memory connection for the engine's own out-of-core relations.

    Never pass it caller-supplied SQL text: external access is on."""
    return duckdb.connect(database=":memory:", config=config)


@contextmanager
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
    failure: BaseException | None = None
    # Made now: typing a failure can itself run out of memory, and that must stay a memory failure.
    exhausted = MemoryError(MEMORY_TEXT)
    # An error the caller is already handling becomes the context of ours; it says nothing here.
    handling = sys.exc_info()[1]
    inherited_id = None if handling is None else id(handling)

    def pulled() -> Iterator[pa.RecordBatch]:
        nonlocal failure
        try:
            yield from reader
            return
        except GeneratorExit:
            raise
        except BaseException as exc:
            failure = exhausted
            with suppress(MemoryError):
                failure = _value_free(exc, inherited_id)
        raise failure

    schema = reader.schema.remove_metadata()
    stream = pa.RecordBatchReader.from_batches(schema, pulled())
    scratch_native(conn.register, name, stream.__arrow_c_stream__())
    try:
        yield
    except Exception:
        if failure is None:
            raise
    if failure is not None:
        raise failure from None


def _value_free(exc: BaseException, inherited_id: int | None) -> BaseException:
    """The reader failure `exc` as the typed error that may leave the engine, with no chain: Arrow
    prints the whole chain into the text DuckDB reports.

    A memory failure is read from the chain first, because Arrow can surface one as an interrupt.
    A coded refusal holds no free text, so it keeps its code where `scratch_native` would make it
    a read error."""
    typed = fresh_resource_failure(exc, inherited_id=inherited_id)
    if typed is None and isinstance(exc, ConnectorError):
        typed = fresh_connector_error(exc, "a connector failed while a stream was read")
    if typed is None and isinstance(exc, KeyboardInterrupt):
        typed = KeyboardInterrupt()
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
