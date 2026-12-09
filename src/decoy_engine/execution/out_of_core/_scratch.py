"""Private scratch helpers the out-of-core runner uses beneath its scratch arena, and the reader
the subset stage's typed staging uses until it moves onto the arena's own."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, overload
from uuid import uuid4

import pyarrow.parquet as pq

from decoy_engine.fileaccess import (
    ScratchArena,
    ScratchDir,
    open_protected_dir,
    require_arena_host,
    scratch_native,
)
from decoy_engine.fileaccess._protected_dir import Win32Scratch

if TYPE_CHECKING:
    from decoy_engine.fileaccess._scratch import ScratchAccess


def open_private(path: Path) -> BinaryIO:
    """A writable file object over ``path``, created or truncated with mode 0600 on its own
    descriptor before any byte is written.

    Scratch files hold source values, and an inherited umask (0000 makes a path-opened writer's
    file 0666; 0777 makes it 0000) must neither widen nor zero their mode, so the mode is set on
    the descriptor rather than left to ``open(2)``'s umask-masked creation mode. The caller owns
    the returned object and closes it; a pyarrow writer handed it never does.
    """
    require_arena_host()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        return os.fdopen(fd, "wb")
    except BaseException:
        os.close(fd)
        raise


def close_private(writer: object | None, sink: BinaryIO | None) -> None:
    """Close a pyarrow writer and then the ``open_private`` sink under it (pyarrow never closes
    a file object it was handed), the sink even when the writer's close raises."""
    try:
        if writer is not None:
            writer.close()  # type: ignore[attr-defined]
    finally:
        if sink is not None:
            sink.close()


def precreate_private(path: Path) -> str:
    """``path``, created or truncated 0600 for a writer that only takes a name (DuckDB ``COPY``
    run with ``USE_TMP_FILE false``, so it writes this inode in place, never a temp file it then
    renames over it with an umask-derived mode)."""
    open_private(path).close()
    return str(path)


@overload
def scratch_arena(where: ScratchDir | Path) -> ScratchDir: ...


@overload
def scratch_arena(where: Win32Scratch) -> Win32Scratch: ...


def scratch_arena(where: ScratchDir | Win32Scratch | Path) -> ScratchDir | Win32Scratch:
    """The scratch directory a DuckDB connection spills into. Any `ScratchDir` (an arena child)
    comes back unchanged, and so does the win32 stand-in, of which the spill uses only
    `local_path()`. A caller still on a path (transition arm (c)) has
    that directory adopted: missing levels made 0700, an existing one checked, nothing owned, so
    its cleanup stays where it is. Anything else is a caller bug, refused before any disk touch."""
    # The #991 stand-in is not a ScratchDir, so it is named here; it is accepted for its path only.
    if isinstance(where, Win32Scratch):
        where.spill_path()  # refused here, before a connection, unless it is a live issued folder
        return where
    if isinstance(where, ScratchDir):
        return where
    if isinstance(where, Path):
        return ScratchArena._adopt(where)
    raise TypeError("a scratch location is a ScratchDir or a Path")


@contextlib.contextmanager
def duckdb_spill_child(temp_dir: ScratchDir | Path) -> Iterator[ScratchDir]:
    """A new child of `temp_dir` for one DuckDB build to spill into, removed on every exit.

    The name is opaque and fresh, never built from a table or column, and `create_dir` refuses an
    existing one, so a stale tree is never reused. A removal that fails reports RETAINED and is
    left for the reclaim of the arena the child sits in."""
    with contextlib.ExitStack() as stack:
        if isinstance(temp_dir, Path):  # adopted by this scope: closed with it, never reclaimed
            parent: ScratchDir = stack.enter_context(ScratchArena._adopt(temp_dir))
        else:
            parent = scratch_arena(temp_dir)
        name = f"duckdb-{uuid4().hex}"
        child = parent.create_dir(name)
        try:
            yield child
        finally:
            parent.remove_tree(name)


def read_footer(path: Path) -> pq.FileMetaData:
    """The parquet footer of a file the engine wrote, read through the scratch boundary so a
    failure leaves value-free."""
    return scratch_native(pq.read_metadata, path)


@contextlib.contextmanager
def publish_part(temp_dir: Path, stem: str, final_path: Path) -> Iterator[Path]:
    """The path of a part file of this build's own, renamed onto `final_path` on a clean exit.

    The part is made exclusively under a fresh opaque name, so a failed or concurrent build never
    touches another's file. Build the result inside the block: the rename is the last step, and
    nothing that can raise follows it. On any failure only this build's own part is unlinked, so
    an earlier file at `final_path` stays."""
    arena = scratch_arena(temp_dir)
    part_name = f"{stem}.{uuid4().hex}.part"
    part_path = temp_dir / part_name
    fd = arena.create_file(part_name)  # refuses an existing name: then nothing of ours exists
    try:
        os.close(fd)
        yield part_path
        arena.rename(part_name, final_path.name)
    except BaseException:
        part_path.unlink(missing_ok=True)
        raise


def private_dir(path: Path) -> Path:
    """``mkdir -p`` in which every level it creates is 0700, whatever the umask."""
    return open_protected_dir(path, create=True, parents=True)


def scratch_access_for(directory: Path) -> ScratchAccess:
    """The reader for files the engine wrote under `directory`, a directory it created.

    Transitional, for the Path arm of `stage_typed_sources` (the subset stage under a child of its
    stage arena), which goes when that stage passes the child itself; the reader is issued only
    by `ScratchArena.reader`."""
    with ScratchArena._adopt(directory) as adopted:  # non-owning: exit closes only its descriptor
        return adopted.reader()
