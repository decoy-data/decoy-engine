"""RE1: `measure_checkpoint` measures one open file with the artifact measurer `publish_unit` uses.

Plan `docs/plans/2026-12-10-1-1b-resume.md` 2.3 and slice RE1. Size, SHA-256 and the Parquet
footer row count come from `measure_members`; a CSV carries no count (`rows` is `None`), as for
a staged CSV table. The caller opens the file; the measurer opens nothing and leaves the
descriptor open. A refusal carries a fixed message and no path text (classes 1 and 8).
"""

from __future__ import annotations

import hashlib
import io
import os
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.publication import Artifact, measure_checkpoint

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX publication")

REFUSAL = "checkpoint file cannot be measured"


def _parquet_bytes(rows: int) -> bytes:
    buf = io.BytesIO()
    pq.write_table(pa.table({"id": list(range(rows))}), buf)
    return buf.getvalue()


def _measure(path: Path) -> Artifact:
    fd = os.open(path, os.O_RDONLY)
    try:
        return measure_checkpoint(fd, path.name)
    finally:
        os.close(fd)


def test_parquet_reports_size_digest_and_footer_rows(tmp_path: Path) -> None:
    data = _parquet_bytes(7)
    (tmp_path / "t0.parquet").write_bytes(data)

    got = _measure(tmp_path / "t0.parquet")

    assert isinstance(got, Artifact)
    assert got.rows == 7
    assert got.size == len(data)
    assert got.sha256 == hashlib.sha256(data).hexdigest()


def test_csv_has_a_digest_and_size_but_no_row_count(tmp_path: Path) -> None:
    data = b'id,note\n1,"a\nb"\n2,c\n'
    (tmp_path / "t0.csv").write_bytes(data)

    got = _measure(tmp_path / "t0.csv")

    assert got.rows is None
    assert got.size == len(data)
    assert got.sha256 == hashlib.sha256(data).hexdigest()


def test_one_byte_change_changes_the_digest_not_the_count(tmp_path: Path) -> None:
    data = _parquet_bytes(3)
    (tmp_path / "a.parquet").write_bytes(data)
    flipped = bytearray(data)
    flipped[8] ^= 0x01  # inside the first data page, outside magic and footer
    (tmp_path / "b.parquet").write_bytes(bytes(flipped))

    first, second = _measure(tmp_path / "a.parquet"), _measure(tmp_path / "b.parquet")

    assert first.size == second.size
    assert first.sha256 != second.sha256


def test_empty_csv_is_the_empty_digest(tmp_path: Path) -> None:
    (tmp_path / "e.csv").write_bytes(b"")

    got = _measure(tmp_path / "e.csv")

    assert (got.size, got.rows) == (0, None)
    assert got.sha256 == hashlib.sha256(b"").hexdigest()


@pytest.mark.parametrize("kind", ["empty_parquet", "bad_parquet", "directory"])
def test_unmeasurable_file_refuses_without_path_text(tmp_path: Path, kind: str) -> None:
    secret = "secret-folder-name"
    folder = tmp_path / secret
    folder.mkdir()
    target = folder / "t0.parquet"
    if kind == "empty_parquet":
        target.write_bytes(b"")
    elif kind == "bad_parquet":
        target.write_bytes(b"not a parquet file at all")
    elif kind == "directory":
        target.mkdir()

    with pytest.raises(ValueError) as caught:
        _measure(target)

    assert str(caught.value) == REFUSAL
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert secret not in repr(caught.value.args)


def test_bad_descriptor_refuses_with_the_fixed_message() -> None:
    with pytest.raises(ValueError) as caught:
        measure_checkpoint(-1, "t0.parquet")

    assert str(caught.value) == REFUSAL
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_the_descriptor_stays_open_for_the_caller(tmp_path: Path) -> None:
    (tmp_path / "t0.csv").write_bytes(b"a\n")
    fd = os.open(tmp_path / "t0.csv", os.O_RDONLY)
    try:
        measure_checkpoint(fd, "t0.csv")
        assert os.fstat(fd).st_size == 2  # still open and usable
    finally:
        os.close(fd)


def _hook_after(monkeypatch: pytest.MonkeyPatch, nth: int, mutate: object) -> None:
    """Run ``mutate`` right after the ``nth`` positional read: a fixed point, no threads."""
    from decoy_engine.publication import _members

    real, calls = _members._read_at, []

    def hooked(fd: int, size: int, offset: int) -> bytes:
        got = real(fd, size, offset)
        calls.append(offset)
        if len(calls) == nth:
            mutate()  # type: ignore[operator]
        return got

    monkeypatch.setattr(_members, "_read_at", hooked)


def _refused(path: Path) -> None:
    with pytest.raises(ValueError) as caught:
        _measure(path)
    assert str(caught.value) == REFUSAL
    assert caught.value.__cause__ is None and caught.value.__context__ is None


@pytest.mark.parametrize("name", ["t0.csv", "t0.parquet"])
def test_append_between_stat_and_read_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    target = tmp_path / name
    target.write_bytes(_parquet_bytes(3) if name.endswith("parquet") else b"a,b\n1,2\n")

    def append() -> None:
        with open(target, "ab") as fh:
            fh.write(b"extra")

    _hook_after(monkeypatch, 1, append)
    _refused(target)


def test_same_size_rewrite_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "t0.csv"
    target.write_bytes(b"a,b\n1,2\n")

    def rewrite() -> None:
        with open(target, "r+b") as fh:
            fh.write(b"x,y")
        os.utime(target, ns=(1, 1))  # a coarse clock can hide the write; the rewrite is real

    _hook_after(monkeypatch, 1, rewrite)
    _refused(target)


def test_truncation_during_hashing_is_refused_and_the_process_survives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "t0.csv"
    target.write_bytes(os.urandom(3 * (1 << 20)))

    _hook_after(monkeypatch, 1, lambda: os.truncate(target, 10))
    _refused(target)


def test_parquet_footer_read_leaves_the_callers_offset(tmp_path: Path) -> None:
    (tmp_path / "t0.parquet").write_bytes(_parquet_bytes(4))
    fd = os.open(tmp_path / "t0.parquet", os.O_RDONLY)
    try:
        os.lseek(fd, 5, os.SEEK_SET)
        assert measure_checkpoint(fd, "t0.parquet").rows == 4
        assert os.lseek(fd, 0, os.SEEK_CUR) == 5
    finally:
        os.close(fd)
