"""RE1: `measure_checkpoint` measures one file with the artifact measurer `publish_unit` uses.

Plan `docs/plans/2026-12-10-1-1b-resume.md` 2.3 and slice RE1. Size, SHA-256 and the Parquet
footer row count come from `measure_members`; a CSV carries no count (`rows` is `None`), as for
a staged CSV table. A refusal carries a fixed message and no path text (classes 1 and 8).
"""

from __future__ import annotations

import hashlib
import io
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


def test_parquet_reports_size_digest_and_footer_rows(tmp_path: Path) -> None:
    data = _parquet_bytes(7)
    (tmp_path / "t0.parquet").write_bytes(data)

    got = measure_checkpoint(tmp_path / "t0.parquet")

    assert isinstance(got, Artifact)
    assert got.rows == 7
    assert got.size == len(data)
    assert got.sha256 == hashlib.sha256(data).hexdigest()


def test_csv_has_a_digest_and_size_but_no_row_count(tmp_path: Path) -> None:
    data = b'id,note\n1,"a\nb"\n2,c\n'
    (tmp_path / "t0.csv").write_bytes(data)

    got = measure_checkpoint(str(tmp_path / "t0.csv"))

    assert got.rows is None
    assert got.size == len(data)
    assert got.sha256 == hashlib.sha256(data).hexdigest()


def test_one_byte_change_changes_the_digest_not_the_count(tmp_path: Path) -> None:
    data = _parquet_bytes(3)
    (tmp_path / "a.parquet").write_bytes(data)
    flipped = bytearray(data)
    flipped[8] ^= 0x01  # inside the first data page, outside magic and footer
    (tmp_path / "b.parquet").write_bytes(bytes(flipped))

    first, second = (
        measure_checkpoint(tmp_path / "a.parquet"),
        measure_checkpoint(tmp_path / "b.parquet"),
    )

    assert first.size == second.size
    assert first.sha256 != second.sha256


def test_empty_csv_is_the_empty_digest(tmp_path: Path) -> None:
    (tmp_path / "e.csv").write_bytes(b"")

    got = measure_checkpoint(tmp_path / "e.csv")

    assert (got.size, got.rows) == (0, None)
    assert got.sha256 == hashlib.sha256(b"").hexdigest()


@pytest.mark.parametrize("kind", ["missing", "empty_parquet", "bad_parquet", "directory"])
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
        measure_checkpoint(target)

    assert str(caught.value) == REFUSAL
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert secret not in repr(caught.value.args)


def _refuses_promptly(target: Path) -> None:
    """Run in a thread: a blocking open hangs the thread, and the join times out as a failure."""
    import threading

    outcome: list[BaseException | None] = []

    def call() -> None:
        try:
            measure_checkpoint(target)
            outcome.append(None)
        except BaseException as exc:
            outcome.append(exc)

    worker = threading.Thread(target=call, daemon=True)
    worker.start()
    worker.join(timeout=10)
    assert not worker.is_alive(), "measure_checkpoint blocked"
    assert isinstance(outcome[0], ValueError) and str(outcome[0]) == REFUSAL


def test_fifo_with_no_writer_refuses_without_blocking(tmp_path: Path) -> None:
    import os

    fifo = tmp_path / "t0.parquet"
    os.mkfifo(fifo)

    _refuses_promptly(fifo)


@pytest.mark.parametrize("name", ["link.parquet", "link.csv"])
def test_leaf_symlink_is_refused_not_followed(tmp_path: Path, name: str) -> None:
    real = tmp_path / "real.parquet"
    real.write_bytes(_parquet_bytes(2))
    link = tmp_path / name
    link.symlink_to(real)

    _refuses_promptly(link)
