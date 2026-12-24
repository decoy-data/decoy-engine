"""Acceptance tests of `io.csv_text`: what a file reads as."""

from __future__ import annotations

import pyarrow as pa
import pytest

from decoy_engine.io import csv_text
from decoy_engine.io.bounded_reader import PANDAS_DEFAULT_NA_VALUES, CsvMalformed

from ._csv_text_support import batches, names, rows, table


def test_every_column_is_text_whatever_the_cells_hold() -> None:
    data = b"i,d,day,flag,zip\n1,1.50,2020-01-02,true,00501\n-2,3e10,2021-12-31,False,007\n"
    got = table(data)
    assert all(f.type == pa.string() for f in got.schema)
    assert rows(data) == [
        ("1", "1.50", "2020-01-02", "true", "00501"),
        ("-2", "3e10", "2021-12-31", "False", "007"),
    ]
    assert all(f.type == pa.string() for b in batches(data, batch_rows=1) for f in b.schema)


def test_null_spellings_are_the_ones_passed() -> None:
    spellings = list(PANDAS_DEFAULT_NA_VALUES)
    near = [" NA", "NA ", "Na", "nul", "NONE", "-"]
    cells = spellings + [f'"{s}"' for s in spellings] + near
    # Two columns, so that an empty cell is not a blank line.
    data = ("a,b\n" + "".join(f"{c},x\n" for c in cells)).encode()
    got = [r[0] for r in rows(data)]
    assert got == [None] * (2 * len(spellings)) + near
    kept = [r[0] for r in rows(data, null_values=())]
    assert kept == spellings + spellings + near


@pytest.mark.parametrize("batch_rows", [1, 2, 3, 65_536])
def test_batches_hold_exactly_batch_rows(batch_rows: int) -> None:
    data = b"a,b\n" + b"".join(b"%d,some cell text\n" % i for i in range(200))
    got = batches(data, batch_rows=batch_rows, block_bytes=64)
    sizes = [b.num_rows for b in got]
    full, rest = divmod(200, batch_rows)
    assert sizes == [batch_rows] * full + ([rest] if rest else [])
    assert pa.Table.from_batches(got) == table(data)


@pytest.mark.parametrize("delimiter", ["\t", "|", ";", " ", "q"])
def test_the_declared_dialect_is_applied(delimiter: str) -> None:
    d = delimiter
    data = f'first{d}second\r\nx,1{d}"a{d}b ""c"""\r\n"line1\nline2"{d}y\r\n'.encode()
    assert names(data, delimiter=d) == ["first", "second"]
    assert rows(data, delimiter=d) == [("x,1", f'a{d}b "c"'), ("line1\nline2", "y")]


def test_headerless_names_and_a_bom() -> None:
    data = b"\xef\xbb\xbf1,2\r\n3,4\r\n"
    assert names(data, column_names=("x", "y")) == ["x", "y"]
    assert rows(data, column_names=("x", "y")) == [("1", "2"), ("3", "4")]
    assert names(b"\xef\xbb\xbfa,b\n1,2\n") == ["a", "b"]
    assert names(b'\xef\xbb\xbf"a",b\n1,2\n') == ["a", "b"]


@pytest.mark.parametrize("delimiter", ['"', "é", ",,", "", "\n", "\r", "\x1e"])
def test_a_delimiter_outside_the_domain_is_refused(delimiter: str) -> None:
    with pytest.raises(ValueError):
        csv_text.CsvTextRead(delimiter=delimiter, column_names=None, null_values=())


def test_read_sizes_below_their_floor_are_refused() -> None:
    with pytest.raises(ValueError):
        csv_text.CsvTextRead(delimiter=",", column_names=None, null_values=(), block_bytes=0)
    with pytest.raises(ValueError):
        batches(b"a\n1\n", batch_rows=0)


@pytest.mark.parametrize("data", [b"", b"\n\n", b"\r\n", b"\xef\xbb\xbf", b"\xef\xbb\xbf\n"])
def test_empty_files_are_refused(data: bytes) -> None:
    with pytest.raises(CsvMalformed) as caught:
        batches(data)
    assert caught.value.detail == {"table": "t", "cause": "no_record"}


@pytest.mark.parametrize("data", [b"a,b\n", b"a,b", b"a\n", b"a", b"a,b\r\n\r\n\r\n"])
def test_header_only_files_give_one_empty_batch(data: bytes) -> None:
    got = batches(data)
    assert [b.num_rows for b in got] == [0]
    assert all(f.type == pa.string() for f in got[0].schema)
    assert got[0].schema.names == data.decode().strip().split(",")


def test_a_headerless_file_with_no_data_row_is_refused() -> None:
    from decoy_engine.errors import PipelineValidationError

    for data in (b"", b"\n\n"):
        with pytest.raises(PipelineValidationError) as caught:
            batches(data, column_names=("a", "b"))
        assert caught.value.code == "source_file.column_count_mismatch"
        assert str(caught.value) == (
            "source_file.column_count_mismatch: source t has no data rows to read against "
            "its 2 declared column_names"
        )


def test_blank_lines_before_a_long_header_are_read_past() -> None:
    header = "h" * (1 << 17)
    data = f"\n{header},b\n1,2\n".encode()
    assert names(data) == [header, "b"]
    assert rows(data) == [("1", "2")]


def test_blank_lines_longer_than_a_block_are_not_a_record_limit() -> None:
    data = b"\n" * 500 + b"a,b\n1,2\n"
    assert names(data, block_bytes=64) == ["a", "b"]
    assert rows(data, block_bytes=64) == [("1", "2")]
