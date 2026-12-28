"""A CSV value is read under the header name at its position, or the file is refused.

A record with more fields than the header has no safe reading. Every reader refuses it, with the
table, the record, the line and both counts, and with no cell.
"""

from __future__ import annotations

import csv
import gzip
import io
import random
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import CsvDialect, PipelineValidationError, read_csv_source
from decoy_engine.io.bounded_reader import BoundedReadError, ChunkBudget, iter_csv_chunks
from decoy_engine.io.csv_widths import RecordWidths
from decoy_engine.profile import _cloud_readers as cloud
from decoy_engine.profile import read_csv_bytes
from decoy_engine.profile._csv_reader import _record_reader
from decoy_engine.profile._lazy_csv import CsvLazySource
from decoy_engine.profile._readers import CsvFileSource, build_profile_source

SSN = "078291952"
CODE = "source_file.column_count_mismatch"
HEADER = CsvDialect()


def _rows(count: int, wide: Callable[[int], bool] = lambda i: False, extra: str = ",x") -> str:
    lines = (f"r{i},{SSN}{extra if wide(i) else ''}\n" for i in range(count))
    return "id,ssn\n" + "".join(lines)


def _served(data: bytes, seen: list[int] | None = None) -> Callable[[int, int], bytes]:
    def fetch(start: int, end: int) -> bytes:
        if seen is not None:
            seen.append(end + 1)
        return data[start : end + 1]

    return fetch


def _cloud_frame(path: Path) -> Any:
    data = path.read_bytes()
    return cloud._typed_csv_frame(len(data), lambda a, b: data[a : b + 1], "S3", None)


def _cloud_rows(path: Path, rows: int = 10) -> Any:
    data = path.read_bytes()
    return cloud._csv_rows_from_ranges(len(data), lambda a, b: data[a : b + 1], rows, "S3")


def _cloud_schema(path: Path) -> Any:
    data = path.read_bytes()
    schema = cloud._csv_schema_from_window(data, len(data), None, "S3")
    return schema.empty_table()


def _text(path: Path, **options: Any) -> Any:
    return read_csv_source(path, HEADER, table="people", dtype=str, **options)


def _lazy(path: Path) -> CsvLazySource:
    return CsvLazySource(path, dialect=HEADER, table="people")


def _facts(path: Path) -> Any:
    return _lazy(path).footer_facts().schema.empty_table()


READERS: dict[str, Callable[[Path], Any]] = {
    "typed": lambda p: read_csv_source(p, HEADER, table="people"),
    "text": _text,
    "first rows": lambda p: _text(p, nrows=9),
    "chunks": lambda p: pd.concat(_text(p, chunksize=2)),
    "typed chunks": lambda p: pd.concat(read_csv_source(p, HEADER, table="people", chunksize=2)),
    "columns": lambda p: _text(p, columns=["ssn", "id"]),
    "chunks of columns": lambda p: pd.concat(_text(p, columns=["ssn", "id"], chunksize=2)),
    "bytes": lambda p: read_csv_bytes(p.read_bytes(), table="people"),
    "file source": lambda p: CsvFileSource(p).to_frame(),
    "file source sample": lambda p: CsvFileSource(p).sample_frame(9),
    "exact text": lambda p: CsvFileSource(p, lexeme_columns=("ssn",)).to_frame(),
    "lazy facts": _facts,
    "lazy batches": lambda p: pa.Table.from_batches(_lazy(p).iter_batches(2)),
    "lazy columns": lambda p: pa.Table.from_batches(_lazy(p).iter_batches(2, columns=["ssn"])),
    "lazy table": lambda p: _lazy(p).to_table(),
    "cloud frame": _cloud_frame,
    "cloud rows": _cloud_rows,
    "cloud schema": _cloud_schema,
}
WIDE = {
    "every record": _rows(9, lambda i: True),
    "every record by two": _rows(9, lambda i: True, ",x,y"),
    "the first record": _rows(9, lambda i: i == 0),
    "the third record": _rows(9, lambda i: i == 2),
    "the last record": _rows(9, lambda i: i == 8),
    "the last record without a line end": _rows(9, lambda i: i == 8)[:-1],
    "a delimiter at every end": _rows(9, lambda i: True, ","),
    "a delimiter at one end": _rows(9, lambda i: i == 4, ","),
    "quoted extra field": _rows(9, lambda i: i == 4, ',"a,b"'),
}


@pytest.mark.parametrize("read", READERS.values(), ids=READERS)
@pytest.mark.parametrize("text", WIDE.values(), ids=WIDE)
def test_a_wide_record_is_refused_by_every_reader(
    tmp_path: Path, text: str, read: Callable[[Path], Any]
) -> None:
    path = tmp_path / "t.csv"
    path.write_text(text)
    with pytest.raises(PipelineValidationError) as info:
        read(path)
    error = info.value
    assert error.code == CODE
    assert error.__cause__ is None
    assert error.__context__ is None
    for secret in (SSN, "r0", str(tmp_path), "ssn", "t.csv"):
        assert secret not in str(error)


@pytest.mark.parametrize("name", ["r0", '"r0"', '"r,0"'])
def test_a_blank_line_is_a_line_but_no_record(tmp_path: Path, name: str) -> None:
    path = tmp_path / "t.csv"
    path.write_text(f"id,ssn\n{name},{SSN}\n\n \t\nr1,{SSN},x\n")
    with pytest.raises(PipelineValidationError, match=r"record 2 \(line 5\)"):
        _text(path)


@pytest.mark.parametrize("quote", ["", '"'])
@pytest.mark.parametrize("rows", [0, 1, 4])
def test_a_read_of_the_first_rows_is_checked_for_those_rows(
    tmp_path: Path, rows: int, quote: str
) -> None:
    path = tmp_path / "t.csv"
    path.write_text(_rows(9, lambda i: i >= 4).replace(SSN, f"{quote}{SSN}{quote}"))
    assert _text(path, nrows=rows)["ssn"].tolist() == [SSN] * rows
    assert _cloud_rows(path, rows)["ssn"].astype(str).tolist() == [SSN[1:]] * rows
    for read in (lambda: _text(path, nrows=5), lambda: _cloud_rows(path, 5)):
        with pytest.raises(PipelineValidationError, match=r"record 5 \(line 6\)"):
            read()


def test_the_refusal_says_where_and_how_to_repair(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text(f'\nid,ssn\n"r\n0",{SSN}\n\n  \nr1,{SSN}\nr2,{SSN},x\n')
    with pytest.raises(PipelineValidationError) as info:
        _text(path)
    assert str(info.value) == (
        f"{CODE}: source people record 3 (line 8) has 3 fields but the header has 2; "
        "remove the extra fields or a delimiter at the end of the record, "
        "or name every field in the header"
    )


@pytest.mark.parametrize("where", [0, 1, 65_536, 131_072, 262_144, 299_999])
@pytest.mark.parametrize("quote", ["", '"'])
def test_a_wide_record_is_found_at_the_edges_of_a_block(
    tmp_path: Path, where: int, quote: str
) -> None:
    path = tmp_path / "t.csv"
    rows = (f"{quote}r{i}{quote},{SSN}{',x' * (i == where)}\n" for i in range(300_000))
    path.write_text("id,ssn\n" + "".join(rows))
    reads: list[Callable[[], Any]] = [
        lambda: _text(path),
        lambda: read_csv_source(path, HEADER, table="people"),
        lambda: _text(path, columns=["id"]),
        lambda: list(_text(path, chunksize=65_536)),
        lambda: _lazy(path).footer_facts(),
    ]
    for read in reads:
        with pytest.raises(
            PipelineValidationError, match=rf"record {where + 1} \(line {where + 2}"
        ):
            read()


def test_no_chunk_holds_a_row_past_the_wide_record(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text(_rows(200_000, lambda i: i == 150_000))
    seen = 0
    with pytest.raises(PipelineValidationError):
        for chunk in _text(path, chunksize=10_000):
            assert chunk["ssn"].eq(SSN).all()
            seen += len(chunk)
    assert seen <= 150_000


def test_a_quoted_name_with_a_delimiter_after_the_mark_is_one_field(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text(f'\ufeff"id, or name",ssn\nr0,{SSN},x\n', encoding="utf-8")
    with pytest.raises(PipelineValidationError, match="has 3 fields but the header has 2"):
        _text(path)


def test_a_compressed_file_and_another_delimiter_are_checked(tmp_path: Path) -> None:
    path = tmp_path / "t.csv.gz"
    path.write_bytes(gzip.compress(_rows(9, lambda i: i == 5).encode()))
    with pytest.raises(PipelineValidationError, match="record 6 "):
        _text(path)
    for delimiter in (";", "\t", "|", " ", "§", "x"):
        plain = tmp_path / "d.csv"
        plain.write_text("id,n\n1,2\n1,2,3\n".replace(",", delimiter), encoding="utf-8")
        with pytest.raises(PipelineValidationError, match="record 2 "):
            read_csv_source(plain, CsvDialect(delimiter=delimiter), table="people")


VALID = {
    "plain": (_rows(3), [("r0", SSN), ("r1", SSN), ("r2", SSN)]),
    "no last line end": (_rows(2)[:-1], [("r0", SSN), ("r1", SSN)]),
    "crlf": (_rows(2).replace("\n", "\r\n"), [("r0", SSN), ("r1", SSN)]),
    "byte order mark": ("\ufeff" + _rows(1), [("r0", SSN)]),
    "quoted name after the mark": (f'\ufeff"id",ssn\nr0,{SSN}\n', [("r0", SSN)]),
    "a short record": (f"id,ssn\nr0\nr1,{SSN}\n", [("r0", None), ("r1", SSN)]),
    "an empty line": (f"id,ssn\nr0,{SSN}\n\nr1,{SSN}\n", [("r0", SSN), ("r1", SSN)]),
    "empty lines at the end": (_rows(1) + "\n\n", [("r0", SSN)]),
    "quoted delimiters": (f'id,ssn\n"a,b,c",{SSN}\n', [("a,b,c", SSN)]),
    "a quoted line end": (f'id,ssn\n"a\nb,c\n,",{SSN}\n', [("a\nb,c\n,", SSN)]),
    "a quote inside a field": (
        f'id,ssn\n5" x,{SSN}\n"a""b,",{SSN}\n',
        [('5" x', SSN), ('a"b,', SSN)],
    ),
}


@pytest.mark.parametrize(("text", "rows"), VALID.values(), ids=VALID)
def test_a_valid_file_is_read_as_before(
    tmp_path: Path, text: str, rows: list[tuple[str, str | None]]
) -> None:
    path = tmp_path / "t.csv"
    path.write_text(text, encoding="utf-8", newline="")
    frames = [_text(path), pd.concat(_text(path, chunksize=1)), _lazy(path).to_table().to_pandas()]
    for frame in frames:
        assert isinstance(frame.index, pd.RangeIndex) or frame.index.tolist() == list(
            range(len(rows))
        )
        found = frame.astype(object).where(frame.notna(), None)
        assert list(zip(found["id"], found["ssn"], strict=True)) == rows


@pytest.mark.parametrize("record_end", [",", ""])
def test_a_delimiter_at_the_end_of_the_header_too_is_one_unnamed_column(
    tmp_path: Path, record_end: str
) -> None:
    path = tmp_path / "t.csv"
    path.write_text(f"id,ssn,\nr0,{SSN}{record_end}\n")
    frame = _text(path)
    assert frame[["id", "ssn"]].iloc[0].tolist() == ["r0", SSN]
    assert frame.columns.tolist() == ["id", "ssn", "Unnamed: 2"]
    assert frame["Unnamed: 2"].isna().all()


def test_the_arrow_chunk_reader_refuses_too(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    budget = ChunkBudget(chunk_budget_bytes=1 << 20, max_chunk_rows=100, max_row_bytes=1 << 16)
    for text in WIDE.values():
        path.write_text(text)
        with pytest.raises(BoundedReadError, match="csv_malformed") as info:
            list(iter_csv_chunks(str(path), budget, table="people"))
        assert SSN not in str(info.value)


def test_the_count_agrees_with_the_csv_parser_for_any_split() -> None:
    rng = random.Random(96)
    alphabet = ['"', '"', ",", ",", "\n", "\r\n", "a", " ", "é"]
    refused = 0
    for _ in range(4_000):
        body = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 40)))
        data = ("h,i\n" + body).encode()
        records = list(csv.reader(io.StringIO("h,i\n" + body, newline="")))
        wide = [(n, len(r)) for n, r in enumerate(records) if len(r) > 2]
        for size in (1, 2, 3, 7, len(data)):
            widths = RecordWidths(",", ValueError, _record_reader)
            outcome = None
            try:
                for start in range(0, len(data), size):
                    widths.note(data[start : start + size])
                widths.end()
            except ValueError as exc:
                text = str(exc).split(" has ")[1].removeprefix("at least ")
                outcome = int(text.split()[0]), "at least" not in str(exc)
            if wide:
                refused += 1
                # A wide record can be refused while its last field is still open.
                assert outcome is not None, (body, size)
                found, exact = outcome
                assert found == wide[0][1] if exact else 2 < found <= wide[0][1], (body, size)
            else:
                assert outcome is None, (body, size)
    assert refused > 1_000


PARSERS = [(",", True), ("§", False)]


@pytest.mark.parametrize(("delimiter", "c_parser"), PARSERS, ids=["C", "Python"])
def test_the_header_and_the_records_are_those_of_pandas(delimiter: str, c_parser: bool) -> None:
    """Which records count as blank differs between the two parsers of pandas."""
    rng = random.Random(41)
    cells = [
        "a",
        "",
        '""',
        '" "',
        " ",
        "\t",
        '"\n"',
        '"\n \n"',
        '"b\nc"',
        f'"{delimiter}"',
        "\u00a0",
    ]
    checked = 0
    for _ in range(1_500):
        lines = [
            delimiter.join(rng.choices(cells, k=rng.choice([1, 1, 1, 2, 2, 3])))
            for _ in range(rng.randint(1, 7))
        ]
        text = rng.choice(["", "\ufeff"]) + "\n".join(lines) + "\n"
        data = text.encode()
        for size in (1, 5, len(data)):
            widths = RecordWidths(delimiter, ValueError, _record_reader)
            try:
                for start in range(0, len(data), size):
                    widths.note(data[start : start + size])
                widths.end()
            except ValueError:
                continue
            assert widths._c_parser is c_parser
            try:
                frame = _pandas(text, delimiter)
            except pd.errors.EmptyDataError:
                assert widths._expected is None, (text, size)
                continue
            except ValueError:  # pandas refuses the file by itself
                continue
            checked += 1
            assert (widths._expected, widths._records) == (len(frame.columns), len(frame)), (
                text,
                size,
            )
    assert checked > 1_000


def _pandas(text: str, delimiter: str) -> pd.DataFrame:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", pd.errors.ParserWarning)
        return pd.read_csv(io.BytesIO(text.encode()), sep=delimiter, dtype=str, index_col=False)


@pytest.mark.filterwarnings("ignore:Falling back to the 'python' engine")
def test_a_blank_record_of_the_python_parser_is_no_row_and_no_header(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    dialect = CsvDialect(delimiter="§")
    path.write_text('a§b\n""\n1§2§3\n', encoding="utf-8")
    with pytest.raises(PipelineValidationError, match=r"record 1 \(line 3\) has 3 fields"):
        read_csv_source(path, dialect, table="people", dtype=str, nrows=1)
    path.write_text('""\na§b\n1§2\n', encoding="utf-8")
    frame = read_csv_source(path, dialect, table="people", dtype=str)
    assert (frame.columns.tolist(), frame.values.tolist()) == (["a", "b"], [["1", "2"]])


def test_a_record_that_opens_in_its_first_field_does_not_move_later_lines() -> None:
    widths = RecordWidths(",", ValueError, _record_reader)
    for piece in (b'a,b\n"1\n', b'1","2,2"\n', b'"3,3",4\n', b'5,"6,6",7\n'):
        try:
            widths.note(piece)
        except ValueError as exc:
            assert str(exc).startswith("record 3 (line 5) has 3 fields but")
            return
    raise AssertionError("the wide record passed")


def test_an_open_record_is_said_to_have_at_least_so_many_fields() -> None:
    widths = RecordWidths(",", ValueError, _record_reader)
    with pytest.raises(ValueError, match=r"record 1 \(line 2\) has at least 3 fields but"):
        widths.note(b'a,b\n1,2,"begin\n')
    whole = RecordWidths(",", ValueError, _record_reader)
    with pytest.raises(ValueError, match=r"record 1 \(line 2\) has 5 fields but"):
        whole.note(b'a,b\n1,2,"begin\nend",4,5\n')


@pytest.mark.parametrize("rows", [1, 2])
def test_a_cloud_sample_of_a_large_object_is_decided_in_the_first_window(rows: int) -> None:
    data = b"a,b\n1,2\n3,4,5\n" + b"6,7\n" * (3 << 19)
    seen: list[int] = []
    size = 65 << 20  # larger than a sample may fetch; the rest is never asked for

    def read() -> pd.DataFrame:
        return cloud._csv_rows_from_ranges(size, _served(data, seen), rows, "S3", None, "people")

    if rows == 1:
        assert read().values.tolist() == [[1, 2]]
    else:
        with pytest.raises(PipelineValidationError, match=r"source people record 2 \(line 3\)"):
            read()
    assert seen == [1 << 20]


@pytest.mark.parametrize("kind", ["s3", "gcs"])
def test_a_cloud_refusal_names_the_declared_table(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from tests._cloud_fakes import FakeGcsSession, FakeS3, GcsObject, install_gcs, install_s3

    data = _rows(9, lambda i: i == 1).encode()
    if kind == "s3":
        install_s3(monkeypatch, FakeS3(data))
        place = {"key": "k.csv"}
    else:
        install_gcs(monkeypatch, FakeGcsSession(GcsObject(data)))
        place = {"object": "k.csv"}
    descriptor = {"type": kind, "format": "csv", "bucket": "b", **place}
    source = build_profile_source(descriptor, table="people")
    for read in (source.to_frame, source.schema, lambda: source.sample_frame(9)):
        with pytest.raises(PipelineValidationError, match=r"source people record 2 \(line 3\)"):
            read()


def test_a_long_quoted_cell_is_counted_in_linear_time() -> None:
    cell = b'"' + b'{""k"": ""v,w""},\n' * 400_000 + b'"'
    data = b"h,i\n" + b"a," + cell + b"\nb,c,d\n"
    widths = RecordWidths(",", ValueError, _record_reader)
    with pytest.raises(ValueError, match=r"record 2 \(line 400003\)"):
        for start in range(0, len(data), 65_536):
            widths.note(data[start : start + 65_536])


def test_pandas_never_makes_an_index_for_a_file_that_is_read(tmp_path: Path) -> None:
    """pandas itself is the witness: what the check lets through has no wider record."""
    rng = random.Random(7)
    path = tmp_path / "t.csv"
    read = 0
    for _ in range(600):
        cells = ["a", "", '"b,c"', '"d\ne"', '5"', " "]
        lines = [
            ",".join(rng.choices(cells, k=rng.choice([1, 2, 2, 2, 2, 2, 3])))
            for _ in range(rng.randint(1, 6))
        ]
        path.write_text("id,ssn\n" + "\n".join(lines) + "\n", newline="")
        wide = any(r > 2 for r in map(_field_count, lines))
        try:
            frame = _text(path)
        except PipelineValidationError:
            assert wide
        else:
            read += 1
            assert not wide
            assert isinstance(frame.index, pd.RangeIndex)
    assert read > 50


def _field_count(line: str) -> int:
    return len(line.replace("b,c", "bc").split(","))
