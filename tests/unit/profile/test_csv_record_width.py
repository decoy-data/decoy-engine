"""A CSV value is read under the header name at its position, or the file is refused.

Extra fields that are all empty are dropped, as a spreadsheet or an export with a delimiter at the
end writes them. An extra field that holds something has no name: every reader refuses the record,
with the table, the record, the line and both counts, and with no cell. A record with fewer fields
than the header is refused the same way: a cell missing in the middle moves the later ones.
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
from decoy_engine.profile import has_row_beyond, read_csv_bytes
from decoy_engine.profile._csv_reader import _record_reader, resolve_column_names_file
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
    "a blank": _rows(9, lambda i: i == 4, ", "),
    "an empty field, then a value": _rows(9, lambda i: i == 4, ",,x"),
    "a value, then an empty field": _rows(9, lambda i: i == 4, ",x,"),
    "a quoted quote": _rows(9, lambda i: i == 4, ',""""'),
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


def _three(count: int, short: Callable[[int], bool], line: str = "") -> str:
    """Rows under `id,ssn,city`; a short one lost its first cell unless `line` says otherwise."""
    lines = (
        f"{line or f'{SSN},c{i}'}\n" if short(i) else f"r{i},{SSN},c{i}\n" for i in range(count)
    )
    return "id,ssn,city\n" + "".join(lines)


SHORT = {
    "a lost cell in every record": _three(9, lambda i: True),
    "the first record": _three(9, lambda i: i == 0),
    "the third record": _three(9, lambda i: i == 2),
    "the last record": _three(9, lambda i: i == 8),
    "the last record without a line end": _three(9, lambda i: i == 8)[:-1],
    "one field": _three(9, lambda i: i == 4, SSN),
    "one quoted field": _three(9, lambda i: i == 4, f'"{SSN}"'),
    "a quoted line end in a short record": _three(9, lambda i: i == 4, f'"{SSN}\n,",c4'),
    "only a delimiter": _three(9, lambda i: i == 4, ","),
    "crlf": _three(9, lambda i: i == 4).replace("\n", "\r\n"),
    "after a byte order mark": "\ufeff" + _three(9, lambda i: i == 4),
}


@pytest.mark.parametrize("read", READERS.values(), ids=READERS)
@pytest.mark.parametrize("text", SHORT.values(), ids=SHORT)
def test_a_short_record_is_refused_by_every_reader(
    tmp_path: Path, text: str, read: Callable[[Path], Any]
) -> None:
    path = tmp_path / "t.csv"
    path.write_text(text, encoding="utf-8", newline="")
    with pytest.raises(PipelineValidationError) as info:
        read(path)
    error = info.value
    assert error.code == CODE
    assert error.__cause__ is None
    assert error.__context__ is None
    for secret in (SSN, "r0", str(tmp_path), "t.csv"):
        assert secret not in str(error)


def test_the_short_refusal_says_where_and_how_to_repair(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text(f'\nid,ssn,city\n"r\n0",{SSN},a\n\n  \nr1,{SSN},b\nr2,c\n')
    with pytest.raises(PipelineValidationError) as info:
        _text(path)
    assert str(info.value) == (
        f"{CODE}: source people record 3 (line 8) has 2 fields but the header has 3; a cell may "
        "be missing in the middle of the row. A row that leaves out empty cells at its end needs "
        "its delimiters"
    )


@pytest.mark.parametrize("where", [0, 1, 65_536, 131_072, 299_999])
@pytest.mark.parametrize("quote", ["", '"'])
def test_a_short_record_is_found_at_the_edges_of_a_block(
    tmp_path: Path, where: int, quote: str
) -> None:
    path = tmp_path / "t.csv"
    rows = (
        f"{quote}r{i}{quote},{SSN}\n" if i == where else f"{quote}r{i}{quote},{SSN},c\n"
        for i in range(300_000)
    )
    path.write_text("id,ssn,city\n" + "".join(rows))
    reads: list[Callable[[], Any]] = [
        lambda: _text(path),
        lambda: list(_text(path, chunksize=65_536)),
        lambda: _lazy(path).footer_facts(),
    ]
    for read in reads:
        with pytest.raises(
            PipelineValidationError, match=rf"record {where + 1} \(line {where + 2}\)"
        ):
            read()


def test_a_read_of_the_first_rows_ignores_a_later_short_record(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text(_three(9, lambda i: i == 5))
    assert len(_text(path, nrows=5)) == 5
    with pytest.raises(PipelineValidationError, match=r"record 6 \(line 7\)"):
        _text(path, nrows=6)


@pytest.mark.parametrize("size", [1, 2, 7, 4096])
@pytest.mark.parametrize("delimiter", [",", "\t", "\u00a7"], ids=["comma", "tab", "python"])
def test_a_short_record_is_refused_whatever_the_split_and_delimiter(
    delimiter: str, size: int
) -> None:
    data = "a,b,c\n1,2,3\n4,5\n".replace(",", delimiter).encode()
    widths = RecordWidths(delimiter, ValueError, _record_reader)
    with pytest.raises(ValueError, match=r"record 2 \(line 3\) has 2 fields"):
        for at in range(0, len(data), size):
            widths.feed(data[at : at + size])
        widths.end()


@pytest.mark.parametrize("line_end", ["\n", "\r\n"])
def test_empty_cells_with_their_delimiters_and_blank_lines_are_read(
    tmp_path: Path, line_end: str
) -> None:
    path = tmp_path / "t.csv"
    path.write_text(
        line_end.join(["id,ssn,city", "r0,,", "", "  ", "r1,x,", ""]), encoding="utf-8", newline=""
    )
    assert _text(path)["id"].tolist() == ["r0", "r1"]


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
        f"{CODE}: source people record 3 (line 8) has 3 fields but the header has 2, "
        "and the extra fields are not all empty; put quotes around a value that holds the "
        "delimiter, remove the extra fields, or name every field in the header"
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
    "an empty last cell": (f"id,ssn\nr0,\nr1,{SSN}\n", [("r0", None), ("r1", SSN)]),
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


def test_a_delimiter_at_the_end_of_the_header_too_is_one_unnamed_column(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text(f"id,ssn,\nr0,{SSN},\n")
    frame = _text(path)
    assert frame[["id", "ssn"]].iloc[0].tolist() == ["r0", SSN]
    assert frame.columns.tolist() == ["id", "ssn", "Unnamed: 2"]
    assert frame["Unnamed: 2"].isna().all()
    path.write_text(f"id,ssn,\nr0,{SSN}\n")
    with pytest.raises(
        PipelineValidationError,
        match="has 2 fields but the header has 3.*The header's last name is empty",
    ):
        _text(path)


def test_the_arrow_chunk_reader_refuses_too(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    budget = ChunkBudget(chunk_budget_bytes=1 << 20, max_chunk_rows=100, max_row_bytes=1 << 16)
    for text in WIDE.values():
        path.write_text(text)
        with pytest.raises(BoundedReadError, match="csv_malformed") as info:
            list(iter_csv_chunks(str(path), budget, table="people"))
        assert SSN not in str(info.value)


def _fed(data: bytes, size: int, delimiter: str = ",") -> bytes:
    """What the check hands to pandas for a file that comes in pieces of `size`."""
    widths = RecordWidths(delimiter, ValueError, _record_reader)
    pieces = [widths.feed(data[at : at + size]) for at in range(0, len(data), size)]
    return b"".join(pieces) + widths.end()


def _records(text: str, delimiter: str = ",") -> list[list[str]]:
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))


def _short(text: str, columns: int) -> list[list[str]]:
    """The records that lack a field. A line of blanks alone is no record."""
    taken: list[str] = []
    lines = (taken.append(line) or line for line in io.StringIO(text, newline=""))
    short = []
    for record in csv.reader(lines):
        if len(record) < columns and "".join(taken).strip(" \t\r\n"):
            short.append(record)
        taken.clear()
    return short


def test_the_count_and_the_cut_agree_with_the_csv_parser_for_any_split() -> None:
    rng = random.Random(96)
    alphabet = ['"', '"', '""', ",", ",", ",", "\n", "\r\n", "a", " ", "é"]
    refused = cut = 0
    for _ in range(6_000):
        body = "h,i\n" + "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 40)))
        records = _records(body)
        wide = [r for r in records if any(r[2:])]
        short = _short(body, 2)
        for size in (1, 2, 3, 7, len(body.encode())):
            try:
                out = _fed(body.encode(), size).decode()
            except ValueError as exc:
                text = str(exc).split(" has ")[1].removeprefix("at least ")
                found = int(text.split()[0])
                refused += 1
                if not (wide or short) and _records(body + "\nend")[-1] != ["end"]:
                    continue  # a quote that never closes: pandas refuses the file too
                assert wide or short, (body, size)
                if found > 2:
                    assert wide and found <= len(wide[0]), (body, size)
                    assert "at least" in str(exc) or found == len(wide[0]), (body, size)
                else:
                    assert short and found == 1, (body, size)
            else:
                assert not wide, (body, size)
                if _records(body + "\nend")[-1] == ["end"]:
                    assert not short, (body, size)
                assert _records(out) == [r[:2] for r in records], (body, size)
                cut += out != body
                assert out == body or any(len(r) > 2 for r in records), (body, size)
    assert refused > 1_000
    assert cut > 500


PARSERS = [(",", True), ("§", False)]


@pytest.mark.parametrize(("delimiter", "c_parser"), PARSERS, ids=["C", "Python"])
def test_the_header_and_the_records_are_those_of_pandas(delimiter: str, c_parser: bool) -> None:
    """Which records count as blank differs between the two parsers of pandas."""
    rng = random.Random(41)
    cells = ["a", "", "", '""', '" "', " ", "\t", '"\n"', '"\n \n"', '"b\nc"', f'"{delimiter}"']
    cells.append("\u00a0")
    checked = 0
    for _ in range(2_000):
        lines = [
            delimiter.join(rng.choices(cells, k=rng.choice([1, 1, 1, 2, 2, 3])))
            for _ in range(rng.randint(1, 7))
        ]
        text = rng.choice(["", "\ufeff"]) + "\n".join(lines) + "\n"
        data = text.encode()
        for size in (1, 5, len(data)):
            widths = RecordWidths(delimiter, ValueError, _record_reader)
            try:
                out = b"".join(
                    widths.feed(data[at : at + size]) for at in range(0, len(data), size)
                )
                out += widths.end()
            except ValueError:
                continue
            assert widths._c_parser is c_parser
            try:
                frame = _pandas(out, delimiter)
            except pd.errors.EmptyDataError:
                assert widths._expected is None, (text, size)
                continue
            except ValueError:  # pandas refuses the file by itself
                continue
            checked += 1
            found = (len(frame.columns), len(frame))
            assert (widths._expected, widths._records) == found, (text, size)
    assert checked > 1_000


def _pandas(data: bytes, delimiter: str) -> pd.DataFrame:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        warnings.filterwarnings("ignore", "Falling back to the 'python' engine")
        return pd.read_csv(io.BytesIO(data), sep=delimiter, dtype=str, index_col=False)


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
            widths.feed(piece)
        except ValueError as exc:
            assert str(exc).startswith("record 3 (line 5) has 3 fields but")
            return
    raise AssertionError("the wide record passed")


@pytest.mark.filterwarnings("ignore:Falling back to the 'python' engine")
@pytest.mark.parametrize("header", [True, False])
@pytest.mark.parametrize("blank", ["", " ", '""', '"\n \n"', '\n\n" "\n'])
def test_a_bounded_read_counts_no_blank_record(tmp_path: Path, blank: str, header: bool) -> None:
    path = tmp_path / "t.csv"
    rows = [f"{i}§{i}" for i in range(7)]
    rows[4:4] = [blank, blank]
    names = None if header else ("a", "b")
    path.write_text("a§b\n" * header + "\n".join(rows) + "\n", encoding="utf-8")
    dialect = CsvDialect(has_header=header, column_names=names, delimiter="§")
    for count in range(1, 9):
        frame = read_csv_source(path, dialect, table="t", dtype=str, nrows=count)
        assert frame["a"].tolist() == [str(i) for i in range(7)][:count]
    source = CsvFileSource(path, header, list(names) if names else None, "§")
    assert [has_row_beyond(source.sample_frame, n) for n in (5, 6, 7)] == [True, True, False]


@pytest.mark.parametrize("size", [1, 3, 8_192])
def test_a_long_open_record_of_the_python_parser_is_held_back(size: int) -> None:
    cell = '"' + 'x""\n' * 20_000 + '"'
    text = f'a§b\n1§{cell}§\n"\n \n"\n2§3\n'
    out = _fed(text.encode(), size if size > 3 else 997 * size, "§").decode()
    assert out == f"a§b\n1§{cell}\n2§3\n"


def test_an_open_record_is_said_to_have_at_least_so_many_fields() -> None:
    widths = RecordWidths(",", ValueError, _record_reader)
    with pytest.raises(ValueError, match=r"record 1 \(line 2\) has at least 3 fields but"):
        widths.feed(b'a,b\n1,2,"begin\n')
    whole = RecordWidths(",", ValueError, _record_reader)
    with pytest.raises(ValueError, match=r"record 1 \(line 2\) has 5 fields but"):
        whole.feed(b'a,b\n1,2,"begin\nend",4,5\n')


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


@pytest.mark.parametrize("size", [1, 5, 1_000])
def test_a_check_of_the_first_rows_passes_the_rest_on_as_it_is(size: int) -> None:
    data = b"a,b\n1,2,\n3,4,\n5,6,7\n8,9,"
    widths = RecordWidths(",", ValueError, _record_reader, rows=1)
    out = b"".join(widths.feed(data[at : at + size]) for at in range(0, len(data), size))
    out += widths.end()
    assert out.startswith(b"a,b\n1,2\n")
    assert out.endswith(b"\n5,6,7\n8,9,")


def test_a_long_quoted_cell_is_counted_in_linear_time() -> None:
    cell = b'"' + b'{""k"": ""v,w""},\n' * 400_000 + b'"'
    data = b"h,i\n" + b"a," + cell + b"\nb,c,d\n"
    widths = RecordWidths(",", ValueError, _record_reader)
    with pytest.raises(ValueError, match=r"record 2 \(line 400003\)"):
        for start in range(0, len(data), 65_536):
            widths.feed(data[start : start + 65_536])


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
        wide = any(any(_fields(line)[2:]) for line in lines)
        short = any(line.strip(" \t") and len(_fields(line)) < 2 for line in lines)
        try:
            frame = _text(path)
        except PipelineValidationError:
            assert wide or short
        else:
            read += 1
            assert not (wide or short)
            assert isinstance(frame.index, pd.RangeIndex)
    assert read > 50


def _fields(line: str) -> list[str]:
    return line.replace("b,c", "bc").split(",")


# ---------------------------------------------------------------- empty extra fields

NAMES = [f"r{i}" for i in range(9)]
VALUES = [f"s{i}" for i in range(9)]


def _pairs(end: Callable[[int], str], quote: str = "", line_end: str = "\n") -> str:
    rows = (f"{quote}r{i}{quote},{quote}s{i}{quote}{end(i)}{line_end}" for i in range(9))
    return f"id,ssn{line_end}" + "".join(rows)


EMPTY_EXTRA = {
    "one for every record": _pairs(lambda i: ","),
    "three for every record": _pairs(lambda i: ",,,"),
    "another number for each record": _pairs(lambda i: "," * i),
    "the first record": _pairs(lambda i: "," * (i == 0)),
    "a later record": _pairs(lambda i: ",," * (i == 4)),
    "the last record": _pairs(lambda i: "," * (i == 8)),
    "no last line end": _pairs(lambda i: ",")[:-1],
    "quoted empty text": _pairs(lambda i: ',"",'),
    "quoted fields": _pairs(lambda i: ',""', quote='"'),
    "crlf": _pairs(lambda i: ",", line_end="\r\n"),
    "a byte order mark": "\ufeff" + _pairs(lambda i: ","),
    "empty lines between": _pairs(lambda i: "," + "\n" * (i % 2)),
}
NO_ROWS = ("header only", "lazy facts", "cloud schema")


@pytest.mark.parametrize("name", [n for n in READERS if n not in NO_ROWS])
@pytest.mark.parametrize("text", EMPTY_EXTRA.values(), ids=EMPTY_EXTRA)
def test_empty_extra_fields_are_dropped_and_no_value_moves(
    tmp_path: Path, text: str, name: str
) -> None:
    path = tmp_path / "t.csv"
    path.write_text(text, encoding="utf-8", newline="")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        read = READERS[name](path)
    frame = read.to_pandas() if isinstance(read, pa.Table) else read
    assert set(frame.columns) <= {"id", "ssn"}
    assert frame["ssn"].tolist() == VALUES
    if name != "lazy columns":
        assert frame["id"].tolist() == NAMES
    assert frame.reset_index(drop=True).index.equals(pd.RangeIndex(9))


@pytest.mark.parametrize("extra", [",", ",,,", ',""'])
@pytest.mark.parametrize("quote", ["", '"'])
def test_empty_extra_fields_in_a_large_file(tmp_path: Path, extra: str, quote: str) -> None:
    path = tmp_path / "t.csv"
    count = 300_000
    rows = (f"{quote}r{i}{quote},s{i}{extra if i % 3 else ''}\n" for i in range(count))
    path.write_text("id,ssn\n" + "".join(rows))
    names, values = [f"r{i}" for i in range(count)], [f"s{i}" for i in range(count)]
    frames = [
        _text(path),
        read_csv_source(path, HEADER, table="people"),
        _text(path, columns=["ssn", "id"]),
        pd.concat(_text(path, chunksize=65_536)),
        pd.concat(_text(path, chunksize=65_536, columns=["id", "ssn"])),
        _lazy(path).to_table().to_pandas(),
        _cloud_frame(path),
    ]
    for frame in frames:
        assert frame["id"].tolist() == names
        assert frame["ssn"].tolist() == values
    assert _lazy(path).footer_facts().num_rows == count


def test_a_record_keeps_its_own_empty_fields(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text('id,ssn,note\nr0,,,\n,s1,,\nr2,s2,\n"a,\nb",,,,\n"c\n,",s4,"",""\n')
    rows = _text(path).astype(object).where(_text(path).notna(), None).values.tolist()
    assert rows == [
        ["r0", None, None],
        [None, "s1", None],
        ["r2", "s2", None],
        ["a,\nb", None, None],
        ["c\n,", "s4", None],
    ]


@pytest.mark.parametrize("line_end", ["\n", "\r\n"])
def test_a_file_with_one_column_keeps_its_empty_records(tmp_path: Path, line_end: str) -> None:
    path = tmp_path / "t.csv"
    path.write_text(line_end.join(["id", "r0,", ",", ",,", " ,", "", "r4", ""]), newline="")
    for frame in (_text(path), pd.concat(_text(path, chunksize=1))):
        assert frame["id"].astype(object).where(frame["id"].notna(), None).tolist() == [
            "r0",
            None,
            None,
            " ",
            "r4",
        ]


@pytest.mark.filterwarnings("ignore:Falling back to the 'python' engine")
def test_empty_extra_fields_with_other_delimiters(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    for delimiter in (";", "\t", "|", " ", "x", "§"):
        text = 'id,n\n1,2,\n3,4,,\n5,6,""\n"7\n,",8,\n'.replace(",", delimiter)
        path.write_text(text, encoding="utf-8")
        frame = read_csv_source(path, CsvDialect(delimiter=delimiter), table="t", dtype=str)
        assert frame.values.tolist() == [
            ["1", "2"],
            ["3", "4"],
            ["5", "6"],
            [f"7\n{delimiter}", "8"],
        ]
    path.write_text("id\n1§\n§\n", encoding="utf-8")
    with pytest.raises(PipelineValidationError, match="record 2 "):  # its parser drops such a row
        read_csv_source(path, CsvDialect(delimiter="§"), table="t", dtype=str)


def test_headerless_and_arrow_readers_refuse_empty_extra_fields(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_text("r0,s0,\n")
    bare = CsvDialect(has_header=False, column_names=("id", "ssn"))
    with pytest.raises(PipelineValidationError, match="line 1 has 3 fields"):
        read_csv_source(path, bare, table="people")
    path.write_text("id,ssn\nr0,s0,\n")
    budget = ChunkBudget(chunk_budget_bytes=1 << 20, max_chunk_rows=100, max_row_bytes=1 << 16)
    with pytest.raises(BoundedReadError, match="csv_malformed"):
        list(iter_csv_chunks(str(path), budget, table="people"))


@pytest.mark.parametrize("delimiter", [",", "§"], ids=["C", "Python"])
def test_a_mark_before_a_quoted_header_name_is_not_part_of_the_field(
    tmp_path: Path, delimiter: str
) -> None:
    path = tmp_path / "t.csv"
    text = f'"given{delimiter}name"{delimiter}city\nAda{delimiter}Cork\n'
    path.write_bytes(b"\xef\xbb\xbf" + text.encode())
    frame = read_csv_source(
        str(path),
        CsvDialect(True, None, delimiter, ()),
        table="people",
        dtype=str,
    )
    assert frame.columns.tolist() == [f"given{delimiter}name", "city"]
    assert frame.values.tolist() == [["Ada", "Cork"]]


TWO_MARKS = b"\xef\xbb\xbf\xef\xbb\xbf"


@pytest.mark.parametrize("delimiter", [",", "§"], ids=["C", "Python"])
@pytest.mark.parametrize("has_header", [True, False], ids=["headed", "headerless"])
def test_a_file_with_two_marks_is_refused(tmp_path: Path, delimiter: str, has_header: bool) -> None:
    path = tmp_path / "t.csv"
    text = f'"given{delimiter}name"{delimiter}city\nAda{delimiter}Cork\n'
    path.write_bytes(TWO_MARKS + text.encode())
    names = () if has_header else ("name", "city")
    dialect = CsvDialect(has_header, names or None, delimiter, ())
    with pytest.raises(PipelineValidationError, match="two byte order marks") as info:
        read_csv_source(str(path), dialect, table="people", dtype=str)
    assert info.value.code == "csv_malformed"
    assert "Ada" not in str(info.value)


@pytest.mark.parametrize("size", [1, 2, 4, 5, 64])
def test_two_marks_are_refused_however_the_pieces_fall(size: int) -> None:
    with pytest.raises(ValueError, match="two byte order marks"):
        _fed(TWO_MARKS + b"a,b\n1,2\n", size)


def test_one_mark_split_over_pieces_is_taken_off() -> None:
    assert _fed(b"\xef\xbb\xbfa,b\n1,2\n", 1) == b"a,b\n1,2\n"


def test_the_chunk_reader_refuses_two_marks(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    path.write_bytes(TWO_MARKS + b"a,b\n1,2\n")
    budget = ChunkBudget(chunk_budget_bytes=1 << 20, max_chunk_rows=100, max_row_bytes=1 << 16)
    with pytest.raises(BoundedReadError, match="csv_malformed"):
        list(iter_csv_chunks(str(path), budget, table="people"))


BOM = b"\xef\xbb\xbf"
MARKED_NAME = '"\ufeffname"'  # a literal U+FEFF inside quotes is part of the cell


def _names_file(path: Path) -> tuple[str, ...]:
    return resolve_column_names_file(str(path), delimiter=",", table="people")


def test_the_names_file_refuses_two_marks_and_takes_one(tmp_path: Path) -> None:
    path = tmp_path / "names.csv"
    path.write_bytes(BOM + b"name,city\n")
    assert _names_file(path) == ("name", "city")
    path.write_bytes(TWO_MARKS + b"name,city\n")
    with pytest.raises(PipelineValidationError, match="two byte order marks"):
        _names_file(path)


@pytest.mark.parametrize("mark", [b"", BOM], ids=["no mark", "one mark"])
def test_a_quoted_name_with_a_literal_mark_is_accepted_by_each_reader(
    tmp_path: Path, mark: bytes
) -> None:
    path = tmp_path / "t.csv"
    path.write_bytes(mark + f"{MARKED_NAME},city\nAda,Cork\n".encode())
    headed = read_csv_source(str(path), HEADER, table="people", dtype=str)
    assert headed.shape == (1, 2)
    assert headed.columns[1] == "city"

    assert _names_file_of(tmp_path, mark) == ("\ufeffname", "city")

    plain = CsvDialect(False, ("name", "city"), ",", ())
    assert read_csv_source(str(path), plain, table="people", dtype=str).shape == (2, 2)

    budget = ChunkBudget(chunk_budget_bytes=1 << 20, max_chunk_rows=100, max_row_bytes=1 << 16)
    assert sum(t.num_rows for t in iter_csv_chunks(str(path), budget, table="people")) == 1


def _names_file_of(tmp_path: Path, mark: bytes) -> tuple[str, ...]:
    path = tmp_path / "names.csv"
    path.write_bytes(mark + f"{MARKED_NAME},city\n".encode())
    return _names_file(path)


@pytest.mark.parametrize("has_header", [True, False], ids=["headed", "headerless"])
def test_one_mark_changes_nothing(tmp_path: Path, has_header: bool) -> None:
    path = tmp_path / "t.csv"
    path.write_bytes(BOM + b"name,city\nAda,Cork\n")
    dialect = CsvDialect(has_header, None if has_header else ("name", "city"), ",", ())
    frame = read_csv_source(str(path), dialect, table="people", dtype=str)
    assert frame.columns.tolist() == ["name", "city"]
    assert frame.iloc[-1].tolist() == ["Ada", "Cork"]
