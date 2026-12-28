"""The digests of a parts source are of the files it reads."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from decoy_engine.errors import DecoyError
from decoy_engine.fileaccess._local import LocalDirHandle
from decoy_engine.profile import build_lazy_source
from decoy_engine.profile.parts import _listing
from tests.unit.profile import _parts_support as s


def _source(tmp_path: Path) -> tuple[Path, Any]:
    folder, _ = s.write_both(tmp_path, "t", s.table())
    return folder, build_lazy_source("t", s.descriptor(folder, parts=True))


def _expected(folder: Path) -> list[dict[str, Any]]:
    return [
        {
            "name": path.name,
            "fingerprint": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
            "size_bytes": path.stat().st_size,
        }
        for path in sorted(folder.glob("*.parquet"), key=lambda p: p.name.encode())
    ]


@pytest.mark.parametrize("facts_first", [True, False])
def test_each_part_is_listed_in_part_order_with_its_digest(
    tmp_path: Path, facts_first: bool
) -> None:
    folder, source = _source(tmp_path)
    (folder / "notes.txt").write_text("not a part")
    if facts_first:
        source.footer_facts()
    assert source.part_digests() == _expected(folder)


def _change(folder: Path, tmp_path: Path, kind: str) -> None:
    part = folder / "part-002.parquet"
    if kind == "added":
        pq.write_table(s.table(3, 900), folder / "part-009.parquet")
    elif kind == "removed":
        part.unlink()
    elif kind == "renamed":
        part.rename(folder / "part-008.parquet")
    else:
        other = tmp_path / "other"
        pq.write_table(pq.read_table(part), other)
        os.replace(other, part)


def _refused(call: Any) -> None:
    with pytest.raises(DecoyError) as caught:
        call()
    assert getattr(caught.value, "code", None) == "lazy_source_changed"


_KINDS = ["added", "removed", "renamed", "replaced"]


@pytest.mark.parametrize("kind", _KINDS)
def test_digests_of_a_set_that_changed_after_its_pin_are_refused(tmp_path: Path, kind: str) -> None:
    folder, source = _source(tmp_path)
    source.footer_facts()
    _change(folder, tmp_path, kind)
    _refused(source.part_digests)


@pytest.mark.parametrize("kind", _KINDS)
def test_a_set_changed_while_it_is_digested_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    folder, source = _source(tmp_path)
    real = hashlib.file_digest
    changed: list[int] = []

    def after_the_first(*args: Any, **kwargs: Any) -> Any:
        found = real(*args, **kwargs)
        if not changed:
            changed.append(1)
            _change(folder, tmp_path, kind)
        return found

    monkeypatch.setattr(hashlib, "file_digest", after_the_first)
    _refused(source.part_digests)


@pytest.mark.parametrize("kind", _KINDS)
def test_a_read_after_the_digests_holds_the_set_they_are_of(tmp_path: Path, kind: str) -> None:
    folder, source = _source(tmp_path)
    source.part_digests()
    _change(folder, tmp_path, kind)
    _refused(source.to_table)


def test_a_part_swapped_away_and_back_is_not_digested(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The listings before and after agree; the opened file is what gives it away."""
    folder, source = _source(tmp_path)
    source.footer_facts()
    part, aside = folder / "part-002.parquet", tmp_path / "aside"
    listing = [False]
    real_list = _listing.LocalPartsFolder.list_parts
    real_open = LocalDirHandle.open_file

    def list_parts(self: Any, access: Any) -> Any:
        listing[0] = True  # a listing opens files too: leave those alone
        try:
            return real_list(self, access)
        finally:
            listing[0] = False

    def open_file(self: Any, rel: str) -> Any:
        if not listing[0] and rel == part.name:
            part.rename(aside)
            pq.write_table(s.table(3, 900), part)
        elif not listing[0] and aside.exists():
            os.replace(aside, part)
        return real_open(self, rel)

    monkeypatch.setattr(_listing.LocalPartsFolder, "list_parts", list_parts)
    monkeypatch.setattr(LocalDirHandle, "open_file", open_file)
    _refused(source.part_digests)
