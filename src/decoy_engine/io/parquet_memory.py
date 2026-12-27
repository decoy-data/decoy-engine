"""Read Parquet that is already in memory without leaving Python-owned buffers on Arrow threads.

`pq.read_table(pa.BufferReader(payload))` hands the `bytes` object to Arrow. With default options
Arrow schedules the read on its CPU and IO thread pools, and a pool task can still hold a
reference to that Python buffer when the interpreter shuts down. Releasing it there takes the GIL
on a dying thread and the process aborts with `terminate called without an active exception`
after the output is complete (apache/arrow#54536, related: #34314). It shows only under load: 55
aborts in 3000 runs (1.83%) with six workers running at once, 0 in 3000 after this change.

This helper is the one way the engine reads in-memory Parquet. It copies the payload into
Arrow-owned memory, so Arrow never references a Python object. `use_threads=False` turns off
threaded column reads and `pre_buffer=False` turns off prebuffering, so the read runs on the
calling thread. `tests/sentry/defects/test_in_memory_parquet_reads.py` fails when engine code
passes a `BufferReader`, `py_buffer`, `BytesIO` or `MemoryHandle` straight to `read_table`,
`ParquetFile`, `read_metadata` or `read_schema`. It matches calls by their last name and does not
look at other readers (IPC, CSV) or at buffers built for other purposes.
"""

from __future__ import annotations

import pyarrow as pa
import pyarrow.parquet as pq


def read_parquet_bytes(payload: bytes | bytearray | memoryview) -> pa.Table:
    """The table in `payload`, read on the calling thread from an Arrow-owned copy.

    A `memoryview` is flattened with `tobytes()` first, so a signed, multidimensional or strided
    view reads like the same bytes. `bytes` and `bytearray` are copied once, straight into Arrow.
    """
    raw = payload.tobytes() if isinstance(payload, memoryview) else payload
    owned = pa.allocate_buffer(len(raw))
    memoryview(owned).cast("B")[:] = raw
    return pq.read_table(
        pa.BufferReader(owned), use_threads=False, pre_buffer=False, partitioning=None
    )
