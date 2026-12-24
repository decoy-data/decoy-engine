"""Acceptance tests of `io.csv_text`: codecs, decoder failures and the strict file policy."""

from __future__ import annotations

import ast
import bz2
import gzip
import io
import lzma
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from pandas.io.common import infer_compression

from decoy_engine import errors
from decoy_engine._execution_error import ExecutionError
from decoy_engine.config._csv_dialect import CsvDialect
from decoy_engine.fileaccess import (
    FileAccess,
    FileAccessReadError,
    FileHandle,
    FileRequest,
    FileRole,
    LocalFileAccess,
)
from decoy_engine.fileaccess._openat2 import openat2_usable
from decoy_engine.fileaccess.adapters import arrow as arrow_adapter
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.io import csv_text
from decoy_engine.io.bounded_reader import CsvMalformed
from decoy_engine.profile._csv_decode import is_decoder_failure, translating
from decoy_engine.profile._csv_reader import read_csv_source
from tests.fileaccess.support import RootRelative

from ._csv_text_support import batches, spec

_PLAIN = b"a,b\n" + b"".join(b"%d,some text %d\n" % (i, i) for i in range(2000))


@pytest.fixture(params=["ambient", "rooted"])
def policy(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[FileAccess]:
    if request.param == "ambient":
        yield LocalFileAccess()
        return
    if not openat2_usable():
        pytest.skip("rooted file access needs Linux openat2")
    access = RootRelative(tmp_path)
    try:
        yield access
    finally:
        access.close()


def _file(access: FileAccess, tmp_path: Path, data: bytes) -> Callable[[], FileHandle]:
    path = tmp_path / "source.bin"
    path.write_bytes(data)
    request = FileRequest(FileRole.SOURCE, "read", str(path), "source.path")
    return lambda: access.open_read(request)


def _zip(*members: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for index, data in enumerate(members):
            z.writestr(f"m{index}.csv", data)
    return out.getvalue()


def _tar(*members: bytes, mode: str = "w") -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode=mode) as t:
        for index, data in enumerate(members):
            info = tarfile.TarInfo(f"m{index}.csv")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return out.getvalue()


def _zstd(data: bytes) -> bytes:
    out = pa.BufferOutputStream()
    with pa.CompressedOutputStream(out, "zstd") as stream:
        stream.write(data)
    return out.getvalue().to_pybytes()


# AT16

_FAILURES: dict[str, tuple[bytes, str | None]] = {
    "latin-1 cell": (b"a,b\n1,caf\xe9\n", None),
    "latin-1 header": (b"caf\xe9,b\n1,2\n", None),
    "latin-1 in a later block": (b"a,b\n" + b"1,2\n" * 100 + b"1,caf\xe9\n", None),
    "truncated utf-8": (b"a,b\n1,caf\xc3", None),
    "truncated gzip": (gzip.compress(_PLAIN)[:-20], "gzip"),
    "truncated bzip2": (bz2.compress(_PLAIN)[:-20], "bz2"),
    "truncated xz": (lzma.compress(_PLAIN)[:-20], "xz"),
    "text named gz": (b"a,b\n1,2\n", "gzip"),
    "gzip with a junk tail": (gzip.compress(_PLAIN) + b"junk", "gzip"),
    "text named zip": (b"a,b\n1,2\n", "zip"),
    "truncated zip": (_zip(_PLAIN)[:-30], "zip"),
    "text named tar": (b"a,b\n1,2\n", "tar"),
    "truncated tar.gz": (_tar(_PLAIN, mode="w:gz")[:-40], "tar"),
    "truncated zstd": (_zstd(_PLAIN)[:-20], "zstd"),
}


@pytest.mark.parametrize("case", sorted(_FAILURES))
def test_decoder_failures_become_the_decode_refusal(
    case: str, policy: FileAccess, tmp_path: Path
) -> None:
    data, codec = _FAILURES[case]
    open_handle = _file(policy, tmp_path, data)
    reader = csv_text.read_csv_text(
        open_handle,
        spec(codec=codec, block_bytes=64),
        table="t",
        batch_rows=10,
        decoder_failure=is_decoder_failure,
    )
    with pytest.raises(ExecutionError) as caught:
        list(translating("t", reader))  # type: ignore[arg-type]
    assert caught.value.code == "chunked_passthrough_value_unrepresentable"
    assert caught.value.__cause__ is None and caught.value.__context__ is None


@pytest.mark.parametrize("case", ["text named gz", "text named zip", "text named tar"])
def test_without_the_predicate_a_rooted_policy_gives_the_read_error(
    case: str, tmp_path: Path
) -> None:
    if not openat2_usable():
        pytest.skip("rooted file access needs Linux openat2")
    data, codec = _FAILURES[case]
    access = RootRelative(tmp_path)
    try:
        with pytest.raises(FileAccessReadError):
            list(
                csv_text.read_csv_text(
                    _file(access, tmp_path, data), spec(codec=codec), table="t", batch_rows=10
                )
            )
    finally:
        access.close()


def test_a_character_split_across_two_reads_is_read(policy: FileAccess, tmp_path: Path) -> None:
    data = b"a,b\n" + b"1,2\n" * 14 + b"1,xx" + "é".encode() * 40 + b"\n"
    for block in (61, 62, 63, 64):
        got = csv_text.read_csv_text(
            _file(policy, tmp_path, data),
            spec(block_bytes=block),
            table="t",
            batch_rows=100,
            decoder_failure=is_decoder_failure,
        )
        assert pa.Table.from_batches(got).column(1)[-1].as_py() == "xx" + "é" * 40


# AT17

_CODECS: dict[str, tuple[str, Callable[[bytes], bytes]]] = {
    "gzip": ("gzip", gzip.compress),
    "gzip with zero padding": ("gzip", lambda d: gzip.compress(d) + b"\x00" * 512),
    "gzip with two members": ("gzip", lambda d: gzip.compress(d) + gzip.compress(b"9,9\n")),
    "bzip2": ("bz2", bz2.compress),
    "bzip2 with trailing bytes": ("bz2", lambda d: bz2.compress(d) + b"trailing"),
    "xz": ("xz", lzma.compress),
    "xz with trailing bytes": ("xz", lambda d: lzma.compress(d) + b"trailing"),
    "zip": ("zip", _zip),
    "tar": ("tar", _tar),
    "tar.gz": ("tar", lambda d: _tar(d, mode="w:gz")),
    "tar.xz": ("tar", lambda d: _tar(d, mode="w:xz")),
}
_SUFFIX = {"gzip": ".gz", "bz2": ".bz2", "xz": ".xz", "zip": ".zip", "tar": ".tar"}


@pytest.mark.parametrize("case", sorted(_CODECS))
def test_each_codec_reads_to_the_end(case: str, policy: FileAccess, tmp_path: Path) -> None:
    codec, pack = _CODECS[case]
    data = pack(_PLAIN)
    old_path = tmp_path / f"old.csv{_SUFFIX[codec]}"
    old_path.write_bytes(data)
    old = read_csv_source(old_path, CsvDialect(), table="t", dtype=str)
    got = pa.Table.from_batches(
        csv_text.read_csv_text(
            _file(policy, tmp_path, data),
            spec(codec=codec, block_bytes=4096),
            table="t",
            batch_rows=256,
            decoder_failure=is_decoder_failure,
        )
    )
    assert got.num_rows == len(old)
    assert got.column(1).to_pylist() == old["b"].tolist()


def test_zstd_is_read(policy: FileAccess, tmp_path: Path) -> None:
    got = pa.Table.from_batches(
        csv_text.read_csv_text(
            _file(policy, tmp_path, _zstd(_PLAIN)), spec(codec="zstd"), table="t", batch_rows=999
        )
    )
    assert got.num_rows == 2000 and got.column(1)[1999].as_py() == "some text 1999"


@pytest.mark.parametrize(
    ("codec", "data"),
    [
        ("zip", _zip(b"a\n1\n", b"a\n2\n")),
        ("zip", _zip()),
        ("tar", _tar(b"a\n1\n", b"a\n2\n")),
        ("tar", _tar()),
    ],
    ids=["zip of two", "empty zip", "tar of two", "empty tar"],
)
def test_an_archive_without_exactly_one_member_is_refused(
    codec: str, data: bytes, policy: FileAccess, tmp_path: Path
) -> None:
    with pytest.raises(CsvMalformed) as caught:
        list(
            csv_text.read_csv_text(
                _file(policy, tmp_path, data), spec(codec=codec), table="t", batch_rows=1
            )
        )
    assert caught.value.detail == {"table": "t", "cause": "archive_members"}
    assert caught.value.__cause__ is None and caught.value.__context__ is None


_SUFFIXES = [
    ".csv", ".gz", ".bz2", ".zst", ".xz", ".zip", ".tar", ".tar.gz", ".tar.bz2", ".tar.xz",
    ".csv.gz", ".CSV.GZ", ".Zip", ".TAR.GZ", ".tgz", ".gzip", ".zstd", ".csv.tar.gz", ".txt", "",
]  # fmt: skip


def test_the_codec_table_equals_pandas() -> None:
    for suffix in _SUFFIXES:
        path = f"/data/file{suffix}"
        assert csv_text.csv_codec(path) == infer_compression(path, "infer"), suffix
        assert csv_text.csv_codec(Path(path)) == csv_text.csv_codec(path)


class _Tracked(MemoryHandle):
    def __init__(self, data: bytes, opened: list[Any]) -> None:
        super().__init__(data, "source.path")
        self._opened = opened

    def open_binary(self, opener: Any = None) -> Any:
        stream = super().open_binary()
        self._opened.append(stream)
        return stream


@pytest.mark.parametrize("codec", [None, "gzip", "zip", "tar"])
def test_the_stream_is_closed(codec: str | None) -> None:
    pack = {None: lambda d: d, "gzip": gzip.compress, "zip": _zip, "tar": _tar}[codec]
    opened: list[Any] = []

    def read(data: bytes) -> Iterator[pa.RecordBatch]:
        return csv_text.read_csv_text(
            lambda: _Tracked(pack(data), opened),
            spec(codec=codec, block_bytes=64),
            table="t",
            batch_rows=10,
        )

    list(read(_PLAIN))
    assert opened and all(stream.closed for stream in opened)
    opened.clear()
    with pytest.raises(errors.PipelineValidationError):
        list(read(_PLAIN + b"1\n"))
    assert opened and all(stream.closed for stream in opened)
    opened.clear()
    reader = read(_PLAIN)
    next(reader)
    reader.close()  # type: ignore[attr-defined]
    assert opened and all(stream.closed for stream in opened)


# AT18


def _strict_refusal(access: FileAccess, tmp_path: Path, data: bytes, **kw: Any) -> str:
    with pytest.raises((errors.PipelineValidationError, CsvMalformed)) as caught:
        list(
            csv_text.read_csv_text(
                _file(access, tmp_path, data), spec(**kw), table="t", batch_rows=10
            )
        )
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    return str(caught.value)


@pytest.mark.parametrize(
    "data", [b"a,b\n1\n", b"a\n\x00\n", b'a,b\n1,"x\n', b"a\n1\n \n", b"a,b\n1,2\r3\n", b""]
)
def test_refusals_are_the_same_under_a_strict_policy(data: bytes, tmp_path: Path) -> None:
    if not openat2_usable():
        pytest.skip("rooted file access needs Linux openat2")
    rooted = RootRelative(tmp_path)
    try:
        strict = _strict_refusal(rooted, tmp_path, data)
    finally:
        rooted.close()
    assert strict == _strict_refusal(LocalFileAccess(), tmp_path, data)


@pytest.mark.parametrize("raised", [pa.ArrowInvalid, pa.ArrowKeyError])
def test_a_parser_error_is_replaced_under_a_strict_policy(
    raised: type[Exception], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise raised("123-45-6789")

    monkeypatch.setattr(arrow_adapter.pacsv, "read_csv", fail)
    with pytest.raises(CsvMalformed) as caught:
        batches(b"a\n1\n")
    assert caught.value.detail == {"table": "t", "cause": "parse_error"}


def test_an_unrelated_library_failure_is_the_read_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("123-45-6789")

    monkeypatch.setattr(arrow_adapter.pacsv, "read_csv", fail)
    with pytest.raises(FileAccessReadError) as caught:
        batches(b"a\n1\n")
    assert "123-45" not in str(caught.value) and caught.value.__context__ is None


_PROGRAM = """
import gzip, sys
from decoy_engine.fileaccess.adapters.memory import MemoryHandle
from decoy_engine.io import csv_text
from decoy_engine.profile._csv_decode import is_decoder_failure, translating

case = sys.argv[1]
data = b"a,b\\n" + b"".join(b"%d,some text\\n" % i for i in range(5000))
codec = None
if case == "refusal in the first piece":
    data = b"a,b\\n1\\n" + data
elif case == "refusal in a later piece":
    data += b"1\\n" + data
elif case == "decoder failure":
    data, codec = gzip.compress(data)[:-30], "gzip"
read = csv_text.CsvTextRead(
    delimiter=",", column_names=None, null_values=("",), codec=codec, block_bytes=4096
)
reader = csv_text.read_csv_text(
    lambda: MemoryHandle(data, "source.path"), read, table="t", batch_rows=100,
    decoder_failure=is_decoder_failure,
)
try:
    for batch in translating("t", reader):
        if case == "early close":
            break
except Exception as exc:
    print(type(exc).__name__)
"""
_EXPECTED = {
    "refusal in the first piece": "PipelineValidationError",
    "refusal in a later piece": "PipelineValidationError",
    "early close": "",
    "decoder failure": "ExecutionError",
}


@pytest.mark.parametrize("case", sorted(_EXPECTED))
def test_the_process_exits_cleanly(case: str) -> None:
    started = [
        subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            [sys.executable, "-c", _PROGRAM, case], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        for _ in range(10)
    ]
    for process in started:
        out, err = process.communicate(timeout=120)
        assert process.returncode == 0, err[-2000:]
        assert out.decode().strip() == _EXPECTED[case]


# AT19


def _names_the_reader(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        parts: list[str] = []
        if isinstance(node, ast.Import):
            parts = [part for alias in node.names for part in alias.name.split(".")]
        elif isinstance(node, ast.ImportFrom):
            parts = (node.module or "").split(".") + [alias.name for alias in node.names]
        elif isinstance(node, ast.Name):
            parts = [node.id]
        elif isinstance(node, ast.Attribute):
            parts = [node.attr]
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            parts = node.value.split(".") if node.value.startswith("decoy_engine.") else []
        if "csv_text" in parts:
            return True
    return False


def test_nothing_in_src_imports_the_reader_yet() -> None:
    src = Path(csv_text.__file__).parents[1]
    named = sorted(
        path.relative_to(src).as_posix()
        for path in src.rglob("*.py")
        if _names_the_reader(ast.parse(path.read_text(encoding="utf-8")))
    )
    assert [name for name in named if name != "io/csv_text.py"] == []
    assert _names_the_reader(ast.parse("from decoy_engine.io import csv_text as reader"))
    assert _names_the_reader(ast.parse("import decoy_engine.io.csv_text"))
