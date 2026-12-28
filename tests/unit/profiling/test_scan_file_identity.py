"""A scan reads one file. A CSV or Parquet file replaced between its reads is refused.

The scan reads such a file more than once and pairs the reads row by row, so a replacement
with the same number of rows is refused with `lazy_source_changed`, not paired.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution import ExecutionError
from decoy_engine.fileaccess._local import LocalHandle
from decoy_engine.profile import build_declared_source
from decoy_engine.profiling import scan_set

_BIG = 2**53


def _write(path: Path, fmt: str, base: int) -> None:
    """Three rows whose numbers depend on `base`; the Parquet one needs its second read."""
    if fmt == "csv":
        path.write_text(f"n,word\n00{base},a\n,b\n00{base + 2},c\n", encoding="utf-8")
    else:
        numbers = pa.array([_BIG + base, None, _BIG + base + 2], pa.int64())
        pq.write_table(pa.table({"n": numbers, "word": ["a", "b", "c"]}), path)


def _replace_before_second_read(
    monkeypatch: pytest.MonkeyPatch, fmt: str, replace: Callable[[], None]
) -> None:
    """Run `replace` after the typed read and before the read that is paired with it."""
    name = "_text_frames" if fmt == "csv" else "stored_integers"
    real = getattr(scan_set, name)

    def replaced_first(*args: Any, **kwargs: Any) -> Any:
        replace()
        return real(*args, **kwargs)

    monkeypatch.setattr(scan_set, name, replaced_first)


def _scan(path: Path, fmt: str, strategy: str = "full") -> Any:
    descriptor = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "csv":
        descriptor["has_header"] = True
    return scan_set.scan_sources({"t": descriptor}, strategy=strategy)


@pytest.mark.parametrize("strategy", ["full", "head", "random"])
@pytest.mark.parametrize("fmt", ["csv", "parquet"])
def test_a_file_replaced_between_the_reads_is_refused(
    fmt: str, strategy: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, other = tmp_path / f"t.{fmt}", tmp_path / f"other.{fmt}"
    _write(path, fmt, 1)
    _write(other, fmt, 5)
    _replace_before_second_read(monkeypatch, fmt, lambda: os.replace(other, path))

    with pytest.raises(ExecutionError) as refused:
        _scan(path, fmt, strategy)

    assert refused.value.code == reasons.runtime.LAZY_SOURCE_CHANGED
    assert not other.exists(), "the file was not replaced"


@pytest.mark.parametrize("fmt", ["csv", "parquet"])
def test_an_unchanged_file_is_checked_with_two_status_calls(
    fmt: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / f"t.{fmt}"
    _write(path, fmt, 1)
    calls: list[str] = []
    real = LocalHandle.stat

    def counted(handle: Any) -> os.stat_result:
        calls.append(handle.display)
        return real(handle)

    monkeypatch.setattr(LocalHandle, "stat", counted)

    (table,) = _scan(path, fmt).tables

    assert table.profile.row_count == 3
    # The reader of a CSV file asks for its status once itself; the check asks twice.
    assert len(calls) == (3 if fmt == "csv" else 2)


@pytest.mark.parametrize("fmt", ["csv", "parquet"])
def test_every_reader_of_a_declared_file_can_be_asked_for_the_check(
    fmt: str, tmp_path: Path
) -> None:
    # The scan asks the reader and skips one that cannot answer, so each real one must.
    path = tmp_path / f"t.{fmt}"
    _write(path, fmt, 1)
    descriptor: dict[str, Any] = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "csv":
        descriptor["has_header"] = True

    reader: Any = build_declared_source("t", descriptor)

    reader.unchanged_check("t", "changed")()
