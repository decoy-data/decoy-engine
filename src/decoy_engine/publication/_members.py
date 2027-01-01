"""The members of a publication unit: a writer's path and role, and how each one is measured.

Pattern: Git's tree entries, each a path under the unit root with a content hash, listed as a
closed set (a file in the stage that no member names is refused, as ``git write-tree`` refuses an
index entry it cannot hash). Parquet footer counts: https://parquet.apache.org/docs/file-format/metadata/.

A ``Member`` is a value: a relative path (one folder level per ``/``, at most
``UNIT_PATH_MAX_DEPTH`` deep) and a closed role. Every path passes the one rule in
``decoy_engine._canonical`` (``check_unit_path`` for one path, ``check_unit_paths`` for the whole
unit), the same rule the descriptor reader applies. ``measure_members`` is the only reader of
staged bytes: a ``table`` named ``*.parquet`` carries its footer row count, every other member
carries ``None``, and a file is hashed by bounded positional reads, never a mapping. The stage is
read only through ``StageDir.entries`` and ``StageDir.open_subdir``, which never follow a link.
"""

from __future__ import annotations

import errno
import hashlib
import io
import os
import stat
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from pyarrow import ArrowException

from decoy_engine._canonical import UNIT_PATH_MAX_DEPTH, attempt, check_unit_path, check_unit_paths
from decoy_engine.errors import DecoyError
from decoy_engine.fileaccess import (
    RESERVED_MEMBER_NAMES,
    STAGE_MARKER,
    StageDir,
    is_valid_component,
)
from decoy_engine.publication._descriptor import Artifact
from decoy_engine.publication._types import ROLES, Role, has_row_count

__all__ = [
    "Member",
    "check_member_paths",
    "measure_checkpoint",
    "measure_members",
    "stage_file_path",
    "stage_is_closed",
]


def stage_file_path(root: str, relpath: str) -> Path:
    """The local path of unit path `relpath` under stage `root`: a join of strings, no file-system
    call. Kept here so the delivery stage itself imports no `pathlib`."""
    return Path(root).joinpath(*relpath.split("/"))


def _one(path: object, max_depth: int = UNIT_PATH_MAX_DEPTH) -> None:
    check_unit_path(
        path,
        component_test=is_valid_component,
        reserved=RESERVED_MEMBER_NAMES,
        max_depth=max_depth,
    )


def check_member_paths(paths: Sequence[Any], message: str, *, flat: bool = False) -> None:
    """Refuse a unit's path list when any path or the whole set breaks the unit rules. ``flat``
    keeps every path to one component. The refusal is raised here, outside the spec handler,
    with the fixed ``message`` and no exception context."""

    def check(listed: Sequence[Any]) -> None:
        for path in listed:
            _one(path, 1 if flat else UNIT_PATH_MAX_DEPTH)
        check_unit_paths(listed)

    _, refused = attempt(check, paths)
    if refused is not None:
        raise ValueError(message)


@dataclass(frozen=True)
class Member:
    """One file of a unit: its path under the unit root and its role."""

    path: str
    role: Role

    def __post_init__(self) -> None:
        _, refused = attempt(_one, self.path)
        if refused is not None:
            raise ValueError("invalid path")
        if type(self.role) is not str or self.role not in ROLES:
            raise ValueError("invalid role")


def _open_dir(stage: StageDir, opened: dict[str, StageDir], parts: Sequence[str]) -> StageDir:
    """The read-only view of folder ``parts`` under ``stage``, opened once per folder."""
    directory, prefix = stage, ""
    for part in parts:
        prefix = f"{prefix}{part}/"
        if prefix not in opened:
            opened[prefix] = directory.open_subdir(part)
        directory = opened[prefix]
    return directory


_CHUNK = 1 << 20  # one bounded positional read


def _changed() -> OSError:
    """The refusal for a file that was not the one first measured: an ``OSError`` every caller of
    the measurer already refuses, with no path in it."""
    return OSError(errno.EIO, os.strerror(errno.EIO))


def _read_at(fd: int, size: int, offset: int) -> bytes:
    """One bounded positional read. A named function so a test can change the file between
    reads. The caller's file offset never moves."""
    return os.pread(fd, size, offset)


class _PositionalFile(io.RawIOBase):
    """A read-only, seekable view of ``fd`` that reads by position, so the caller's own file
    offset is left alone (a ``dup`` would share it)."""

    def __init__(self, fd: int, size: int) -> None:
        self._fd, self._size, self._pos = fd, size, 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = os.SEEK_SET) -> int:
        base = {os.SEEK_SET: 0, os.SEEK_CUR: self._pos, os.SEEK_END: self._size}[whence]
        self._pos = max(0, base + offset)
        return self._pos

    def readinto(self, buffer: Any) -> int:
        chunk = _read_at(self._fd, min(len(buffer), max(0, self._size - self._pos)), self._pos)
        buffer[: len(chunk)] = chunk
        self._pos += len(chunk)
        return len(chunk)


def _digest(fd: int, size: int) -> str:
    """SHA-256 of the first ``size`` bytes by bounded positional reads. A short read means the
    file shrank under us: refused."""
    sha256 = hashlib.sha256()
    feed = sha256.update  # a plain name: the GCS call-kwargs sentry matches methods by name
    offset = 0
    while offset < size:
        chunk = _read_at(fd, min(_CHUNK, size - offset), offset)
        if not chunk:
            raise _changed()
        feed(chunk)
        offset += len(chunk)
    return sha256.hexdigest()


def _same_file(first: os.stat_result, last: os.stat_result) -> bool:
    return (first.st_size, first.st_mtime_ns, first.st_ctime_ns) == (
        last.st_size,
        last.st_mtime_ns,
        last.st_ctime_ns,
    )


def _measure_fd(fd: int, member: Member) -> Artifact:
    """Size, SHA-256 and, for a Parquet table, the footer row count of one open file. The caller
    owns ``fd``.

    The file is hashed by bounded positional reads from the held descriptor (no mapping, so a
    truncation cannot raise ``SIGBUS``), and the footer is read the same way, without moving the
    caller's offset. The size, mtime and ctime taken first must still hold after the last read;
    a file that changed while it was measured is refused."""
    parquet = has_row_count(member.path, member.role)
    first = os.fstat(fd)
    if not stat.S_ISREG(first.st_mode) or (parquet and first.st_size == 0):  # no Parquet table
        raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))
    sha256 = _digest(fd, first.st_size)
    rows = None
    if parquet:
        reader = io.BufferedReader(_PositionalFile(fd, first.st_size))
        rows = pq.ParquetFile(reader).metadata.num_rows
    if not _same_file(first, os.fstat(fd)):
        raise _changed()
    return Artifact(
        path=member.path, role=member.role, rows=rows, sha256=sha256, size=first.st_size
    )


def _measure_one(directory: StageDir, member: Member) -> Artifact:
    """Measure one staged file, opened through ``directory`` (never through a link)."""
    fd = directory.open_file(member.path.rsplit("/", 1)[-1])
    try:
        return _measure_fd(fd, member)
    finally:
        os.close(fd)


def measure_members(stage: StageDir, members: Iterable[Member]) -> list[Artifact]:
    """Measure every member through ``stage``, folders opened without following a link."""
    opened: dict[str, StageDir] = {}
    return [
        _measure_one(_open_dir(stage, opened, member.path.split("/")[:-1]), member)
        for member in members
    ]


def measure_checkpoint(fd: int, name: str) -> Artifact:
    """Size, SHA-256 and, for a ``*.parquet`` file, the footer row count of the open file ``fd``,
    by the same measurer a publication unit uses (``_measure_fd``). ``name`` is the file's base
    name: ``*.parquet`` selects the row count, any other name carries ``rows=None``. This function
    opens nothing; the caller opens the file through its own file access and keeps ownership of
    ``fd``, which is not closed here. A file that cannot be measured (not a regular file, an
    empty or unreadable Parquet, a bad name) raises ``ValueError`` with a fixed message: no path,
    errno text or footer detail. The refusal is raised outside the handler, so no exception
    context rides with it."""
    measured: Artifact | None = None
    try:
        measured = _measure_fd(fd, Member(path=name, role="table"))
    except MemoryError:
        raise
    except (OSError, ValueError, ArrowException, DecoyError):
        measured = None
    if measured is None:
        raise ValueError("checkpoint file cannot be measured")
    return measured


def stage_is_closed(stage: StageDir, paths: Iterable[str]) -> bool:
    """Whether the stage holds exactly the declared members: every declared path a regular file
    (never a link), every folder a prefix of one, and nothing else. The stage's own marker at
    the root is the one entry no member names."""
    files = set(paths)
    folders = {"/".join(p.split("/")[:i]) for p in files for i in range(1, len(p.split("/")))}

    def walk(directory: StageDir, prefix: str) -> bool:
        for entry in directory.entries():
            path = f"{prefix}{entry.name}"
            kind = entry.kind
            if path in files or (not prefix and entry.name == STAGE_MARKER):
                if kind != "file":
                    return False
            elif path in folders:
                if kind != "dir":
                    return False
                if not walk(directory.open_subdir(entry.name), f"{path}/"):
                    return False
            else:
                return False
        return True

    return walk(stage, "")
