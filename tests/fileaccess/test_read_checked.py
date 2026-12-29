"""`read_checked` reads the descriptor it checked, also where the platform has no `pread`."""

from __future__ import annotations

import os
from pathlib import Path

from decoy_engine.fileaccess import FileRole, read_checked

# Longer than one read, so the second read must start where the first one ended.
_CONTENT = bytes(range(256)) * 1024


def _read(path: Path, seen: list[int]) -> bytes:
    return read_checked(
        FileRole.SECRET,
        str(path),
        "global_settings.mask_secret_ref",
        lambda info: seen.append(info.st_size),
    )


def test_a_regular_file_is_read_whole(tmp_path: Path) -> None:
    path = tmp_path / "key"
    path.write_bytes(_CONTENT)
    seen: list[int] = []
    assert _read(path, seen) == _CONTENT
    assert seen == [len(_CONTENT)]


def test_a_regular_file_is_read_whole_without_pread(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "key"
    path.write_bytes(_CONTENT)
    monkeypatch.delattr(os, "pread", raising=False)
    assert _read(path, []) == _CONTENT
