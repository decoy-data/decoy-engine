"""The one allocator for directories that hold Decoy's own rows (spill, staging, quarantine).

A directory made here is owner-only from its first instant: POSIX ``mkdir(0o700)`` then an
explicit ``chmod`` (the umask only narrows a mode, so the explicit call restores 0700); Windows
``CreateDirectoryW`` with a protected DACL for the current user and SYSTEM, so the directory
never exists without it. An existing directory is reused only after ``lstat`` shows a real
directory (no symlink or reparse point) owned by the current user with no group or other
access. An empty one that is too open is tightened; one that already holds files is refused,
because files written while it was open may have been read. Every failure is closed: no
fallback, no warning.

Policy stance: a caller-named path is followed only under the ambient file-access policy
(``require_ambient``). A directory ``protected_scratch_dir`` issued and has not removed, and
anything beneath it after normalization, is the engine's own and works under every policy; a
``..`` escape from it is a caller path. The set of live issued roots lives here and nowhere else.

Errors carry fixed text with no path and no OS message, and are raised outside any ``except``
block so ``__cause__`` and ``__context__`` are both ``None``. Named limits: the check and the
chmod are separate calls (a hostile same-user swap in between is out of V1 scope), and the
Windows branch is verified only by the Windows lane (L0.1w).
"""

from __future__ import annotations

import errno
import functools
import os
import re
import secrets
import stat
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from decoy_engine import reasons
from decoy_engine.errors import DecoyError
from decoy_engine.fileaccess import _osflags
from decoy_engine.fileaccess._component import plain_component
from decoy_engine.fileaccess._entry import require_ambient
from decoy_engine.fileaccess._fdtree import (
    _lstat,
    _owned,
    _raise_errno,
    has_parent_component,
    path_key,
    remove_tree,
    remove_tree_report,
)
from decoy_engine.fileaccess._scratch_reports import CleanupReport
from decoy_engine.fileaccess._types import FileAccess, FileAccessUnavailable
from decoy_engine.fileaccess.cleanup import CleanupLedger

_MODE = 0o700
_REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: junction, mount point, placeholder
_ISSUED: set[str] = set()
_LOCK = threading.Lock()
_WHAT = "a protected scratch directory"


class ProtectedDirUnsafe(DecoyError, ValueError):  # noqa: N818 - the plan names
    """An existing directory cannot be trusted, or the request itself is unusable."""

    code = reasons.runtime.SCRATCH_UNSAFE

    def __init__(self) -> None:
        super().__init__("the protected directory is not safe to use.")


class ScratchRootUnusable(FileAccessUnavailable):
    """The directory a temp variable names cannot hold scratch; the run stops, it does not fall
    back to another temp directory."""

    code = reasons.runtime.SCRATCH_ROOT_UNUSABLE


class ProtectedDirAclFailed(DecoyError, OSError):  # noqa: N818 - the plan names
    """The owner-only protection could not be applied; nothing was left behind."""

    code = reasons.runtime.SCRATCH_ACL_FAILED

    def __init__(self) -> None:
        super().__init__("the protected directory could not be made owner-only.")


# -- the issued-root registry ------------------------------------------------------------------


def _live_root(key: str) -> str | None:
    """The root this module issued (and has not removed) that holds ``key``, else None."""
    with _LOCK:
        return next((r for r in _ISSUED if key == r or key.startswith(r + os.sep)), None)


def _is_link(found: os.stat_result) -> bool:
    return bool(
        stat.S_ISLNK(found.st_mode) or getattr(found, "st_file_attributes", 0) & _REPARSE_POINT
    )


def _vet_live(raw: str, path: str, root: str) -> None:
    """Refuse a ``..`` component, and any symlink or reparse point between the issued root and
    ``path``: containment is lexical, so a planted link would otherwise lead outside the root."""
    if has_parent_component(raw):
        raise ProtectedDirUnsafe
    top = _lstat(root)  # the issued root is part of the chain: a link there leads outside it too
    if top is None:
        return
    if _is_link(top):
        raise ProtectedDirUnsafe
    current = path[: len(root)]
    for part in [p for p in path[len(root) :].split(os.sep) if p] or [""]:
        current = os.path.join(current, part) if part else current
        found = _lstat(current)
        if found is None:
            return
        if _is_link(found):
            raise ProtectedDirUnsafe


def _register(path: str | os.PathLike[str]) -> None:
    """Make ``path`` a live issued root: it and its children are the engine's own paths."""
    with _LOCK:
        _ISSUED.add(path_key(path))


def _unregister(path: str | os.PathLike[str]) -> None:
    with _LOCK:
        _ISSUED.discard(path_key(path))


def _owned_private(found: os.stat_result) -> bool:
    """Owned by the effective user with no group or other access (POSIX mode bits)."""
    return _owned(found) and not stat.S_IMODE(found.st_mode) & 0o077


# -- filesystem calls, each with OS text and context stripped ----------------------------------


def _mkdir(path: str) -> None:
    code = 0
    try:
        os.mkdir(path, _MODE)
    except OSError as exc:
        code = exc.errno or errno.EIO
    _raise_errno(code)


def _chmod_private(path: str) -> None:
    failed = False
    try:
        os.chmod(path, _MODE)
    except OSError:
        failed = True
    if failed:
        raise ProtectedDirAclFailed


def _is_empty(path: str) -> bool:
    code, names = 0, ["?"]
    try:
        names = os.listdir(path)
    except OSError as exc:
        code = exc.errno or errno.EIO
    _raise_errno(code)
    return not names


# -- checking and creating ---------------------------------------------------------------------


def _check(path: str, found: os.stat_result, *, tighten: bool) -> None:
    """Refuse anything but a real, owned, owner-only directory; tighten an empty open one."""
    reparse = getattr(found, "st_file_attributes", 0) & _REPARSE_POINT
    if stat.S_ISLNK(found.st_mode) or not stat.S_ISDIR(found.st_mode) or reparse:
        raise ProtectedDirUnsafe
    if sys.platform == "win32":
        owned, closed = _win_state(path)
    else:
        closed = _owned_private(found)
        owned = closed or _owned(found)
    if not owned:
        raise ProtectedDirUnsafe
    if closed:
        return
    if not tighten or not _is_empty(path):
        raise ProtectedDirUnsafe
    if sys.platform == "win32":
        _win_tighten(path)
    else:
        _chmod_private(path)
    again = _lstat(path)
    if again is None:
        raise ProtectedDirUnsafe
    _check(path, again, tighten=False)


def _create_level(path: str) -> None:
    """Create one missing directory, protected at creation, then check what is there."""
    if _lstat(path) is not None:
        raise OSError(errno.EEXIST, os.strerror(errno.EEXIST))
    if sys.platform == "win32":
        _win_create(path)
    else:
        _mkdir(path)
        try:
            _chmod_private(path)
        except ProtectedDirAclFailed:
            remove_tree(path)  # no half-protected directory is left behind
            raise
    made = _lstat(path)
    if made is None:
        raise ProtectedDirUnsafe
    try:
        _check(path, made, tighten=False)
    except ProtectedDirUnsafe:
        remove_tree(path)
        raise


def _make(path: str, *, parents: bool) -> None:
    levels = [path]
    if parents:
        parent = os.path.dirname(path)
        while parent != levels[-1] and _lstat(parent) is None:
            levels.append(parent)
            parent = os.path.dirname(parent)
    for level in reversed(levels):
        clash = False
        try:
            _create_level(level)
        except FileExistsError:
            clash = True  # a concurrent opener made this level; accept it if it is sound
        if clash:
            found = _lstat(level)
            if found is None:
                raise ProtectedDirUnsafe
            _check(level, found, tighten=False)


def _open(path: str, *, create: bool, parents: bool) -> None:
    found = _lstat(path)
    if found is None:
        if not create:
            raise OSError(errno.ENOENT, os.strerror(errno.ENOENT))
        _make(path, parents=parents)
        return
    _check(path, found, tighten=True)


def _authorized_path(path: str | os.PathLike[str]) -> str:
    raw = os.fspath(path)
    absolute = os.path.abspath(raw)  # every later call uses this, so the cwd cannot shift it
    root = _live_root(path_key(absolute))
    if root is None:
        require_ambient(_WHAT)
    else:
        _vet_live(raw, absolute, root)
    return absolute


# -- public API --------------------------------------------------------------------------------


def open_protected_dir(
    path: str | os.PathLike[str], *, create: bool, parents: bool = False
) -> Path:
    """A long-lived protected directory at ``path``: created, or checked and reused.

    Idempotent: a directory that passes is returned unchanged, so repeated opens do nothing. A
    caller path needs the ambient policy; a live issued root and its children do not."""
    absolute = _authorized_path(path)
    _open(absolute, create=create, parents=parents)
    return Path(absolute)


def _create_level_at(operand: str) -> str:
    """The ledger's create callable: make one protected level and return its operand."""
    _create_level(operand)
    return operand


def create_protected_dir(path: str | os.PathLike[str], *, ledger: CleanupLedger) -> Path:
    """A new protected directory at ``path``, created exclusively and recorded in ``ledger``
    before it is made: a name that already exists is refused with `ProtectedDirUnsafe` and left
    untouched, so a caller removes only what it made. The parent must exist. A caller path needs
    the ambient policy, as in `open_protected_dir`. A ``..`` component is refused before any
    rewrite can erase it, because a link followed by ``..`` leaves the lexical parent."""
    if has_parent_component(os.fspath(path)):
        raise FileAccessUnavailable("a protected directory path cannot hold a parent component.")
    absolute = _authorized_path(path)
    taken = False
    made = absolute
    try:
        made = ledger.acquire(absolute, _create_level_at)
    except FileExistsError:
        taken = True
    if taken:
        raise ProtectedDirUnsafe
    return Path(made)


def _has_path_part(prefix: str) -> bool:
    return (
        os.path.isabs(prefix)
        or os.sep in prefix
        or (os.altsep is not None and os.altsep in prefix)
        or bool(os.path.splitdrive(prefix)[0])
    )


def allocate_protected_dir(
    ledger: CleanupLedger, *, parent: str | os.PathLike[str] | None = None, prefix: str
) -> Path:
    """A fresh protected directory under ``parent`` (default: ``scratch_root()``), recorded in
    ``ledger`` before it is made. While it is held, it and its children are the engine's own
    paths: the root is registered inside the create and unregistered only once its removal is
    confirmed. The ledger removes it; a caller never does."""
    if _has_path_part(prefix):
        raise ProtectedDirUnsafe
    return Path(_allocate(_parent_base(parent), prefix, ledger, register=True))


@contextmanager
def protected_scratch_dir(
    parent: str | os.PathLike[str] | None = None, prefix: str = "decoy-"
) -> Iterator[Path]:
    """A fresh protected directory under ``parent`` (default: ``scratch_root()``),
    removed on every exit. While it is open, it and its children are the engine's own paths."""
    with CleanupLedger() as ledger:
        yield allocate_protected_dir(ledger, parent=parent, prefix=prefix)


_STAND_IN_DISPLAY = "engine.scratch"


def _create_owner_only(path: str) -> int:
    """A write descriptor for a new owner-only file. Only a Windows host has a creator (it is
    bound in the Windows block below); a POSIX stage is an arena, not a stand-in."""
    raise FileAccessUnavailable("the stand-in makes files on a Windows host only")


def _rename_child(src: str, dst: str) -> None:
    """Move one vetted child of a stand-in directory onto another name in it."""
    os.replace(src, dst)


class Win32Scratch:
    """The win32 stand-in for the stage arena, until S1w removes it: one owner-only protected
    directory under the scratch root whose children are protected directories too. It is a
    `ScratchDir`; the stage's opener (`scope=True`) is also its `ScratchScope`. `reclaim` removes
    the tree and reports. Opener, children and readers share one state, so none works after it."""

    display = _STAND_IN_DISPLAY
    strict = True

    def __init__(
        self,
        root: Path,
        *,
        scope: bool = False,
        state: list[Any] | None = None,
        top: str | None = None,
    ) -> None:
        self._root, self._scope = root, scope
        # The issued directory every child chain is vetted from, so a swapped middle level is seen.
        self._top = os.path.abspath(root) if top is None else top
        self._state: list[Any] = [None] if state is None else state  # [the final report]

    def _live(self) -> bool:
        return self._state[0] is None

    def _use(self, component: object) -> str:
        """The path of one plain child, once the shared scope is live."""
        if not self._live():
            raise FileAccessUnavailable("the scratch scope is reclaimed")
        plain_component(component, _STAND_IN_DISPLAY)
        return str(self._root / str(component))

    def create_dir(self, component: str) -> Win32Scratch:
        made = open_protected_dir(self._use(component), create=True)
        return Win32Scratch(made, state=self._state, top=self._top)

    def create_file(self, component: str) -> int:
        path = self._use(component)
        _vet_live(component, path, self._top)
        return _create_owner_only(path)

    def local_path(self, component: str | None = None) -> str:
        if component is None and self._live():
            return str(self._root)
        return self._use(component)

    def remove_tree(self, component: str) -> CleanupReport:
        path = self._use(component)
        # The directory chain only: a link at the leaf is removed as a leaf and reports RETAINED.
        _vet_live("", str(self._root), self._top)
        return remove_tree_report(path)

    def rename(self, src: str, dst: str) -> None:
        # Containment is lexical, so each name's chain from the root is vetted for a link first.
        paths = (self._use(src), self._use(dst))
        for raw, path in zip((src, dst), paths, strict=True):
            _vet_live(raw, path, self._top)
        _rename_child(*paths)

    def reader(self) -> FileAccess:
        from decoy_engine.fileaccess._rooted import LiveDirAccess

        if not self._live():
            raise FileAccessUnavailable("the scratch scope is reclaimed")
        return LiveDirAccess(str(self._root), self._live)

    def reclaim(self) -> CleanupReport:
        if not self._scope:
            raise FileAccessUnavailable("only the stage's opener reclaims it")
        if self._live():
            self._state[0] = remove_tree_report(str(self._root))
        return self._state[0]


def scratch_root() -> Path:
    """The one directory every engine scratch root goes under, and the one the disk cap measures.

    The first non-empty temp variable (stdlib order: TMPDIR, TEMP, TMP) is the choice; lower ones
    are ignored. It must take a private directory, or the run stops: no silent move to another
    temp directory. With none set it is ``tempfile.gettempdir()``. Messages name the variable
    only."""
    chosen = (
        ("TMPDIR", os.environ.get("TMPDIR")),
        ("TEMP", os.environ.get("TEMP")),
        ("TMP", os.environ.get("TMP")),
    )
    for name, value in chosen:
        if value:
            path = _absolute(value)  # a removed cwd must not leak its text or look like discovery
            if path is not None and _takes_a_directory(path):
                return Path(path)
            raise ScratchRootUnusable(f"the directory named by {name} cannot hold scratch files.")
    return Path(tempfile.gettempdir())


def _absolute(value: str) -> str | None:
    failed = False
    try:
        path = os.path.abspath(value)
    except OSError:  # the exception names the cwd: keep nothing of it
        failed = True
    return None if failed else path


def _takes_a_directory(base: str) -> bool:
    """Whether a protected directory can be made under ``base``; the probe is removed, and the
    confirmed removal is the verdict (a parent that allows create but denies delete would gain
    one directory per call)."""
    try:
        with CleanupLedger() as ledger:
            probe = _allocate(base, ".decoy-probe-", ledger)
            return ledger.remove(probe)
    except (OSError, ProtectedDirUnsafe):
        return False


def _parent_base(parent: str | os.PathLike[str] | None) -> str:
    """The directory a fresh root goes under: ``scratch_root()``, or ``parent`` after the
    policy check (a live issued root is accepted under every policy), made if it is missing."""
    if parent is None:
        return str(scratch_root())
    base = _authorized_path(parent)
    if _lstat(base) is None:
        _make(base, parents=True)
    return base


def _creator(candidate: str, register: bool) -> Callable[[str], str]:
    def create(operand: str) -> str:
        _create_level(operand)
        if register:  # inside the create, so a recorded root is never unregistered unseen
            _register(candidate)
        return candidate

    return create


def _allocate(base: str, prefix: str, ledger: CleanupLedger, *, register: bool = False) -> str:
    """Create a fresh protected directory ``prefix`` plus a random token under ``base``, recorded
    in ``ledger`` first. With ``register`` it also counts as an issued root until its removal is
    confirmed."""
    for _ in range(8):
        candidate = os.path.join(base, prefix + secrets.token_hex(8))
        release = functools.partial(_unregister, candidate) if register else None
        try:
            return ledger.acquire(candidate, _creator(candidate, register), on_release=release)
        except FileExistsError:
            pass  # a rival took this token: try the next
    raise OSError(errno.EEXIST, os.strerror(errno.EEXIST))


# -- Windows: owner-only DACL at creation, read back for reuse ---------------------------------

if sys.platform == "win32":  # pragma: no cover - exercised only on the Windows lane (L0.1w)
    import ctypes
    from ctypes import wintypes

    _SDDL_REVISION, _SE_FILE_OBJECT, _DACL, _OWNER = 1, 1, 0x4, 0x1
    _PROTECTED_DACL = 0x80000000
    _ACE = re.compile(r"\(([^)]*)\)")
    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.LocalFree.argtypes = [ctypes.c_void_p]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p]
    _adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]

    class _SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("nLength", wintypes.DWORD),
            ("lpSecurityDescriptor", ctypes.c_void_p),
            ("bInheritHandle", wintypes.BOOL),
        ]

    def _token_sid(kind: int) -> str:
        """The string SID of the process token's user (kind 1) or default owner (kind 4)."""
        token, size = wintypes.HANDLE(), wintypes.DWORD()
        if not _adv.OpenProcessToken(_k32.GetCurrentProcess(), 0x8, ctypes.byref(token)):
            raise ProtectedDirAclFailed
        try:
            _adv.GetTokenInformation(token, kind, None, 0, ctypes.byref(size))
            buf = ctypes.create_string_buffer(size.value)
            if not _adv.GetTokenInformation(token, kind, buf, size, ctypes.byref(size)):
                raise ProtectedDirAclFailed
            sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            text = wintypes.LPWSTR()
            if not _adv.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
                raise ProtectedDirAclFailed
            out = text.value or ""
            _k32.LocalFree(text)
            return out
        finally:
            _k32.CloseHandle(token)

    def _descriptor() -> ctypes.c_void_p:
        sddl = f"D:P(A;OICI;FA;;;{_token_sid(1)})(A;OICI;FA;;;SY)"
        sd = ctypes.c_void_p()
        if not _adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, _SDDL_REVISION, ctypes.byref(sd), None
        ):
            raise ProtectedDirAclFailed
        return sd

    def _win_create(path: str) -> None:
        sd = _descriptor()
        try:
            attrs = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), sd, False)
            if not _k32.CreateDirectoryW(path, ctypes.byref(attrs)):
                exists = ctypes.get_last_error() in (80, 183)  # file / already exists
                _raise_errno(errno.EEXIST if exists else errno.EACCES)
        finally:
            _k32.LocalFree(sd)

    def _win_create_file(path: str) -> int:
        """Create a new file that never exists without the owner-and-SYSTEM descriptor; return a
        binary-mode write descriptor (no newline translation of Arrow or Parquet bytes)."""
        import msvcrt

        sd = _descriptor()
        try:
            attrs = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), sd, False)
            _k32.CreateFileW.restype = wintypes.HANDLE
            handle = _k32.CreateFileW(
                path, 0x40000000, 0, ctypes.byref(attrs), 1, 0x80, None
            )  # GENERIC_WRITE, no sharing, CREATE_NEW, FILE_ATTRIBUTE_NORMAL
            if handle in (None, wintypes.HANDLE(-1).value):
                exists = ctypes.get_last_error() in (80, 183)  # file / already exists
                _raise_errno(errno.EEXIST if exists else errno.EACCES)
            try:
                return msvcrt.open_osfhandle(handle, _osflags.WRONLY)
            except OSError:
                _k32.CloseHandle(handle)
                raise
        finally:
            _k32.LocalFree(sd)

    _create_owner_only = _win_create_file  # the Windows creator `Win32Scratch` uses

    def _win_tighten(path: str) -> None:
        sd = _descriptor()
        try:
            present, defaulted, dacl = wintypes.BOOL(), wintypes.BOOL(), ctypes.c_void_p()
            found = _adv.GetSecurityDescriptorDacl(
                sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
            )
            flags = _DACL | _PROTECTED_DACL
            if not found or _adv.SetNamedSecurityInfoW(
                path, _SE_FILE_OBJECT, flags, None, None, dacl, None
            ):
                raise ProtectedDirAclFailed
        finally:
            _k32.LocalFree(sd)

    def _win_state(path: str) -> tuple[bool, bool]:
        """(owned by this user, DACL protected and exactly this user plus SYSTEM)."""
        sd, text = ctypes.c_void_p(), wintypes.LPWSTR()
        if _adv.GetNamedSecurityInfoW(
            path, _SE_FILE_OBJECT, _OWNER | _DACL, None, None, None, None, ctypes.byref(sd)
        ):
            raise ProtectedDirAclFailed
        try:
            if not _adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                sd, _SDDL_REVISION, _OWNER | _DACL, ctypes.byref(text), None
            ):
                raise ProtectedDirAclFailed
            sddl = text.value or ""
            _k32.LocalFree(text)
        finally:
            _k32.LocalFree(sd)
        me = _token_sid(1)
        owner = re.match(r"O:([^GD:]+)", sddl)
        owned = owner is not None and owner.group(1) in {me, _token_sid(4)}
        dacl = sddl.partition("D:")[2]
        aces = {tuple(a.split(";")) for a in _ACE.findall(dacl)}
        want = {("A", "OICI", "FA", "", "", me), ("A", "OICI", "FA", "", "", "SY")}
        return owned, dacl.startswith("P") and aces == want
