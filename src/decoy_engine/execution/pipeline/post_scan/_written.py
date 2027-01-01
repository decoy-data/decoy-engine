"""The key columns of what a run writes, kept so the post-scan gate can judge them when it
cannot read the sink back.

The run's sink is observed (`validators._sink.observe_sink`) and each table's declared key
columns are copied, as they are written, into a narrow scratch file through the engine's one
key stager. A table counts only once the sink has taken every batch and its write and the
file's footer have succeeded, so a table that is missing here blocks at the gate and is never
taken as checked. A table with no declared key has nothing to keep, and fails the run at once if
the sink did not take every batch."""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine import fileaccess, reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core import (
    MaskedKeyStager,
    check_temp_disk_budget,
    resolve_temp_disk_budget,
)
from decoy_engine.verification.postmask import from_lazy

if TYPE_CHECKING:
    from decoy_engine.profile import LazySource
    from decoy_engine.verification.postmask import TableBatches


def key_stager(
    path: Path, table: pa.Table | pa.Schema, columns: tuple[str, ...]
) -> MaskedKeyStager:
    """A stager for the `columns` that `table` (or its schema) holds."""
    schema = table if isinstance(table, pa.Schema) else table.schema
    kept = [c for c in dict.fromkeys(columns) if c in schema.names]
    fixed = pa.schema([schema.field(c) for c in kept])
    return MaskedKeyStager(path, columns=tuple(kept), fixed_schema=fixed)


def staged_copy(path: Path, table: pa.Table, columns: tuple[str, ...]) -> LazySource:
    """`columns` of `table` copied to a narrow scratch file: 0600, under the engine-issued
    scratch root, read back through the stager's own scratch reader."""
    stager = key_stager(path, table, columns)
    try:
        for batch in table.select(stager.columns).to_batches():
            stager.add(batch, batch)
    finally:
        stager.close()
    return stager.source()


class WrittenKeys:
    """A sink observer. `wanted` is each key table's key columns; `root` is a private directory."""

    def __init__(self, wanted: Mapping[str, tuple[str, ...]], root: Path) -> None:
        self._wanted, self._root = wanted, root
        self._exhausted: set[str] = set()
        # The same temp-disk limit the out_of_core route holds its own scratch to.
        self._disk_limit = resolve_temp_disk_budget(fileaccess.scratch_root())
        self._open: dict[str, MaskedKeyStager] = {}
        self._done: dict[str, MaskedKeyStager] = {}

    @staticmethod
    def refuse_if_asked(sink: object) -> None:
        """Refuse a run that would write to a sink whose `gate_checks_written_keys` is True
        when no keys are being kept for it.

        The attribute is a requirement for the run, not a fact about the sink's class: a caller
        sets it only on a run where it asks for the check, and leaves it off where it means to
        stream linked tables unchecked."""
        if getattr(sink, "gate_checks_written_keys", False) is True:
            raise ExecutionError(
                code=reasons.runtime.POST_SCAN_INTEGRITY_SINK_UNREADABLE,
                message="The sink asks for its written keys to be checked, and this run cannot "
                "check them before publishing, so it is refused.",
            )

    def observe_written(self, table: str, data: pa.Table) -> None:
        if table in self._wanted:
            self._stager(table, data.schema)  # a table with no rows has no batch to open it
            for batch in data.to_batches():
                self._keep(table, batch)
            self._exhausted.add(table)  # a whole table is handed over in one call

    def observe_published(self, table: str, batch: pa.RecordBatch) -> None:
        if table in self._wanted:
            self._keep(table, batch)

    def observe_written_exhausted(self, table: str) -> None:
        """The sink read the stream of `table` to its end."""
        self._exhausted.add(table)

    def observe_written_end(self, table: str, schema: pa.Schema) -> None:
        """The write of `table` succeeded: close its file, then count it. A sink that returned
        without reading the whole stream leaves a key table unchecked, and any other table short."""
        if table not in self._wanted:
            if table not in self._exhausted:
                raise ExecutionError(
                    code=reasons.runtime.POST_SCAN_INTEGRITY_SINK_UNREADABLE,
                    message="The sink returned before it had read a whole table, so the run is "
                    "refused.",
                )
        elif table in self._exhausted:
            stager = self._stager(table, schema)
            stager.close()
            if self._disk_limit is not None:
                check_temp_disk_budget(self._root, max_bytes=self._disk_limit)
            self._done[table] = self._open.pop(table)

    def observe_written_done(self, table: str) -> None:
        """As `observe_written_end`, after a whole-table `write`."""
        if table in self._open:
            self.observe_written_end(table, pa.schema([]))

    def _keep(self, table: str, batch: pa.RecordBatch) -> None:
        stager = self._stager(table, batch.schema)
        keys = batch.select(stager.columns)  # the stager reads by position in its own schema
        stager.add(keys, keys)

    def close(self) -> None:
        """Close the files still open after a failed run. Never replaces the run's own error."""
        for stager in self._open.values():
            with contextlib.suppress(Exception):
                stager.close()
        self._open.clear()

    def views(self) -> dict[str, TableBatches]:
        return {table: from_lazy(table, s.source()) for table, s in self._done.items()}

    def _stager(self, table: str, schema: pa.Schema) -> MaskedKeyStager:
        if (stager := self._open.get(table)) is None:
            path = self._root / f"w{len(self._done) + len(self._open):04d}.parquet"
            stager = self._open[table] = key_stager(path, schema, self._wanted[table])
        return stager
