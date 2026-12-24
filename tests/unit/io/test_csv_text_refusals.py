"""Acceptance tests of `io.csv_text`: what a file is refused for, and what the refusal holds."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from typing import Any

import pytest

from decoy_engine import errors
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.io import csv_framer, csv_text
from decoy_engine.io.bounded_reader import CsvMalformed, CsvRecordExceedsMaxRowBytes

from ._csv_text_support import MARK_LINE, batches, rows, spec

_COUNT = "source_file.column_count_mismatch"
_NUL = "source_file.nul_byte"
_LONE_CR = "source_file.lone_cr"


def refusal(data: bytes, **kw: Any) -> Any:
    with pytest.raises((errors.PipelineValidationError, CsvMalformed)) as caught:
        batches(data, **kw)
    return caught.value


def malformed(data: bytes, **kw: Any) -> str:
    got = refusal(data, **kw)
    assert isinstance(got, CsvMalformed), got
    return got.detail["cause"]


# AT7


@pytest.mark.parametrize(
    ("data", "row", "actual", "expected"),
    [
        (b"a,b,c\n1,2,3\n1,2\n1,2,3\n", 3, 2, 3),
        (b"a,b,c\n1,2,3,4\n", 2, 4, 3),
        (b"a,b\n1,2\n  \n3,4\n", 3, 1, 2),
        (f"a,b\n1,2\n{MARK_LINE}\n3,4\n".encode(), 3, 1, 2),
        (b'a,b\n"x\ny",2\n\n1\n', 3, 1, 2),
    ],
)
def test_a_wrong_field_count_is_refused_by_row(
    data: bytes, row: int, actual: int, expected: int
) -> None:
    got = refusal(data)
    assert got.code == _COUNT
    assert str(got) == (
        f"{_COUNT}: source t row {row} has {actual} fields but the header declares {expected}"
    )


@pytest.mark.parametrize("bad_at", [0, 90])
def test_the_row_number_is_counted_over_the_whole_file(bad_at: int) -> None:
    lines = [b"%d,%d\n" % (i, i) for i in range(120)]
    lines[bad_at] = b"7,7,7\n"
    data = b"a,b\n" + b"".join(lines)
    got = refusal(data, block_bytes=64)
    assert f"row {bad_at + 2} has 3 fields but the header declares 2" in str(got)


def test_a_headerless_wrong_count_names_column_names() -> None:
    got = refusal(b"1,2\n3\n", column_names=("x", "y"))
    assert str(got) == (f"{_COUNT}: source t row 2 has 1 fields but column_names declares 2")


# AT8


@pytest.mark.parametrize(
    "data",
    [
        b'a,b\n1,2\n3,"open\nstill open',
        b'a,b\n1,"',
        b'a,b\n1,"x""',
        b'a,b\n1,"x""\n',
        b'a\n"open\n',
        f'a\n{MARK_LINE}\n"open\n'.encode(),
        b'a,"b\n1,2\n',
        # A marker-shaped line in a wide file, then a quote that swallows the real marker: only
        # the last record of a piece can be the marker.
        f'a,b\n1,2\n{MARK_LINE}\n3,"open\n'.encode(),
    ],
)
def test_input_that_ends_inside_a_quote_is_refused(data: bytes) -> None:
    assert malformed(data) == "unterminated_quote"
    assert malformed(data, block_bytes=64) == "unterminated_quote"


def test_a_one_column_cell_equal_to_the_marker_is_kept() -> None:
    data = f"a\nx\n{MARK_LINE}\n".encode()
    assert rows(data) == [("x",), (MARK_LINE,)]
    assert rows(data, block_bytes=8) == [("x",), (MARK_LINE,)]


@pytest.mark.parametrize(
    ("data", "unterminated"),
    [
        (b'a,b\n1,2\n3,"open\nstill open', True),
        (b'a,b\n1,"x""\n', True),
        (b'a\n"open\n', True),
        (b'a,b\n1,"x\ny"\n', False),
        (b'a,b\n1,"x""y"\n5" x,2\n', False),
    ],
)
def test_the_framer_agrees(data: bytes, unterminated: bool) -> None:
    def frame() -> list[bytes]:
        return list(csv_framer.iter_csv_records(io.BytesIO(data), max_record_bytes=1 << 20))

    if unterminated:
        with pytest.raises(csv_framer.CsvUnterminatedQuote):
            frame()
        assert malformed(data) == "unterminated_quote"
    else:
        frame()
        batches(data)


# AT9


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"a,b\n1,\x002\n", _NUL),
        (b"a\x00,b\n1,2\n", _NUL),
        (b"a,b\n1,x\ry\n", _LONE_CR),
        (b"a,b\n1,2\r", _LONE_CR),
        (b"a,b\n1,2\r\r\n", _LONE_CR),
        (b'a,b\n1,"x\ry"\n', _LONE_CR),
    ],
)
def test_nul_and_lone_cr_are_refused(data: bytes, code: str) -> None:
    assert refusal(data).code == code


def test_a_lone_cr_between_two_reads_is_refused() -> None:
    # One column, so that nothing but the scan could refuse the split record.
    head = b"a\n" + b"x\n" * 100
    cut = 4 * 64
    data = head + b"y" * (cut - len(head) - 1) + b"\r" + b"z\n"
    assert data.index(b"\r") == cut - 1
    assert refusal(data, block_bytes=64).code == _LONE_CR


def test_a_crlf_split_between_two_reads_is_read() -> None:
    head = b"a\n" + b"x\n" * 100
    cut = 4 * 64
    data = head + b"y" * (cut - len(head) - 1) + b"\r\n" + b"z\n"
    assert rows(data, block_bytes=64)[-2:] == [("y" * (cut - len(head) - 1),), ("z",)]
    assert rows(b'a,b\n"x\r\ny",2\r\n') == [("x\r\ny", "2")]


# AT15


@pytest.mark.parametrize(
    "data",
    [
        b"  \na\n1\n",
        b"a\n1\n \t \n2\n",
        b"a\r\n1\r\n\t\r\n2\r\n",
        b"a\n1\n  \n",
        b"a\n1\n  ",
        b"a\n1\n  \r\n",
        b"\xef\xbb\xbf \na\n1\n",
        b'a\n"x\n  \ny"\n',
    ],
)
def test_one_column_whitespace_lines(data: bytes) -> None:
    assert malformed(data) == "whitespace_line"


@pytest.mark.parametrize("offset", range(-6, 6))
def test_a_whitespace_line_split_across_reads(offset: int) -> None:
    head = b"a\n" + b"x\n" * 100
    start = 4 * 64 + offset
    data = head + b"y" * (start - len(head) - 1) + b"\n" + b"\t\r\n" + b"z\n"
    assert data.index(b"\t\r\n") == start
    assert malformed(data, block_bytes=64) == "whitespace_line"
    spaces = head + b"y" * (start - len(head) - 1) + b"\n" + b"      \n" + b"z\n"
    assert malformed(spaces, block_bytes=64) == "whitespace_line"


def test_a_line_of_the_delimiter_is_a_field_count_matter() -> None:
    assert refusal(b"a\n1\n\t\n", delimiter="\t").code == _COUNT
    assert malformed(b"a\n1\n \n", delimiter="\t") == "whitespace_line"
    assert refusal(b"a\n1\n \n", delimiter=" ").code == _COUNT


def test_lines_that_are_not_blank_to_a_csv_parser_are_cells() -> None:
    data = 'a\n"  "\n\x0c\n\x0b\n\xa0\n x\nx \n'.encode()
    assert [r[0] for r in rows(data)] == ["  ", "\x0c", "\x0b", "\xa0", " x", "x "]
    assert refusal(b"a,b\n1,2\n  \n").code == _COUNT


# AT23


def _two_opens(first: bytes, second: bytes) -> Callable[[], MemoryHandle]:
    seen: list[int] = []

    def open_handle() -> MemoryHandle:
        seen.append(1)
        return MemoryHandle(first if len(seen) == 1 else second, "source.path")

    return open_handle


def _read_two(first: bytes, second: bytes, **kw: Any) -> list[Any]:
    reader = csv_text.read_csv_text(_two_opens(first, second), spec(**kw), table="t", batch_rows=10)
    return list(reader)


@pytest.mark.parametrize(
    "second", [b"a,c\n1,2\n", b"b,a\n1,2\n", b"", b"\n\n", b"a,\n1,2\n", b"a,NA\n1,2\n"]
)
def test_the_data_pass_checks_the_header(second: bytes) -> None:
    with pytest.raises(CsvMalformed) as caught:
        _read_two(b"a,b\n1,2\n", second)
    assert caught.value.detail == {"table": "t", "cause": "header_changed"}


def test_the_data_pass_checks_the_header_of_a_projected_read() -> None:
    with pytest.raises(CsvMalformed) as caught:
        _read_two(b"a,b\n1,2\n", b"a,c\n1,2\n", columns=("b",))
    assert caught.value.detail == {"table": "t", "cause": "header_changed"}


def test_the_same_header_with_other_rows_is_read() -> None:
    got = _read_two(b"a,b\n1,2\n", b"a,b\n7,8\n9,0\n")
    assert [b.to_pylist() for b in got] == [[{"a": "7", "b": "8"}, {"a": "9", "b": "0"}]]
    null_name = b"NA,b\n1,2\n"
    assert _read_two(null_name, null_name)[0].num_rows == 1
    with pytest.raises(CsvMalformed):
        _read_two(null_name, b"x,b\n1,2\n")


# AT13

_CANARY = "123-45-6789"
_HEADER_CANARY = "secretheader"


def _zip_of_two() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(f"{_HEADER_CANARY}.csv", _CANARY)
        archive.writestr("b.csv", _CANARY)
    return out.getvalue()


def _lines(*lines: str) -> bytes:
    return "".join(f"{line}\n" for line in lines).encode()


_REFUSALS: dict[str, Callable[[], object]] = {
    "short": lambda: batches(_lines(f"{_HEADER_CANARY},b", _CANARY)),
    "long": lambda: batches(_lines(f"{_HEADER_CANARY},b", f"{_CANARY},{_CANARY},x")),
    "no data rows": lambda: batches(b"", column_names=(_HEADER_CANARY,)),
    "nul": lambda: batches(_lines(f"{_HEADER_CANARY}", f"{_CANARY}\x00")),
    "lone cr": lambda: batches(_lines(f"{_HEADER_CANARY}", f"{_CANARY}\r{_CANARY}")),
    "unterminated": lambda: batches(_lines(f"{_HEADER_CANARY},b", f'{_CANARY},"{_CANARY}')),
    "no record": lambda: batches(b"\n"),
    "archive": lambda: batches(_zip_of_two(), codec="zip"),
    "whitespace": lambda: batches(_lines(_HEADER_CANARY, _CANARY, "  ")),
    "collision": lambda: batches(_lines(f"{_HEADER_CANARY},{_HEADER_CANARY},{_HEADER_CANARY}.1")),
    "header changed": lambda: _read_two(
        _lines(_HEADER_CANARY, _CANARY), _lines(_CANARY, _HEADER_CANARY)
    ),
    "record limit": lambda: batches(_lines(f"{_HEADER_CANARY}", _CANARY * 30), block_bytes=64),
    "header limit": lambda: batches(_lines(_HEADER_CANARY * 30), block_bytes=64),
    "columns": lambda: batches(_lines(",".join([_HEADER_CANARY] * (csv_text.MAX_COLUMNS + 1)))),
}


def assert_value_free(exc: BaseException) -> None:
    held = [str(exc), repr(exc), repr(exc.args), repr(getattr(exc, "detail", None))]
    for text in held:
        assert _CANARY not in text and _HEADER_CANARY not in text, text
    assert exc.__cause__ is None and exc.__context__ is None


@pytest.mark.parametrize("case", sorted(_REFUSALS))
def test_no_refusal_holds_a_value_or_a_cause(case: str) -> None:
    with pytest.raises(
        (errors.PipelineValidationError, CsvMalformed, CsvRecordExceedsMaxRowBytes)
    ) as caught:
        _REFUSALS[case]()
    assert_value_free(caught.value)


def test_a_library_parse_error_is_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    import pyarrow as pa

    from decoy_engine.fileaccess.adapters import arrow as arrow_adapter

    def fail(*args: Any, **kwargs: Any) -> None:
        raise pa.ArrowInvalid(f"row holds {_CANARY}")

    monkeypatch.setattr(arrow_adapter.pacsv, "read_csv", fail)
    with pytest.raises(CsvMalformed) as caught:
        batches(_lines(_HEADER_CANARY, _CANARY))
    assert caught.value.detail == {"table": "t", "cause": "parse_error"}
    assert_value_free(caught.value)
