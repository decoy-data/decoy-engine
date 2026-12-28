"""A CSV source with bytes that are not text has one reason code, whichever way it is read."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.profile._csv_reader import read_csv_source, resolve_csv_dialect
from decoy_engine.profile._lazy_build import build_lazy_source

_BAD = b"mrn,name\n1,ok\n2,\xff\xfe-secret\n"


def _descriptor(path: Path) -> dict[str, Any]:
    return {"type": "file", "format": "csv", "path": str(path), "has_header": True}


def _resident(path: Path) -> None:
    read_csv_source(path, resolve_csv_dialect(_descriptor(path)), table="t")


def _chunks(path: Path) -> None:
    list(read_csv_source(path, resolve_csv_dialect(_descriptor(path)), table="t", chunksize=1))


def _lazy(path: Path) -> None:
    source = build_lazy_source("t", _descriptor(path), file_access=None)
    assert source is not None
    list(source.iter_batches(1))


@pytest.mark.parametrize("read", [_resident, _chunks, _lazy])
def test_bytes_that_are_not_text_have_one_reason_code(
    read: Callable[[Path], None], tmp_path: Path
) -> None:
    path = tmp_path / "t.csv"
    path.write_bytes(_BAD)
    with pytest.raises(ExecutionError) as caught:
        read(path)
    assert caught.value.code == reasons.runtime.SOURCE_DECODE_FAILED == "source_decode_failed"
    assert "secret" not in f"{caught.value} {caught.value!r}"
