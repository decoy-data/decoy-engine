"""`read_parquet_bytes` reads every bytes-like form of one valid Parquet payload."""

from __future__ import annotations

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.io.parquet_memory import read_parquet_bytes

_TABLE = pa.table({"a": ["x", "y"], "b": [1, 2]})


def _payload() -> bytes:
    sink = pa.BufferOutputStream()
    pq.write_table(_TABLE, sink)
    return sink.getvalue().to_pybytes()


def test_bytes_and_bytearray_round_trip() -> None:
    assert read_parquet_bytes(_payload()).equals(_TABLE)
    assert read_parquet_bytes(bytearray(_payload())).equals(_TABLE)


def test_unsigned_byte_view_round_trips() -> None:
    assert read_parquet_bytes(memoryview(_payload())).equals(_TABLE)


def test_signed_byte_view_round_trips() -> None:
    assert read_parquet_bytes(memoryview(_payload()).cast("b")).equals(_TABLE)


def test_multidimensional_view_round_trips() -> None:
    raw = _payload()
    exact = memoryview(raw).cast("B", shape=[len(raw), 1])
    assert exact.ndim == 2
    assert read_parquet_bytes(exact).equals(_TABLE)


def test_strided_view_round_trips() -> None:
    raw = _payload()
    spread = bytearray(len(raw) * 2)
    spread[::2] = raw
    view = memoryview(spread)[::2]
    assert not view.contiguous
    assert read_parquet_bytes(view).equals(_TABLE)


def test_a_non_parquet_payload_raises() -> None:
    with pytest.raises(pa.ArrowInvalid):
        read_parquet_bytes(b"not parquet")
