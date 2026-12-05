"""Engine scratch as one A-4 capability: a held, owner-only directory, private under any umask.

Pattern: `cap-std` `Dir` and WASI preopens (operations relative to a held directory descriptor);
`flock(2)` on the root's open file description, the liveness lock `systemd-tmpfiles(8)` honours;
Maildir's pending-then-rename (`tmp/` then `new/`), with a marker inside proving the creator.

The arena creates nothing itself: roots and missing `under=` levels come from L0.1's allocator,
children and private files from A-4's named creators in `_output.py`. Each new descriptor is read
back with `fstat`; anything but an owner-only 0700 directory or 0600 file is refused and removed.
Creator errno failures pass through unchanged. `local_path` is the one path release; `reader()`
is the one issuer of `ScratchAccess`, a SOURCE reader confined by descriptor to one arena directory.
Named limits: a crash inside `open` leaves an empty pending directory (L4); same-user interference
(L6).
"""

from __future__ import annotations

import errno
import os
import secrets
import stat
import sys
import weakref
from collections.abc import Callable, Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager, suppress
from pathlib import Path
from typing import Any, Literal, TypeVar, overload

from decoy_engine.fileaccess import _osflags
from decoy_engine.fileaccess._component import validate_component
from decoy_engine.fileaccess._entry import is_ambient, require_ambient
from decoy_engine.fileaccess._errors import deny, guarded, guarded_iter
from decoy_engine.fileaccess._fdtree import (
    _ARENA_NAME,
    ARENA_HEX,
    ARENA_MAGIC,
    ARENA_MARKER,
    ARENA_PENDING_PREFIX,
    ARENA_PREFIX,
    ARENA_RECLAIM_PREFIX,
    _close,
    _exact_stat,
    _judge_arena,
    _prove_marker,
    _rmtree_fd,
    _same_entry,
    _write_marker,
    path_key,
)
from decoy_engine.fileaccess._output import _call, create_private_at, make_stage_dir_at
from decoy_engine.fileaccess._protected_dir import (
    ProtectedDirUnsafe,
    _allocate,
    _live_root,
    _parent_base,
    _register,
    _unregister,
    _vet_live,
    open_protected_dir,
    protected_scratch_dir,
)
from decoy_engine.fileaccess._rooted import Root, RootedFileAccess, lexical_ok
from decoy_engine.fileaccess._scratch_reports import CleanupReport, Disposition
from decoy_engine.fileaccess._stage_claim import StageClaim
from decoy_engine.fileaccess._stage_walk import StageLife, StageWalk
from decoy_engine.fileaccess._types import FileAccessUnavailable, FileRequest, FileRole
from decoy_engine.fileaccess.cleanup import CleanupLedger

if sys.platform != "win32":
    import fcntl

_PENDING_PREFIX, _MARKER, _MAGIC = ARENA_PENDING_PREFIX, ARENA_MARKER, ARENA_MAGIC
_DISPLAY = "engine.scratch"
_ISSUER = object()
T = TypeVar("T")


def _arena_supported() -> bool:
    """Whether this host can hold an arena (POSIX descriptors and `flock`)."""
    return sys.platform != "win32"


def require_arena_host() -> None:
    """Refuse, typed and before any disk touch, on a host that cannot hold an arena. Every entry
    that needs an arena operation calls it first, so a stage that opted into the stand-in still
    refuses the moment a producer reaches one."""
    if not _arena_supported():
        raise FileAccessUnavailable("the scratch arena needs a POSIX host in this release")


def _open(name: str, dir_fd: int | None = None, *, directory: bool = True) -> int:
    # Literal read-only flags at each call, so the private-file sentry can read them.
    if directory:
        return _call(
            os.open,
            name,
            flags=_osflags.RDONLY | _osflags.DIRECTORY | _osflags.NOFOLLOW | _osflags.CLOEXEC,
            dir_fd=dir_fd,
        )
    return _call(
        os.open, name, flags=_osflags.RDONLY | _osflags.NOFOLLOW | _osflags.CLOEXEC, dir_fd=dir_fd
    )


def _open_base(path: str) -> int:
    # The policy already vetted `path`, and a temp directory may be a link (macOS /tmp).
    return _call(os.open, path, flags=_osflags.RDONLY | _osflags.DIRECTORY | _osflags.CLOEXEC)


def _rename(src: str, dst: str, dir_fd: int) -> None:
    _call(os.rename, src, dst, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)


def _unlink(name: str, dir_fd: int) -> None:
    _call(os.unlink, name, dir_fd=dir_fd)


def _rmdir(name: str, dir_fd: int) -> None:
    _call(os.rmdir, name, dir_fd=dir_fd)


def _rmdir_empty_held(scope_fd: int, name: str, fd: int) -> str:
    """The empty-only fallback: judge the arena `name` under `scope_fd`, held as `fd`, and `rmdir`
    it when `_judge_arena` finds it `empty`.

    Returns `removed` after the `rmdir`, `failed` when the `rmdir` raises, or the judge's verdict
    when it keeps the directory (`dead` is for the caller's apply arm, never removed here). Nothing
    inside is opened or listed beyond the judge's own emptiness test, so a directory with contents
    is never traversed. The judge's exclusive lock stays on `fd` until the caller closes it."""
    verdict = _judge_arena(scope_fd, name, fd)
    if verdict != "empty":
        return verdict
    # No win32 guard: without `fcntl` the judge returns `lock_unavailable`, never `empty`.
    try:
        _rmdir(name, scope_fd)
    except OSError:
        return "failed"
    return "removed"


def _remove_tree_at(name: str, dir_fd: int) -> None:
    """Clear a real directory by descriptor and `rmdir` it; unlink a link or file as a leaf.

    One no-follow directory open replaces a stat then open, so nothing can be swapped in between."""
    try:
        child = _open(name, dir_fd)
    except OSError as exc:
        if exc.errno not in (errno.ELOOP, errno.ENOTDIR):
            raise
        _unlink(name, dir_fd)  # a link or a file: the target of a link is never touched
        return
    # V2-LOG: a same-user rename of the held child after open moves the directory, and the final
    # `rmdir` acts on whatever now has the name (the L6 same-user interference limit).
    try:
        # No proof: the walker judges the target itself like every directory below it.
        _rmtree_fd(child, dir_fd, None, name=name)
        _rmdir(name, dir_fd)  # before the close: a judged target's lock covers its removal
    finally:
        _close(child)


def _quietly(fn: Callable[..., object], *args: object) -> None:
    with suppress(OSError):
        fn(*args)


def _exact(fd: int, kind: int, mode: int) -> bool:
    """The descriptor is of `kind`, owned by the effective user, with exactly `mode`."""
    return _exact_stat(os.fstat(fd), kind, mode)


class _Fd:  # one descriptor, closed at most once by its arena's finalizer or the root's reclaim
    def __init__(self, fd: int) -> None:
        self.fd = fd

    def close(self) -> None:
        fd, self.fd = self.fd, -1
        if fd >= 0:
            _close(fd)


class _Root(
    StageLife
):  # what an arena tree shares, held apart from the arenas so collection can clean up
    def __init__(self, fd: int, base_fd: int, name: str, path: str, *, owning: bool) -> None:
        super().__init__()
        self.fd, self.base_fd = _Fd(fd), _Fd(base_fd)
        self.name, self.path, self.owning = name, path, owning
        self.releases = True
        self.report: CleanupReport | None = None
        self.children: list[_Fd] = []


def _require_same_dir(fd: int, base_fd: int, name: str) -> None:
    """`EBUSY` unless `name` under `base_fd`, not followed, is the directory held as `fd`."""
    if not _same_entry(base_fd, name, fd, exact=False):
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))


def _apply_arena_reclaim(fd: int, base_fd: int, name: str) -> None:
    """The one arm that removes an arena the caller holds as `fd`, named `name` under `base_fd`.

    The caller holds the arena's lock (the owner its shared lock, a sweep the judge's exclusive
    one) and keeps it until this returns and it has closed `fd`. Order: prove the marker against
    the token in `name` (`EBUSY` when it does not); clear the tree except the root marker; rename
    to the reclaim name, unless it already has it; unlink the marker; `rmdir` the reclaim name.
    The rename waits for the walk, so a walk that stops never moves a path another process may use,
    and a stop at any point leaves the final name with its marker, or the reclaim name with nothing
    else, or an empty reclaim-named directory: each of which the next sweep finishes."""
    found = _ARENA_NAME.fullmatch(name)
    if found is None or _prove_marker(fd, _MARKER, _MAGIC, ARENA_HEX) != found.group(1):
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))
    _rmtree_fd(fd, base_fd, _MARKER, keep_proof=True)
    _require_same_dir(fd, base_fd, name)  # a moved arena must not make the rename hit another entry
    if name.startswith(ARENA_PREFIX):
        _rename(name, (name := ARENA_RECLAIM_PREFIX + found.group(1)), base_fd)
    _unlink(_MARKER, fd)
    _rmdir(name, base_fd)


def _reclaim(root: _Root) -> CleanupReport:
    """Remove the arena by descriptor, then its name; any failure is RETAINED, never success."""
    if root.report is None:
        _unregister(root.path)
        failed = False
        try:
            # The shared lock is held through the final rmdir, so a sweeper's fallback sees `live`.
            _apply_arena_reclaim(root.fd.fd, root.base_fd.fd, root.name)
        except OSError:
            failed = True
        _release(root)
        retained = CleanupReport(
            disposition=Disposition.RETAINED, retained_bytes=None, retained_inodes=None
        )
        root.report = retained if failed else CleanupReport(disposition=Disposition.REMOVED)
    return root.report


def _release(root: _Root) -> None:
    """Close every descriptor of the tree; an arena that owns nothing leaves the disk as is."""
    root.end()
    for held in (*root.children, root.fd, root.base_fd):
        held.close()


def _open_dir(name: str, dir_fd: int | None = None) -> int:
    """Open a directory; a symlink or non-directory at the name is unsafe, not an I/O error."""
    try:
        return _open(name, dir_fd)
    except OSError as exc:
        if exc.errno not in (errno.ELOOP, errno.ENOTDIR):
            raise
    raise ProtectedDirUnsafe


def _mark_and_publish(fd: int, base_fd: int, pending: str) -> str:
    """Write the marker, take the shared lock, then rename to the final name; return it."""
    marker = create_private_at(fd, _MARKER)
    try:
        if not _exact(marker, stat.S_IFREG, 0o600):
            raise ProtectedDirUnsafe
        token = secrets.token_hex(8)
        _write_marker(marker, _MAGIC, token)
        fcntl.flock(fd, fcntl.LOCK_SH)
        for _ in range(8):
            try:
                _rename(pending, ARENA_PREFIX + token, base_fd)
                return ARENA_PREFIX + token
            except OSError as exc:
                if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
            token = secrets.token_hex(8)  # the marker is fixed-length, so rewrite it in place
            _write_marker(marker, _MAGIC, token)
        raise OSError(errno.EEXIST, os.strerror(errno.EEXIST))
    finally:
        _close(marker)


class ScratchArena(StageWalk, StageClaim):
    """An A-4 `StageDir` over private scratch. Children share the root's lock and finished state;
    only the opener's `reclaim()`, its `with` exit or collection of the owning root removes."""

    display = _DISPLAY
    strict = True

    def __init__(
        self,
        issuer: object,
        root: _Root,
        fd: _Fd,
        rel: tuple[str, ...],
        opener: ScratchArena | None = None,
    ) -> None:
        if issuer is not _ISSUER:
            raise FileAccessUnavailable("a scratch arena is made by ScratchArena.fresh")
        self._root = self._life = root
        self._fd = fd
        self._rel = rel
        # The opener's finalizer owns the whole tree, so a live child keeps it from collection.
        self._opener = opener
        # Only the owning root reclaims on collection; children and adopted roots only close.
        cleanup: tuple[Any, ...] = (
            (fd.close,) if rel else (_reclaim if root.owning else _release, root)
        )
        self._finalizer = weakref.finalize(self, *cleanup)

    @classmethod
    def fresh(cls, *, under: str | os.PathLike[str] | None = None) -> ScratchArena:
        """A fresh arena in the temp directory, or under `under` (ambient or a live issued root)."""
        require_arena_host()
        base = _parent_base(under)
        base_fd = _open_base(base)
        fd, pending, ours = -1, "", False
        with CleanupLedger() as ledger:  # removes the pending name if every other cleanup missed it
            try:
                pending = os.path.basename(_allocate(base, _PENDING_PREFIX, ledger))
                fd = _open_dir(pending, base_fd)
                # Not what the allocator made: change nothing on disk.
                if not _exact(fd, stat.S_IFDIR, 0o700):
                    raise ProtectedDirUnsafe
                ours = True
                final = _mark_and_publish(fd, base_fd, pending)
            except BaseException:
                if ours:
                    _quietly(_rmtree_fd, fd, base_fd, _MARKER)
                    _quietly(_rmdir, pending, base_fd)
                if fd >= 0:
                    _close(fd)
                _close(base_fd)
                raise
        root = _Root(fd, base_fd, final, os.path.join(base, final), owning=True)
        _register(root.path)
        root.releases = under is None or is_ambient()  # the release rule is fixed at open
        return cls(_ISSUER, root, root.fd, ())

    @classmethod
    def _adopt(cls, path: str | os.PathLike[str]) -> ScratchArena:
        """Transitional non-owning `Path` arm: missing levels made as `create_dir` makes them; an
        existing leaf must already be owner-only, checked and never chmodded. A path at or below a
        live issued root is taken under every policy (`open_protected_dir`'s rule); any other
        path needs the ambient policy."""
        require_arena_host()
        target = os.path.abspath(os.fspath(path))
        live = _live_root(path_key(target))
        if live is None:
            require_ambient("a scratch directory named by path")
        else:
            _vet_live(os.fspath(path), target, live)
        missing, current = [], target
        while True:  # up to the deepest existing ancestor
            try:
                fd = _open_dir(current)
                break
            except FileNotFoundError:
                if os.path.dirname(current) == current:
                    raise
            missing.append(os.path.basename(current))
            current = os.path.dirname(current)
        if not missing and not _exact(fd, stat.S_IFDIR, 0o700):
            _close(fd)
            raise ProtectedDirUnsafe
        for name in reversed(missing):
            try:
                child = _make_dir(fd, name)
            finally:
                _close(fd)
            fd = child
        adopted = _Root(fd, -1, os.path.basename(target), target, owning=False)
        return cls(_ISSUER, adopted, adopted.fd, ())

    def _check(self, *components: str, writes: bool = False) -> None:
        if self._root.finished:
            raise FileAccessUnavailable("the scratch arena is reclaimed")
        for component in components:
            validate_component(component, _DISPLAY)
        if writes and _MARKER in components:
            raise deny(_DISPLAY)  # the marker is the sweep's proof of ownership

    def _check_write(self, *components: str) -> None:
        self._check(*components, writes=True)

    def create_file(self, component: str) -> int:
        self._check(component, writes=True)
        fd = create_private_at(self._fd.fd, component)
        if not _exact(fd, stat.S_IFREG, 0o600):
            _close(fd)
            _quietly(_unlink, component, self._fd.fd)
            raise ProtectedDirUnsafe
        return fd

    def open_file(self, component: str) -> int:
        self._check(component)
        return _open(component, self._fd.fd, directory=False)

    def create_dir(self, component: str) -> ScratchArena:
        self._check(component, writes=True)
        child = _Fd(_make_dir(self._fd.fd, component))
        self._root.children.append(child)
        opener = self._opener or self
        return ScratchArena(_ISSUER, self._root, child, (*self._rel, component), opener)

    def _held_fd(self) -> int:
        return self._fd.fd

    def remove(self, component: str) -> None:
        self._check(component, writes=True)
        try:
            _unlink(component, self._fd.fd)
            return
        except (IsADirectoryError, PermissionError) as exc:
            failed = exc  # macOS refuses to unlink a directory with EPERM, Linux with EISDIR
        directory = True
        try:
            _close(_open(component, self._fd.fd))  # opens a real directory, never a link to one
        except OSError:
            directory = False
        if not directory:
            raise failed
        _rmdir(component, self._fd.fd)

    def remove_tree(self, component: str) -> CleanupReport:
        """Remove a child and everything under it; never raises `OSError`, never follows a link.

        A link or file at the name is unlinked as a leaf. A directory is cleared by descriptor and
        then removed. Any `OSError` leaves what remains and reports RETAINED, with no sizes."""
        self._check(component, writes=True)
        try:
            _remove_tree_at(component, self._fd.fd)
        except OSError:
            return CleanupReport(
                disposition=Disposition.RETAINED, retained_bytes=None, retained_inodes=None
            )
        return CleanupReport(disposition=Disposition.REMOVED)

    def rename(self, src: str, dst: str) -> None:
        self._check(src, dst, writes=True)
        _rename(src, dst, self._fd.fd)

    def local_stage_path(self) -> str:
        raise FileAccessUnavailable("a scratch arena is not a sink stage")

    def local_path(self, component: str | None = None) -> str:
        """A path for a library that takes only a path; an `under=` arena needs the ambient policy."""
        names = (component,) if component is not None else ()
        self._check(*names)
        if not self._root.releases:
            raise FileAccessUnavailable("an under= scratch arena releases paths only when ambient")
        return os.path.join(self._root.path, *self._rel, *names)

    def reader(self) -> ScratchAccess:
        """A SOURCE reader confined to this directory, on a descriptor of its own: it outlives
        this object, never the disk, since reclaim still removes what it reads."""
        self._check()
        fd = _open(".", self._fd.fd)  # a fresh open file description, never sharing the root lock
        try:
            prefix = os.path.abspath(os.path.join(self._root.path, *self._rel))
            return ScratchAccess(fd, prefix, issuer=_ISSUER)
        except BaseException:
            _close(fd)
            raise

    def reclaim(self) -> CleanupReport:
        """Remove the whole arena (opener only). A second call returns the first report."""
        if self._rel or not self._root.owning:
            raise FileAccessUnavailable("only the arena's opener reclaims it")
        report = _reclaim(self._root)
        self._finalizer.detach()
        return report

    def __enter__(self) -> ScratchArena:
        return self

    def __exit__(self, *exc: object) -> None:
        # The primary error, if any, propagates; a failed reclaim only reports RETAINED.
        self._finalizer()

    def __reduce__(self) -> tuple[object, ...]:
        raise TypeError("a scratch arena cannot be serialized; it crosses a process as its fd")


class ScratchAccess(RootedFileAccess):
    """Read-only SOURCE access beneath ONE arena directory, over a descriptor `reader()` opened.

    A source over a staged file never reaches the file system through an ambient path and cannot
    name anything outside that directory. A locator is a component, or the absolute path
    `local_path` released, whose directory prefix is stripped before the rooted lookup."""

    def __init__(self, fd: int, prefix: str, *, issuer: object) -> None:
        if issuer is not _ISSUER:
            raise TypeError("ScratchAccess is issued by ScratchArena.reader")
        self._finalizer = weakref.finalize(self, _close, fd)
        self._prefix = prefix.rstrip("/") + "/"
        super().__init__(
            [Root("scratch", fd, frozenset({FileRole.SOURCE}), frozenset({"read", "stat"}))],
            allow_portable_fallback=True,
        )

    def select(self, req: FileRequest) -> tuple[Root, str]:
        locator = req.locator
        if lexical_ok(locator):
            canonical = os.path.normpath(locator)
            if canonical.startswith(self._prefix):
                req = FileRequest(
                    req.role, req.access, canonical[len(self._prefix) :], req.field_key
                )
        return super().select(req)


def _make_dir(parent_fd: int, name: str) -> int:
    """A new 0700 child through A-4's creator, read back; refused and removed if not exact."""
    fd = make_stage_dir_at(parent_fd, name)
    if not _exact(fd, stat.S_IFDIR, 0o700):
        _close(fd)
        _quietly(_rmdir, name, parent_fd)
        raise ProtectedDirUnsafe
    return fd


@overload
def stage_scratch(
    *, under: str | os.PathLike[str] | None = ..., win32_stand_in: Literal[False] = ...
) -> AbstractContextManager[ScratchArena]: ...


@overload
def stage_scratch(
    *, under: str | os.PathLike[str] | None = ..., win32_stand_in: Literal[True]
) -> AbstractContextManager[StageScratch]: ...


@contextmanager
def stage_scratch(
    *, under: str | os.PathLike[str] | None = None, win32_stand_in: bool = False
) -> Iterator[Any]:  # the overloads above say which: an arena unless the stand-in is asked for
    """The one scratch entry for a pipeline stage: an arena under `scratch_root()` (or `under`),
    reclaimed when the block exits. A stage opens it once and hands `stage_child` directories to
    its producers, so a killed stage leaves one arena for the sweep.

    Where the arena is unavailable (win32) the call refuses with `FileAccessUnavailable`, as
    `ScratchArena.fresh` does, before it yields or makes anything. `win32_stand_in=True` is the
    opt-in for a stage that only passes the stage to `stage_child`, so it can run the work that
    needs no arena (frame-only checks, an all-resident subset). The stand-in has nothing else;
    any arena operation a producer then reaches (`ScratchArena.fresh`, `_adopt`, `open_private`)
    refuses typed through `require_arena_host`. `tests/sentry/scratch` fixes the sites."""
    if _arena_supported():
        with ScratchArena.fresh(under=under) as arena:
            yield arena
    elif win32_stand_in:
        with protected_scratch_dir(under, prefix="decoy-stage-") as root:
            yield Win32Scratch(root)
    else:
        raise FileAccessUnavailable("the scratch arena needs a POSIX host in this release")


def scratch_native(fn: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
    """Run one native call (DuckDB, pyarrow) on scratch, under every policy, value-free.

    The mapping is `_errors.guarded`'s, strict whatever the policy, by type, never by text:
    memory failures keep their class (`passes_by_type`, or rebuilt over scrubbed text by
    `resurface_scrubbed`, so `is_memory_failure` still matches), a resource-errno `OSError`
    keeps its class rebuilt errno-only, a denial passes, and anything else becomes
    `FileAccessReadError("engine.scratch")`. Each new error is raised after the `except` block,
    so neither `__context__` nor `__cause__` holds the library's text.
    """
    return guarded(_DISPLAY, True, fn, *args, **kwargs)


def scratch_native_iter(batches: Iterable[T]) -> Iterator[T]:
    """Each pull of a native batch iterator under `scratch_native`'s mapping."""
    return guarded_iter(_DISPLAY, True, batches)


def _plain(component: str) -> None:
    """Refuse any name that is not one plain component on a Windows host, where `\\` and a drive
    prefix also separate or re-root a path and an absolute name drops the root it is joined to."""
    validate_component(component, _DISPLAY)
    if "\\" in component or ":" in component:
        raise deny(_DISPLAY)


class Win32Scratch:
    """The win32 stand-in for the stage arena, until S1w removes it: one owner-only protected
    directory under the scratch root whose children are protected directories too. It offers what
    a stage hands its producers (`create_dir`, `local_path`); the protected directory's ledger
    removes the whole tree when the stage ends."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def create_dir(self, component: str) -> Win32Scratch:
        _plain(component)
        return Win32Scratch(open_protected_dir(self._root / component, create=True))

    def local_path(self, component: str | None = None) -> str:
        if component is None:
            return str(self._root)
        _plain(component)
        return str(self._root / component)


StageScratch = ScratchArena | Win32Scratch


def stage_child(stage: StageScratch, name: str) -> Path:
    """A new private child directory of `stage`, as the path the producer's library takes.

    The one place stage code gets a path, so `scratch_path_release` keeps one owner."""
    return Path(stage.create_dir(name).local_path())


__all__ = [
    "ARENA_PREFIX",
    "ScratchAccess",
    "ScratchArena",
    "StageScratch",
    "require_arena_host",
    "scratch_native",
    "scratch_native_iter",
    "stage_child",
    "stage_scratch",
]
