"""A CSV cell with an exponent of ten or more digits gives a result in every typed read.

Each case runs in a new process: without the check pandas ends the process (signal 11 on Linux),
and that must fail one test, not the run.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
CELLS = [
    "1e2147483648",
    "-1.5E+2147483700",
    "1e4294966896",
    "1e4294967298",
    "1e-4294967290",
    "0e5555555555",
    "8849e16348876223060ed1",
]

_SETUP = """
import gzip, json, sys, warnings
import pandas as pd
from decoy_engine import CsvDialect, read_csv_source
from decoy_engine.profile import _cloud_readers as cloud
from decoy_engine.profile._readers import CsvFileSource
warnings.simplefilter("error")
warnings.filterwarnings("ignore", "Falling back to the 'python' engine")
folder, cells = sys.argv[1], json.loads(sys.argv[2])
path = folder + "/t.csv"
rows = [("1", "0.1", "NA", "7")] * 6 + [("2", "1234.5678", c, "7") for c in cells]
def write(sep=",", header=True, name=path, opener=open):
    lines = [sep.join(r) for r in ([("a", "b", "tok", "n")] if header else []) + rows]
    with opener(name, "wt", encoding="utf-8", newline="") as out:
        out.write("\\n".join(lines) + "\\n")
    return name
def show(frame):
    print(json.dumps({c: [str(frame[c].dtype), [None if v != v else v for v in frame[c].tolist()]] for c in frame}))
names = ("a", "b", "tok", "n")
plain, bare = CsvDialect(), CsvDialect(has_header=False, column_names=names)
"""

_WHOLE = {
    "header": "show(read_csv_source(write(), plain, table='t'))",
    "rows": "show(read_csv_source(write(), plain, table='t', nrows=len(rows)))",
    "chunks": "show(pd.concat(read_csv_source(write(), plain, table='t', chunksize=2)))",
    "headerless": "show(read_csv_source(write(header=False), bare, table='t'))",
    "headerless chunks": (
        "show(pd.concat(read_csv_source(write(header=False), bare, table='t', chunksize=2)))"
    ),
    "semicolon": "show(read_csv_source(write(sep=';'), CsvDialect(delimiter=';'), table='t'))",
    "python engine": "show(read_csv_source(write(sep='§'), CsvDialect(delimiter='§'), table='t'))",
    "gzip": ("show(read_csv_source(write(name=path + '.gz', opener=gzip.open), plain, table='t'))"),
    "columns": "show(read_csv_source(write(), plain, table='t', columns=['n', 'tok', 'b', 'a']))",
    "headerless columns": (
        "show(read_csv_source(write(header=False), bare, table='t', columns=['n', 'tok', 'b', 'a']))"
    ),
    "file source": "show(CsvFileSource(write()).to_frame())",
    "file source sample": "show(CsvFileSource(write()).sample_frame(100))",
    "cloud window": (
        "data = open(write(), 'rb').read(); show(cloud._csv_sample_from_window(data, len(data), 100))"
    ),
    "cloud frame": (
        "data = open(write(), 'rb').read(); fetch = lambda a, b: data[a : b + 1]; "
        "show(cloud._typed_csv_frame(len(data), fetch, 'S3', None))"
    ),
}


def _run(tmp_path: Path, body: str, cells: list[str] = CELLS) -> str:
    done = subprocess.run(  # noqa: S603 - fixed code, this interpreter
        [sys.executable, "-c", _SETUP + body, str(tmp_path), json.dumps(cells)],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
    )
    assert done.returncode == 0, (done.returncode, done.stderr[-2000:])
    return done.stdout


def _frame(tmp_path: Path, body: str, cells: list[str] = CELLS) -> dict[str, Any]:
    frame: dict[str, Any] = json.loads(_run(tmp_path, body, cells))
    return frame


@pytest.mark.parametrize("body", _WHOLE.values(), ids=_WHOLE)
def test_the_column_is_text_and_the_others_keep_their_types(tmp_path: Path, body: str) -> None:
    frame = _frame(tmp_path, body)
    n = len(CELLS)
    assert frame["tok"][1] == [None] * 6 + CELLS
    assert frame["a"] == ["int64", [1] * 6 + [2] * n]
    assert frame["b"] == ["float64", [0.1] * 6 + [1234.5678] * n]
    assert frame["n"] == ["int64", [7] * (6 + n)]


def test_each_cell_alone_is_text(tmp_path: Path) -> None:
    for cell in CELLS:
        frame = _frame(tmp_path, _WHOLE["header"], [cell])
        assert frame["tok"] == ["object", [None] * 6 + [cell]]


def test_a_chunk_before_the_cell_keeps_its_numbers(tmp_path: Path) -> None:
    body = """
rows = [(str(i), "0.5", str(i), "7") for i in range(200_000)] + rows
chunks = list(read_csv_source(write(), plain, table="t", chunksize=50_000))
print(json.dumps([len(chunks), int(sum(map(len, chunks))), str(chunks[0].tok.dtype),
                  chunks[-1].tok.tolist()[-1], pd.concat(chunks).a.tolist()[:200_000] == list(range(200_000)),
                  pd.concat(chunks).index.tolist() == list(range(200_000 + 6 + len(cells)))]))
"""
    assert json.loads(_run(tmp_path, body)) == [5, 200_013, "int64", CELLS[-1], True, True]


@pytest.mark.parametrize("read", ["local", "cloud"])
def test_a_large_file_with_the_cell_at_its_end_is_read_whole(tmp_path: Path, read: str) -> None:
    body = """
rows = [(str(i), "0.5", str(i), "7") for i in range(200_000)] + rows
data = open(write(), "rb").read()
if READ == "local":
    frame = read_csv_source(path, plain, table="t")
else:
    frame = cloud._typed_csv_frame(len(data), lambda a, b: data[a : b + 1], "S3", None)
print(json.dumps([len(frame), str(frame.a.dtype), frame.tok.tolist()[-len(cells):], frame.tok[5]]))
"""
    found = json.loads(_run(tmp_path, f"READ = {read!r}\n" + body))
    assert found == [200_013, "int64", CELLS, "5"]


def test_a_declared_column_stays_exact_text(tmp_path: Path) -> None:
    for body in (
        "show(CsvFileSource(write(), lexeme_columns=('tok',)).to_frame())",
        "show(CsvFileSource(write(header=False), has_header=False, column_names=list(names),"
        " lexeme_columns=('tok',)).to_frame())",
        "data = open(write(), 'rb').read();"
        " show(cloud._csv_sample_from_window(data, len(data), 100, ['tok']))",
    ):
        frame = _frame(tmp_path, body)
        assert frame["tok"][1] == ["NA"] * 6 + CELLS
        assert frame["b"][0] == "float64"


def test_records_wider_than_the_header_are_refused_before_the_number_parser(tmp_path: Path) -> None:
    body = """
from decoy_engine import PipelineValidationError
def read(text):
    open(path, "w").write(text)
    try:
        read_csv_source(path, plain, table="t")
    except PipelineValidationError as exc:
        return exc.code
print(json.dumps([
    read("a,b\\n" + "".join(f"{c},1,2\\n" for c in cells)),
    read("item,amount\\nkey,tag,1e2147483648\\n"),
    read("item,amount\\nk,1e2147483648,tag,5\\n"),
]))
"""
    assert json.loads(_run(tmp_path, body)) == ["source_file.column_count_mismatch"] * 3


@pytest.mark.parametrize("sep", [".", "-", "e", "2"])
def test_a_quoted_number_that_holds_the_delimiter(tmp_path: Path, sep: str) -> None:
    body = (
        f"SEP = {sep!r}"
        + """
def read(cells):
    with open(path, "w") as out:
        out.write(SEP.join(["a", "b"]) + "\\n")
        out.writelines(SEP.join(['"%s"' % c, "7"]) + "\\n" for c in cells)
    frame = read_csv_source(path, CsvDialect(delimiter=SEP), table="t")
    return [frame.a.tolist(), str(frame.b.dtype)]
print(json.dumps([read(["1.25e2", "3e-2"]), read(["1.25e2147483648", "2e-4294967290"])]))
"""
    )
    assert json.loads(_run(tmp_path, body)) == [
        [[125.0, 0.03], "int64"],
        [["1.25e2147483648", "2e-4294967290"], "int64"],
    ]


def test_a_strict_handle_gives_the_same_frame(tmp_path: Path) -> None:
    body = """
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.profile._csv_reader import _read_csv_rows
raw = open(write(), "rb").read()
assert MemoryHandle(raw, "k").strict
show(_read_csv_rows(lambda: MemoryHandle(raw, "k"), plain, table="t", compression=None))
"""
    assert _frame(tmp_path, body)["tok"][1] == [None] * 6 + CELLS


def test_a_file_with_only_leading_zeros_in_an_exponent_keeps_its_numbers(tmp_path: Path) -> None:
    frame = _frame(tmp_path, _WHOLE["header"], ["1e0000000005"])
    assert frame["tok"] == ["float64", [None] * 6 + [100000.0]]


@pytest.mark.parametrize("cells", [CELLS, CELLS[:1], ["1e5", "2e5"]], ids=["all", "one", "plain"])
def test_the_cloud_sample_and_the_full_read_give_the_same_types(
    tmp_path: Path, cells: list[str]
) -> None:
    """The same bytes, read as a sample of a cloud object and read whole, type every column alike."""
    sample = _frame(
        tmp_path,
        "data = open(write(), 'rb').read(); "
        "show(cloud._csv_sample_from_window(data, len(data), 100))",
        cells,
    )
    whole = _frame(tmp_path, "show(read_csv_source(write(), plain, table='t'))", cells)
    assert sample == whole
