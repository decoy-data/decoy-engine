"""Read Parquet that is already in memory without leaving Python-owned buffers on Arrow threads.

`pq.read_table(pa.BufferReader(payload))` hands the `bytes` object to Arrow. With default options
Arrow schedules the read on its CPU and IO thread pools, and a pool task can still hold a
reference to that Python buffer when the interpreter shuts down. Releasing it there takes the GIL
on a dying thread and the process aborts with `terminate called without an active exception`
after the output is complete (apache/arrow#54536, related: #34314). It is rare, about one run in
200, and shows only under load.

This helper is the one way the engine reads in-memory Parquet. It copies the payload into
Arrow-owned memory, so no Python object is referenced from Arrow at all, and it turns off both
pools (`use_threads=False`, `pre_buffer=False`), so the read finishes on the calling thread.
`tests/unit/io/test_parquet_memory_sentry.py` fails when engine code builds a `BufferReader` or
`py_buffer` outside this module.
"""

from __future__ import annotations

import pyarrow as pa
import pyarrow.parquet as pq


def read_parquet_bytes(payload: bytes | bytearray | memoryview) -> pa.Table:
    """The table in `payload`, read on the calling thread from an Arrow-owned copy."""
    owned = pa.allocate_buffer(len(payload))
    memoryview(owned).cast("B")[:] = payload
    return pq.read_table(pa.BufferReader(owned), use_threads=False, pre_buffer=False)
