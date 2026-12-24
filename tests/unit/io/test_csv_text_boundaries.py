"""Acceptance tests of `io.csv_text`: what happens at a read boundary and what a read holds."""

from __future__ import annotations

import io
import random
import tracemalloc
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import errors
from decoy_engine.io import csv_framer, csv_text
from decoy_engine.io.bounded_reader import CsvMalformed, CsvRecordExceedsMaxRowBytes

from ._csv_text_support import batches, names, opener, rows, spec

_BOM = "\ufeff".encode()
_KIB = 1024


def _fill_to(data: bytes, offset: int) -> bytes:
    """`data` followed by two-column rows, so that the next byte stands at `offset`."""
    out = bytearray(data)
    while offset - len(out) > 40:
        out += b"f," + b"g" * 20 + b"\n"
    out += b"h," + b"i" * (offset - len(out) - 3) + b"\n"
    assert len(out) == offset
    return bytes(out)


# AT10


@pytest.mark.parametrize("block", [64, 64 * _KIB])
@pytest.mark.parametrize("boundary", [3, 5])
@pytest.mark.parametrize("offset", range(-5, 4))
def test_a_quoted_crlf_reads_whole_at_every_offset(block: int, boundary: int, offset: int) -> None:
    data = _fill_to(b"a,b\n", boundary * block + offset) + b'"\r\n",z\n' + b"y,y\n"
    got = rows(data, block_bytes=block)
    assert got[-2:] == [("\r\n", "z"), ("y", "y")]


@pytest.mark.parametrize("offset", [-3, -2, -1, 0])
def test_a_quoted_cell_across_two_boundaries(offset: int) -> None:
    cell = "x" * 100 + "\r\n" + "y" * 100
    data = _fill_to(b"a,b\n", 4 * 128 + offset) + f'"{cell}",z\ny,y\n'.encode()
    assert rows(data, block_bytes=128)[-2:] == [(cell, "z"), ("y", "y")]


# AT11

_B = 64 * _KIB


def _table_of(columns: int, cell: bytes, blocks: int = 200, block: int = _B) -> bytes:
    header = b",".join(b"c%d" % i for i in range(columns))
    row = b",".join([cell] * columns)
    return header + b"\n" + (row + b"\n") * (blocks * block // (len(row) + 1) + 1)


def _records_of(size: int, count: int) -> bytes:
    return b"a,b\n" + (b"x," + b"y" * (size - 3) + b"\n") * count


def _short_then_long(block: int = _B) -> bytes:
    short = b"a,b\n" + b"1,2\n" * 100_000
    return short + b"x," + b"y" * int(1.9 * block) + b"\n" + b"1,2\n" * 10


_SHAPES: dict[str, tuple[Any, int, int]] = {
    # (bytes, columns, Python bytes allowed per block)
    "empty cells": (lambda: _table_of(8, b""), 8, 6),
    "one character cells": (lambda: _table_of(8, b"1"), 8, 6),
    "200 character cells": (lambda: _table_of(8, b"z" * 200), 8, 6),
    "4096 columns": (lambda: _table_of(csv_text.MAX_COLUMNS, b""), csv_text.MAX_COLUMNS, 6),
    "records of 0.99 B": (lambda: _records_of(int(0.99 * _B), 200), 2, 6),
    "records of 1.99 B": (lambda: _records_of(int(1.99 * _B), 100), 2, 10),
    "short rows then 1.9 B": (_short_then_long, 2, 10),
}


def _measure(data: bytes, block: int = _B, batch_rows: int = 256) -> tuple[int, int, int]:
    """(Arrow peak of the pool, Python peak, largest batch) of one read, batches dropped."""
    pool = pa.proxy_memory_pool(pa.default_memory_pool())
    read = spec(block_bytes=block)
    largest = 0
    tracemalloc.start()
    try:
        for batch in csv_text.read_csv_text(
            opener(data), read, table="t", batch_rows=batch_rows, memory_pool=pool
        ):
            largest = max(largest, batch.get_total_buffer_size())
            del batch
        python_peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return pool.max_memory(), python_peak, largest


@pytest.mark.serial
@pytest.mark.parametrize("shape", sorted(_SHAPES))
def test_the_memory_bound(shape: str) -> None:
    assert csv_framer.iter_csv_records  # imported before tracemalloc starts
    build, columns, factor = _SHAPES[shape]
    data = build()
    arrow_peak, python_peak, largest = _measure(data)
    assert arrow_peak <= 16 * _B + 4096 * columns + 2 * largest, (arrow_peak, largest)
    assert python_peak <= factor * _B + 2 * 1024 * _KIB, python_peak / _B


_MIB = 1024 * _KIB
# At 64 KiB the fixed 2 MiB of the Python bound is 32 blocks, too loose to see a few held blocks.
# (bytes, batch_rows, Python blocks allowed, Arrow ceiling in blocks or None for the stated bound)
_AT_ONE_MIB: dict[str, tuple[Any, int, int, int | None]] = {
    "empty cells": (lambda: _table_of(8, b"", 40, _MIB), 256, 6, None),
    "records of 0.99 B": (lambda: _records_of(int(0.99 * _MIB), 40), 1, 6, 6),
    "records of 1.99 B": (lambda: _records_of(int(1.99 * _MIB), 20), 1, 10, 10),
    "short rows then 1.9 B": (lambda: _short_then_long(_MIB), 1, 10, None),
}


@pytest.mark.serial
@pytest.mark.parametrize("shape", sorted(_AT_ONE_MIB))
def test_the_memory_bound_at_one_mib(shape: str) -> None:
    build, batch_rows, factor, ceiling = _AT_ONE_MIB[shape]
    arrow_peak, python_peak, largest = _measure(build(), _MIB, batch_rows)
    assert python_peak <= factor * _MIB + 2 * _MIB, python_peak / _MIB
    assert arrow_peak <= 16 * _MIB + 4096 * 8 + 2 * largest, (arrow_peak, largest)
    # Under the stated bound on purpose: a long record needs a few blocks, so held ones show.
    if ceiling is not None:
        assert arrow_peak <= ceiling * _MIB, arrow_peak / _MIB


@pytest.mark.serial
def test_the_memory_bound_of_a_refused_record() -> None:
    data = b"a,b\n" + b"1,2\n" * 1000 + b"x," + b"y" * int(3.2 * _B) + b"\n"
    tracemalloc.start()
    try:
        with pytest.raises(CsvRecordExceedsMaxRowBytes):
            batches(data, batch_rows=256, block_bytes=_B)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak <= 10 * _B + 2 * 1024 * _KIB, peak / _B


# AT12


@pytest.mark.parametrize("offset", range(16))
def test_the_record_and_column_limits(offset: int) -> None:
    block = 256
    head = _fill_to(b"a,b\n", 4 * block + offset)
    exact = b"x," + b"y" * (block - 2) + b"\n"
    assert rows(head + exact + b"1,2\n", block_bytes=block)[-2:] == [
        ("x", "y" * (block - 2)),
        ("1", "2"),
    ]
    over = b"x," + b"y" * (3 * block - 1) + b"\n"
    assert len(over) - 1 == 3 * block + 1
    with pytest.raises(CsvRecordExceedsMaxRowBytes) as caught:
        batches(head + over, block_bytes=block)
    assert caught.value.detail == {"table": "t", "max_row_bytes": block}


@pytest.mark.parametrize("ending", [b"\n", b""])
def test_the_header_limit(ending: bytes) -> None:
    block = 256
    assert names(b"a" * block + ending, block_bytes=block) == ["a" * block]
    with pytest.raises(CsvRecordExceedsMaxRowBytes):
        batches(b"a" * (block + 1) + b"\n1\n", block_bytes=block)


def test_the_column_limit() -> None:
    limit = csv_text.MAX_COLUMNS
    assert limit == 4096
    wide = ",".join(["c"] * limit).encode() + b"\n"
    assert len(names(wide)) == limit
    wider = ",".join(["c"] * (limit + 1)).encode() + b"\n"
    for kw in ({}, {"column_names": ("c",) * (limit + 1)}):
        with pytest.raises(errors.PipelineValidationError) as caught:
            batches(wider, **kw)
        assert str(caught.value) == (
            "source_file.column_limit: source t has 4097 columns; at most 4096 can be read"
        )


# AT20

_PIECES = [b"a", b" ", b"\t", b",", b'"', b'""', b"\n", b"\r\n", _BOM, "é".encode(), b"NA"]
_WEIGHTS = [8, 2, 1, 5, 3, 2, 5, 2, 4, 1, 1]


def _loose(rng: random.Random) -> bytes:
    parts = rng.choices(_PIECES, _WEIGHTS, k=rng.randint(1, 40))
    if rng.random() < 0.2:
        parts.insert(rng.randrange(len(parts) + 1), b"q" * rng.randint(10, 70))
    return b"".join(parts)


def _rows_of_cells(rng: random.Random, delimiter: bytes) -> bytes:
    pool = [b"a", b"", b"NA", _BOM, _BOM + b"b", b'"x\ny"', _BOM + b'"x\ny"', b'"q""r"', b'5"']
    pool += [b"w" * 30, "é".encode(), b" "]
    width = rng.randint(1, 4)
    lines = [delimiter.join(rng.choices(pool, k=width)) for _ in range(rng.randint(1, 12))]
    end = rng.choice([b"\n", b"\r\n"])
    return (_BOM if rng.random() < 0.3 else b"") + end.join(lines) + rng.choice([end, b""])


def _outcome(data: bytes, **kw: Any) -> tuple[str, Any]:
    try:
        got = batches(data, **kw)
    except CsvRecordExceedsMaxRowBytes:
        return "too long", None
    except (errors.PipelineValidationError, CsvMalformed) as exc:
        return "refused", type(exc).__name__
    table = pa.Table.from_batches(got)
    return "read", (table.column_names, [c.to_pylist() for c in table.columns])


def _longest_record(data: bytes, delimiter: str) -> int:
    """The framer's longest record, the unterminated tail included."""
    data = data.removeprefix(_BOM)
    if data.startswith(_BOM):
        data = b"\n" + data  # or the framer takes it for a file BOM
    sizes = [0]
    try:
        for record in csv_framer.iter_csv_records(
            io.BytesIO(data), max_record_bytes=len(data) + 1, delimiter=delimiter
        ):
            sizes.append(len(record))
    except csv_framer.CsvUnterminatedQuote:
        sizes.append(len(data) - sum(sizes))
    return max(sizes)


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_a_piece_parsed_alone_equals_the_bytes_in_context(seed: int) -> None:
    rng = random.Random(seed)
    read_equal = 0
    for index in range(500):
        delimiter = rng.choice([",", "\t", "|"])
        if index % 2:
            data = _loose(rng).replace(b",", delimiter.encode())
        else:
            data = _rows_of_cells(rng, delimiter.encode())
        kw: dict[str, Any] = {"delimiter": delimiter}
        whole = _outcome(data, **kw)
        for block in (16, 23, 64):
            got = _outcome(data, block_bytes=block, **kw)
            if got[0] != "read" and whole[0] != "read":
                continue  # which defect is named may depend on the block size
            if got[0] == "too long" and _longest_record(data, delimiter) > block:
                continue
            assert got == whole, (seed, block, delimiter, data)
            read_equal += 1
    assert read_equal > 100


# AT21

_LED = {
    "quoted with a line break": _BOM + b'"Smith, J\nSuite 4",x\n',
    "quoted": _BOM + b'"Smith",x\n',
    "unquoted": _BOM + b"Smith,x\n",
}


def _same_as_one_piece(data: bytes, block: int, **kw: Any) -> list[tuple[str | None, ...]]:
    whole = rows(data, **kw)
    assert rows(data, block_bytes=block, **kw) == whole
    assert names(data, block_bytes=block, **kw) == names(data, **kw)
    return whole


def test_a_second_bom_at_the_start_is_data() -> None:
    assert names(_BOM + _BOM + b"a,b\n1,2\n") == ["\ufeffa", "b"]
    assert names(_BOM + _BOM + b"a,b\n1,2\n", block_bytes=8) == ["\ufeffa", "b"]


@pytest.mark.parametrize("boundary", [1, 2])
def test_two_concatenated_exports(boundary: int) -> None:
    block = 4 * _KIB
    # The file BOM is not counted by a read, so read boundaries fall at 3 + k * block.
    first = _BOM + _fill_to(b"a,b\n", boundary * block)
    data = first + _BOM + b'"Smith, J\nSuite 4",x\n1,2\n'
    assert data[len(_BOM) + boundary * block :].startswith(_BOM)
    got = _same_as_one_piece(data, block)
    assert got[-3:] == [('\ufeff"Smith', " J"), ('Suite 4"', "x"), ("1", "2")]


@pytest.mark.parametrize("kind", sorted(_LED))
@pytest.mark.parametrize(("block", "step"), [(64, 1), (64 * _KIB, 1)])
def test_a_bom_led_record_at_every_offset(kind: str, block: int, step: int) -> None:
    for boundary in (1, 2) if block > 64 else (3, 4):
        for offset in range(-12, 13, step):
            data = _fill_to(b"a,b\n", boundary * block + offset) + _LED[kind] + b"1,2\n"
            _same_as_one_piece(data, block)


def test_a_bom_led_second_line_of_the_header_pass() -> None:
    data = b"\n" + _BOM + b'"a",c\n1,2\n'
    _same_as_one_piece(data, 64)
    assert names(data, block_bytes=64) == ['\ufeff"a"', "c"]
    _same_as_one_piece(b"a,b\n" + _BOM + b'"x",y\n', 64)


def test_a_bom_led_quoted_record_that_needs_the_exact_cut() -> None:
    cell = "\n".join(["line"] * 20)
    row = f'5" x,"{cell}",z\n'
    data = _BOM + _BOM + b'"h,b,c\n' + row.encode() * 30
    got = _same_as_one_piece(data, 4 * _KIB)
    assert len(got) == 30


def test_a_bom_led_header_that_only_the_exact_cut_ends() -> None:
    # The header pass ends inside the first row, where every line feed has the header's quote
    # parity, so no proposed cut verifies.
    cell = "\n".join(["line"] * 200)
    row = f'5" x,"{cell}",z\n'.encode()
    data = _BOM + _BOM + b'"h,b,c\n' + row + b"1,2,3\n"
    assert len(_same_as_one_piece(data, len(row))) == 2


# AT22


def _stray_quote_rows(delimiter: str, every: bool, size: int) -> tuple[bytes, int]:
    rng = random.Random(4)
    out = [delimiter.join(["id", "size", "text"]) + "\n"]
    length = 0
    count = 0
    while length < size:
        cell = "\n".join(["some words here"] * rng.randint(14, 40))
        item = '5" nail' if every or rng.random() < 0.3 else "nail"
        line = delimiter.join([str(count), item, f'"{cell}"']) + "\n"
        out.append(line)
        length += len(line)
        count += 1
    return "".join(out).encode(), count


@pytest.mark.parametrize(
    ("delimiter", "every", "block"),
    [
        (",", True, 64 * _KIB),
        (",", False, 64 * _KIB),
        (",", True, 1024 * _KIB),
        (",", False, 1024 * _KIB),
        ("\t", True, 64 * _KIB),
        ("|", True, 64 * _KIB),
    ],
)
def test_short_records_are_never_refused_as_too_long(
    delimiter: str, every: bool, block: int
) -> None:
    data, count = _stray_quote_rows(delimiter, every, 2 * block + block // 2)
    got = _same_as_one_piece(data, block, delimiter=delimiter)
    assert len(got) == count
