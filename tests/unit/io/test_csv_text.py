"""Acceptance tests of `io.csv_text`: what a file reads as."""

from __future__ import annotations

import io
import random

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.io import csv_text
from decoy_engine.io.bounded_reader import PANDAS_DEFAULT_NA_VALUES, CsvMalformed

from ._csv_text_support import batches, names, opener, rows, spec, table


def test_every_column_is_text_whatever_the_cells_hold() -> None:
    data = b"i,d,day,flag,zip\n1,1.50,2020-01-02,true,00501\n-2,3e10,2021-12-31,False,007\n"
    got = table(data)
    assert all(f.type == pa.string() for f in got.schema)
    assert rows(data) == [
        ("1", "1.50", "2020-01-02", "true", "00501"),
        ("-2", "3e10", "2021-12-31", "False", "007"),
    ]
    assert all(f.type == pa.string() for b in batches(data, batch_rows=1) for f in b.schema)
    # Headerless, so that no header row in the parsed piece already makes every column text.
    body = data.split(b"\n", 1)[1]
    assert rows(body, column_names=("i", "d", "day", "flag", "zip")) == rows(data)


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


def test_projection_is_by_position() -> None:
    data = b"a,b,c\n1,2,3\n"
    assert names(data, columns=("c", "a")) == ["c", "a"]
    assert rows(data, columns=("c", "a")) == [("3", "1")]
    assert rows(b"a,a,b\n1,2,3\n", columns=("a.1", "b")) == [("2", "3")]
    assert names(b"a,a,b\n1,2,3\n", columns=("a.1", "b")) == ["a.1", "b"]
    blank = b",,\n1,2,3\n"
    assert rows(blank, columns=("Unnamed: 2", "Unnamed: 0")) == [("3", "1")]
    assert names(blank, columns=("Unnamed: 2", "Unnamed: 0")) == ["Unnamed: 2", "Unnamed: 0"]
    headerless = b"1,2,3\n"
    got = rows(headerless, column_names=("x", "y", "z"), columns=("z",))
    assert got == [("3",)]


def test_a_projection_without_rows_keeps_its_columns() -> None:
    got = batches(b"a,b,c\n", columns=("c", "a"))
    assert [b.num_rows for b in got] == [0]
    assert got[0].schema.names == ["c", "a"]


@pytest.mark.parametrize("columns", [("secret_name",), ("secret_name", "secret_name"), ()])
def test_a_bad_projection_is_a_value_error_that_quotes_no_name(columns: tuple[str, ...]) -> None:
    with pytest.raises(ValueError) as caught:
        batches(b"a,b\n1,2\n", columns=columns)
    assert "secret_name" not in str(caught.value)


@pytest.mark.parametrize(
    "kw",
    [
        {"batch_rows": 0},
        {"columns": ()},
        {"columns": ("a", "a")},
        {"column_names": ("a", "b"), "columns": ("z",)},
    ],
)
def test_arguments_that_are_wrong_by_themselves_are_refused_at_the_call(kw: dict) -> None:
    opened: list[int] = []

    def open_handle() -> MemoryHandle:
        opened.append(1)
        return opener(b"a,b\n1,2\n")()

    batch_rows = kw.pop("batch_rows", 10)
    with pytest.raises(ValueError):
        csv_text.read_csv_text(open_handle, spec(**kw), table="t", batch_rows=batch_rows)
    assert not opened


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("a,,c", ["a", "Unnamed: 1", "c"]),
        (",,", ["Unnamed: 0", "Unnamed: 1", "Unnamed: 2"]),
        ("a,a,a", ["a", "a.1", "a.2"]),
        ("a,b,a,b", ["a", "b", "a.1", "b.1"]),
        ("a.1,a", ["a.1", "a"]),
        ('NA,"x\ny",1', ["NA", "x\ny", "1"]),
    ],
)
def test_header_names_follow_the_written_rule(header: str, expected: list[str]) -> None:
    data = f"{header}\n".encode()
    assert names(data) == expected
    assert list(csv_text.read_csv_names(opener(data), spec(), table="t")) == expected


@pytest.mark.parametrize("header", ["a,a,a.1", "a.1,a,a", "Unnamed: 1,,x,y", ",Unnamed: 0,x,y"])
def test_a_made_name_that_collides_is_refused(header: str) -> None:
    with pytest.raises(CsvMalformed) as caught:
        batches(f"{header}\n1,2,3,4\n".encode())
    assert caught.value.detail == {"table": "t", "cause": "header_collision"}


def test_read_names_returns_given_names() -> None:
    read = spec(column_names=("x", "y"))
    assert list(csv_text.read_csv_names(opener(b""), read, table="t")) == ["x", "y"]


def test_header_rule_agrees_with_pandas_where_it_answers() -> None:
    pool = ["", "a", "a.1", "b", "Unnamed: 0", "Unnamed: 1", "a.2", "1", "x y", "a"]
    rng = random.Random(20261224)
    answered = 0
    for _ in range(3000):
        header = [rng.choice(pool) for _ in range(rng.randint(2, 6))]
        data = (",".join(header) + "\n").encode()
        try:
            got = list(csv_text.read_csv_names(opener(data), spec(), table="t"))
        except CsvMalformed:
            continue
        answered += 1
        assert got == [str(c) for c in pd.read_csv(io.BytesIO(data), dtype=str).columns], header
    assert answered > 1500
