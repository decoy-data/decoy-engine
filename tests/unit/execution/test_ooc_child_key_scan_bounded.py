"""DuckDB's scans of the child-key spill pull one batch at a time.

DuckDB wraps a registered `RecordBatchReader` in a `pyarrow.dataset` scanner, whose
background read-ahead loads far more of the spill than the join has asked for. The peak
then grows with the child table. How much memory it adds also depends on thread timing,
so the peak moves from run to run.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine.execution.out_of_core import _stream_join as stream_join_mod
from decoy_engine.execution.out_of_core._payload_store import SpillChildKeys
from decoy_engine.execution.out_of_core._stream_join import StreamFkJoiner

from ._ooc_fixtures import simple_edge_fixture

pytestmark = pytest.mark.serial  # waits on background threads and reads allocator totals

_BATCHES = 60
_BATCH_ROWS = 20_000
# DuckDB may read a few batches to fill its own vectors and result buffer.
_MAX_HELD = 10


@pytest.fixture
def joiner(tmp_path: Path) -> Iterator[StreamFkJoiner]:
    fx = simple_edge_fixture(tmp_path / "fx")
    key_type = fx.child_key_types[0]
    column = fx.edge.child_columns[0]
    values = fx.child.column(column).combine_chunks()
    keys = pa.concat_arrays([values] * (_BATCH_ROWS // len(values) + 1)).slice(0, _BATCH_ROWS)
    with StreamFkJoiner(
        edge=fx.edge,
        parent_relation=fx.parent_relation,
        child_key_types=(key_type,),
        temp_dir=tmp_path / "join",
        memory_limit="256MB",
    ) as opened:
        opened.stage_keys(pa.record_batch({column: keys}) for _ in range(_BATCHES))
        yield opened


def _count_pulls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count the spill batches read; each entry is the Arrow bytes live at that pull."""
    pulls: list[int] = []
    original = SpillChildKeys.open_reader

    @contextlib.contextmanager
    def counted(self: SpillChildKeys, **kwargs: object) -> Iterator[pa.RecordBatchReader]:
        with original(self, **kwargs) as reader:

            def batches() -> Iterator[pa.RecordBatch]:
                for batch in reader:
                    pulls.append(pa.total_allocated_bytes())
                    yield batch

            yield pa.RecordBatchReader.from_batches(reader.schema, batches())

    monkeypatch.setattr(SpillChildKeys, "open_reader", counted)
    return pulls


def test_unordered_join_does_not_read_ahead_of_its_consumer(
    joiner: StreamFkJoiner, monkeypatch: pytest.MonkeyPatch
) -> None:
    pulls = _count_pulls(monkeypatch)
    rows = joiner._iter_unordered_join_rows(_BATCH_ROWS)
    try:
        next(rows)
        # Read-ahead runs on background threads, so give it time to show itself.
        deadline = time.monotonic() + 2
        while len(pulls) <= _MAX_HELD and time.monotonic() < deadline:
            time.sleep(0.02)
        assert len(pulls) <= _MAX_HELD, f"{len(pulls)} of {_BATCHES} batches read for one output"
        assert sum(batch.num_rows for batch in rows) == (_BATCHES - 1) * _BATCH_ROWS
        assert len(pulls) == _BATCHES
    finally:
        rows.close()


@pytest.mark.parametrize(
    "scan",
    [
        pytest.param(lambda j: j.total_orphans(), id="total_orphans"),
        pytest.param(lambda j: sum(1 for _ in j.iter_join_rows(_BATCH_ROWS)), id="iter_join_rows"),
    ],
)
def test_blocking_scans_hold_few_spill_batches(
    joiner: StreamFkJoiner,
    monkeypatch: pytest.MonkeyPatch,
    scan: Callable[[StreamFkJoiner], int],
) -> None:
    assert joiner._child_keys is not None
    with joiner._child_keys.open_reader() as reader:
        batch_bytes = reader.read_next_batch().nbytes
    pulls = _count_pulls(monkeypatch)
    before = pa.total_allocated_bytes()
    scan(joiner)
    assert len(pulls) == _BATCHES
    held = (max(pulls) - before) / batch_bytes
    assert held <= _MAX_HELD, f"{held:.0f} of {_BATCHES} spill batches were live at once"


@pytest.mark.parametrize(
    ("scan", "columns"),
    [
        pytest.param(lambda j: j.total_orphans(), 2, id="total_orphans"),
        pytest.param(lambda j: j.explain_join(), 2, id="explain_join"),
        pytest.param(lambda j: list(j._iter_unordered_join_rows(64)), 2, id="unordered"),
        pytest.param(lambda j: list(j.iter_join_rows(64)), 3, id="iter_join_rows"),
    ],
)
def test_each_scan_registers_only_the_columns_it_reads(
    joiner: StreamFkJoiner,
    monkeypatch: pytest.MonkeyPatch,
    scan: Callable[[StreamFkJoiner], object],
    columns: int,
) -> None:
    seen: list[list[str]] = []
    original = stream_join_mod.register_stream

    def recording(conn: object, name: str, reader: pa.RecordBatchReader) -> object:
        seen.append(reader.schema.names)
        return original(conn, name, reader)

    monkeypatch.setattr(stream_join_mod, "register_stream", recording)
    scan(joiner)
    assert seen == [["__decoy_row_nr", "__decoy_fk_join_key", "__decoy_src_0"][:columns]]


def test_join_keys_reader_leaves_out_the_raw_source_columns(joiner: StreamFkJoiner) -> None:
    """The plain stream scan converts every column it is given, so a scan that needs only
    the join keys must not hand DuckDB raw values that it might refuse to convert."""
    assert joiner._child_keys is not None
    with joiner._child_keys.open_reader(join_keys_only=True) as reader:
        assert reader.schema.names == ["__decoy_row_nr", "__decoy_fk_join_key"]
        assert reader.read_next_batch().num_rows == _BATCH_ROWS
    with joiner._child_keys.open_reader() as reader:
        assert reader.schema.names[2:] == ["__decoy_src_0"]
