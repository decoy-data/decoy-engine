"""Descriptor primitives shared by publication stages, scratch arenas and their reclaim.

A leaf module: standard library, `_osflags` and the `_mountinfo` foundation only, so
`_output.py`, `_local_chain.py`, `_scratch.py` and the reclaimer can all import it without a cycle, and `fcntl` is optional, so the package still
imports where it is missing.

Patterns: the liveness lock `systemd-tmpfiles(8)` honours (an owner holds a shared BSD `flock` on
its directory for its whole life; a cleaner needs an exclusive one); CPython's `_rmtree_safe_fd`
and Rust's post-CVE-2022-21658 `remove_dir_all` (`openat(O_NOFOLLOW|O_DIRECTORY)` and `unlinkat`
relative to a held descriptor, so no planted link is followed); and an interior marker that proves
the creator, as the F25 arena does. Tree removal also stops at a mount (see "Mount detection" below).
"""

from __future__ import annotations

import contextlib
import errno
import os
import re
import shutil
import stat
import sys
from typing import Any

from decoy_engine._mountinfo import parse_record, records
from decoy_engine.fileaccess import _osflags
from decoy_engine.fileaccess._scratch_reports import CleanupReport, Disposition

try:
    import fcntl
except ImportError:  # win32 has no fcntl: the lock is skipped there
    fcntl = None  # type: ignore[assignment]

_DIR_FLAGS = _osflags.RDONLY | _osflags.DIRECTORY | _osflags.NOFOLLOW | _osflags.CLOEXEC
STAGE_MARKER = ".decoy-publication-stage"  # F26 G1(d) proof, kept in a bound unit as metadata
DESCRIPTOR_NAME = "_decoy_publication.json"  # the publication descriptor, a member of every unit
# Names a table may not take inside a publication directory. The one source for every check.
RESERVED_MEMBER_NAMES = frozenset({DESCRIPTOR_NAME, STAGE_MARKER})
STAGE_MAGIC = b"decoy-publication-stage-v1:"
STAGE_HEX = "[0-9a-f]{12}"  # the token_hex(6) a stage name carries
STAGE_PENDING_PREFIX = "._decoy_publication_pending_"
STAGE_RECLAIM_PREFIX = "._decoy_publication_reclaim_"
# The one registry of output stage prefixes: a closed label picks a prefix. `_output` re-exports it.
STAGE_PREFIX: dict[str, str] = {
    "table_sink": "_decoy_stage_",
    "quarantine": "_decoy_quarantine_stage_",
    "quarantine_direct": "_decoy_quarantine_stage_",
    "isolated": "_decoy_isolated_stage_",
    "subset": "_decoy_subset_stage_",
    "vault": "_decoy_vault_stage_",
    "pack": "_decoy_pack_stage_",
    "publication": STAGE_PENDING_PREFIX,
    "delivery_slots": "._decoy_delivery_slots_",
    "pointer": "._decoy_pointer_stage_",
}
# Scratch arena names and proof. The one place that spells them; `_scratch.py` imports them.
ARENA_PREFIX = "decoy-arena-v1-"
ARENA_RECLAIM_PREFIX = "._decoy_arena_reclaim_"
ARENA_PENDING_PREFIX = "decoy-arena-pending-"
ARENA_MARKER = ".decoy-arena"
ARENA_MAGIC = b"decoy-arena-v1:"
ARENA_HEX = "[0-9a-f]{16}"  # the token_hex(8) an arena name carries
# A directory with one of these names is an engine directory the walker may not empty on its own.
# Every stage prefix the engine creates is reserved, so a new label is retained by default.
_RESERVED_PREFIXES = (
    ARENA_PREFIX,
    ARENA_RECLAIM_PREFIX,
    ARENA_PENDING_PREFIX,
    STAGE_RECLAIM_PREFIX,
    *sorted(set(STAGE_PREFIX.values())),
)
_ARENA_NAME = re.compile(
    f"(?:{re.escape(ARENA_PREFIX)}|{re.escape(ARENA_RECLAIM_PREFIX)})({ARENA_HEX})"
)
# Longer than any magic plus token plus newline: a read of this size that fills it is not a marker.
_MARKER_MAX = 128


def stage_entries(handle: Any) -> list[str]:
    """The sorted entry names of a publication stage, without its reserved marker.

    The one place that knows the marker is not content: a caller that checks what a stage holds
    lists through here, so the marker never reads as an extra file."""
    return sorted(entry.name for entry in handle.entries() if entry.name != STAGE_MARKER)


def _close(fd: int) -> None:
    with contextlib.suppress(OSError):
        os.close(fd)


def _owned(found: os.stat_result) -> bool:
    """`found` is owned by the effective user: the one owner test of the descriptor leaf, its
    reclaimer and the protected-directory check. The test is the capability itself: a platform
    without `os.geteuid` (win32) has no owner uid, so nothing there is owned."""
    geteuid = getattr(os, "geteuid", None)
    return geteuid is not None and found.st_uid == geteuid()


def _exact_stat(found: os.stat_result, kind: int, mode: int) -> bool:
    """`found` is of file type `kind`, owned by the effective user, with exactly `mode`."""
    same = stat.S_IFMT(found.st_mode) == kind and stat.S_IMODE(found.st_mode) == mode
    return same and _owned(found)


def _checked_fd(fd: int, kind: int, mode: int, *undo: Any) -> bool:
    """`fd` just opened passes `_exact_stat`. When the check fails or raises, the descriptor is
    closed and `undo[0](*undo[1:])`, which removes only the name this call made, runs quietly."""
    ok = False
    try:
        ok = _exact_stat(os.fstat(fd), kind, mode)
    finally:
        if not ok:
            _close(fd)
            if undo:
                with contextlib.suppress(OSError):
                    undo[0](*undo[1:])
    return ok


def hold_stage_lock(fd: int) -> bool:
    """Take the owner's shared liveness lock on a stage directory and keep it until `fd` closes.

    Blocking: a cleaner that holds the exclusive lock first is waited for. `EINTR` is retried.
    Any other `OSError` returns False and the caller carries on unlocked: the errno set differs
    by platform and filesystem, and a lock that cannot be taken must not fail a run."""
    if fcntl is None:
        return False
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
        except InterruptedError:
            continue
        except OSError:
            return False
        return True


def _write_marker(fd: int, magic: bytes, token: str) -> None:
    """Write `magic`, the token and a newline at offset 0 of an open private marker file."""
    if os.pwrite(fd, data := magic + token.encode("ascii") + b"\n", 0) != len(data):
        raise OSError(errno.EIO, os.strerror(errno.EIO))


def prove_stage(stage_fd: int) -> str | None:
    """The token of a valid publication stage marker in `stage_fd`, or None."""
    return _prove_marker(stage_fd, STAGE_MARKER, STAGE_MAGIC, STAGE_HEX)


def _prove_marker(dir_fd: int, name: str, magic: bytes, token_pattern: str) -> str | None:
    """The token of a valid marker `name` under `dir_fd`, or None.

    Valid means: opened without following a link, a regular file owned by the effective user with
    mode exactly 0600, and content exactly `magic`, a token matching `token_pattern`, and one
    newline. Any `OSError` is None; nothing is raised and nothing is changed. Always None on
    win32, where no stage is marked and `_open_leaf` refuses."""
    try:
        fd = _open_leaf(name, dir_fd)
    except OSError:
        return None
    try:
        if not _exact_stat(os.fstat(fd), stat.S_IFREG, 0o600):
            return None
        data = os.pread(fd, _MARKER_MAX, 0)
    except OSError:
        return None
    finally:
        _close(fd)
    pattern = re.escape(magic) + b"(" + token_pattern.encode("ascii") + b")\n"
    found = re.fullmatch(pattern, data)
    return found.group(1).decode("ascii") if found else None


def _keep_memory_errors(function: Any, path: str, error: Any) -> None:
    """`rmtree`'s error hook: a filesystem error (`OSError`) is ignored, anything else is raised.
    The hook receives an exception on 3.12 and later and an `exc_info` tuple before that."""
    exc = error[1] if isinstance(error, tuple) else error
    if not isinstance(exc, OSError):
        raise exc


def remove_tree(path: str | os.PathLike[str]) -> None:
    """Best-effort removal of a directory tree that never hides a `MemoryError`.

    `shutil.rmtree(..., ignore_errors=True)` swallows every `Exception` its helpers raise on
    Python 3.10 and 3.11, so a memory error during cleanup would end a run as a success. Ordinary
    filesystem errors stay ignored. Guarded by tests/sentry/defects/memory_boundary."""
    hook: dict[str, Any] = {
        "onexc" if sys.version_info >= (3, 12) else "onerror": _keep_memory_errors
    }
    shutil.rmtree(path, **hook)


# -- no-follow lookups and confirmed removal (the cleanup ledger's leaf operations) -----------

OBSERVED_REMOVED = "removed"  # the name is confirmed absent
OBSERVED_PENDING = "pending"  # the name is present, a dangling link included
OBSERVED_UNKNOWN = "unknown"  # the lookup failed, or nothing was observed yet


def path_key(path: str | os.PathLike[str]) -> str:
    """The lexical key of the issued-root registry: normalized absolute path."""
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def _raise_errno(code: int) -> None:
    if code:
        raise OSError(code, os.strerror(code))


def _lstat(path: str) -> os.stat_result | None:
    """`os.lstat` that returns None on absence and raises an errno-only `OSError` otherwise.

    The error is raised outside the handler, so it carries no path, OS text or context."""
    code, found = 0, None
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        pass
    except OSError as exc:
        code = exc.errno or errno.EIO
    _raise_errno(code)
    return found


def has_parent_component(raw: str) -> bool:
    """Whether `raw` holds a `..` component. Checked on the raw text, before any normalization
    can erase it (a link followed by `..` leaves the lexical parent)."""
    return ".." in raw.replace("\\", "/").split("/")


def _physical_parent(parent: str) -> tuple[str, tuple[int, int]]:
    """The physical absolute directory `parent` names, with its `(st_dev, st_ino)`.

    The one parent resolution of acquisition, lookup, retry and local stage creation: it
    resolves every link once, so the operand later joined to a leaf names the same directory
    the identity was taken from. Filesystem errors are errno-only and raised outside the handler."""
    code, physical, ident = 0, "", (0, 0)
    try:
        physical = os.path.realpath(parent, strict=True)
        found = os.stat(physical)
        ident = (found.st_dev, found.st_ino)
    except OSError as exc:
        code = exc.errno or errno.EIO
    _raise_errno(code)
    return physical, ident


def observe(path: str) -> str:
    """One no-follow observation of `path`: removed (absent), pending (present) or unknown."""
    try:
        return OBSERVED_PENDING if _lstat(path) is not None else OBSERVED_REMOVED
    except OSError:
        return OBSERVED_UNKNOWN


def remove_confirmed(path: str, *, record: Any = None) -> bool:
    """Remove the tree at `path`, then prove it gone with one no-follow lookup.

    True only when the lookup shows absence. A name still present, a lookup error or a removal
    `OSError` returns False so the caller keeps ownership and retries; anything else (a
    `MemoryError`, an interrupt) propagates. When `record` is given, the outcome is stored on its
    `observation` attribute before the boolean is returned, so a caller reads evidence from the
    attempt and never looks the path up again. A symlink at `path` is not followed:
    `shutil.rmtree` refuses it, the lookup sees it present, and it stays as residue."""
    outcome = OBSERVED_UNKNOWN
    try:
        remove_tree(path)
        outcome = observe(path)
    except OSError:
        outcome = OBSERVED_UNKNOWN
    if record is not None:
        record.observation = outcome
    return outcome == OBSERVED_REMOVED


def remove_tree_report(path: str) -> CleanupReport:
    """`remove_confirmed` as a report: REMOVED only when a no-follow lookup proves the name gone,
    else RETAINED with no sizes, so a failed removal is never success. A file or a link at the
    name stays (`shutil.rmtree` refuses it); the owner's final reclaim clears it."""
    if remove_confirmed(path):
        return CleanupReport(disposition=Disposition.REMOVED)
    return CleanupReport(
        disposition=Disposition.RETAINED, retained_bytes=None, retained_inodes=None
    )


# Mount detection. Patterns: coreutils `rm --one-file-system` and gnulib `fts` (`FTS_XDEV`) skip any
# entry whose `st_dev` differs from its parent's; CPython's `shutil.rmtree` does no mount test and
# relies on `rmdir` failing `EBUSY` on the mount point, which comes only after the contents are
# gone. A bind mount from the same filesystem keeps `st_dev`, so the device test alone misses it.
# On Linux `/proc/self/mountinfo` is read once per removal and the `(st_dev, st_ino)` of every
# mount point under the held directory is kept; a directory whose identity is in that set is a
# mount root whatever its device. The table is required there: when it cannot be read, parsed,
# or matched to the held directory, or a listed mount point cannot be stat'ed, the removal fails
# with `EBUSY` before anything is touched (fail closed). macOS has no same-device bind mount
# (a firmlink or FUSE mount reports its own device), so the device test is the whole check
# there. Any other POSIX host has no known table and fails closed. A mount made after the table
# is read is not seen; that needs privilege and is outside the V1 threat model of accidental
# leaks.
_HOST = sys.platform
_LINUX = _HOST.startswith("linux")
_DEVICE_ONLY = _HOST == "darwin"
_MOUNTINFO = "/proc/self/mountinfo"
_PROC_FD = "/proc/self/fd/"
_MOUNTINFO_MAX = 4 * 1024 * 1024  # a mount table is a few KiB; this bounds a hostile one


def _undiscoverable() -> OSError:
    return OSError(errno.EBUSY, os.strerror(errno.EBUSY))


def _open_leaf(name: str, dir_fd: int | None = None) -> int:
    """Open a regular file read-only without following a final link: a marker under a held
    directory, or the fixed kernel path of the mount table. The one such opener of this leaf.
    `ENOSYS` on win32, which has neither."""
    if not _osflags.WINDOWS:
        return os.open(
            name,
            _osflags.RDONLY | _osflags.NOFOLLOW | _osflags.NONBLOCK | _osflags.CLOEXEC,
            dir_fd=dir_fd,
        )
    raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS))


def _read_mount_table() -> str:
    """The whole mount table; `EBUSY` when it is larger than `_MOUNTINFO_MAX`."""
    fd = _open_leaf(_MOUNTINFO)
    try:
        chunks: list[bytes] = []
        size = 0
        while chunk := os.read(fd, 65536):
            chunks.append(chunk)
            size += len(chunk)
            if size > _MOUNTINFO_MAX:
                raise _undiscoverable()
    finally:
        _close(fd)
    return os.fsdecode(b"".join(chunks))


def _path_identity(path: str) -> tuple[int, int]:
    """`(st_dev, st_ino)` of a kernel-reported absolute path."""
    found = os.stat(path)
    return found.st_dev, found.st_ino


def _mount_roots(dir_fd: int) -> frozenset[tuple[int, int]]:
    """`(st_dev, st_ino)` of each mount root at or under the directory held by `dir_fd`.

    Empty on macOS, where the device test is enough. Elsewhere any failure to discover the
    mounts raises `OSError` (`EBUSY` for a malformed or oversized table, a path that is not the
    held directory, or a host without a table), so the caller keeps the tree."""
    if _DEVICE_ONLY:
        return frozenset()
    if not _LINUX:
        raise _undiscoverable()
    held = os.fstat(dir_fd)
    base = os.readlink(f"{_PROC_FD}{dir_fd}")
    # The link text must name the held directory itself: a deleted or unreachable directory
    # (" (deleted)", a path outside this root) gives no prefix to match mounts against.
    if not base.startswith("/") or _path_identity(base) != (held.st_dev, held.st_ino):
        raise _undiscoverable()
    prefix = base.rstrip("/") + "/"
    found: set[tuple[int, int]] = set()
    seen = 0
    for line in records(_read_mount_table()):
        record = parse_record(line)
        if record is None:
            raise _undiscoverable()
        seen += 1
        if record.mountpoint == base or record.mountpoint.startswith(prefix):
            found.add(_path_identity(record.mountpoint))
    if not seen:
        # A real table always lists the root mount; an empty one would hide every mount below.
        raise _undiscoverable()
    return frozenset(found)


_MAX_TREE_DEPTH = 128  # open descriptors one removal may hold at once: a deeper tree is retained


def _mount_guard(fd: int, parent_dev: int, mounts: frozenset[tuple[int, int]]) -> os.stat_result:
    """`fstat` of a directory about to be cleared; `EBUSY` when it is a mount boundary.

    A mount boundary is a device other than its parent's (`rm --one-file-system`) or an identity
    in the mount table (a same-device bind mount). Nothing under it has been touched yet."""
    found = os.fstat(fd)
    if found.st_dev != parent_dev or (found.st_dev, found.st_ino) in mounts:
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))
    return found


def _marker_inode(fd: int, proof: str) -> int:
    """The inode of the marker `proof` under `fd`, not followed."""
    leaf = _open_leaf(proof, fd)
    try:
        return os.fstat(leaf).st_ino
    finally:
        os.close(leaf)


def _listing(fd: int, proof: str | None, skip_inode: int | None = None) -> list[tuple[str, bool]]:
    """`(name, is a real directory)` of each entry, in the order the walk pops them (from the
    end). The entry named `proof` is put first, so it is removed after everything else.

    A non-directory entry whose inode is `skip_inode` is left out: it is the marker the caller
    keeps, matched by identity, not spelling. A case-insensitive volume lists the marker as
    `.DECOY-ARENA` while the proof looked up the lowercase name; a name compare would then
    unlink the marker mid-walk."""
    with os.scandir(fd) as listing:
        found = [
            (e.name, e.is_dir(follow_symlinks=False))
            for e in listing
            if skip_inode is None or e.is_dir(follow_symlinks=False) or e.inode() != skip_inode
        ]
    if proof is not None:
        found.sort(key=lambda entry: entry[0] != proof)
    return found


def _stored_name(parent_fd: int, fd: int) -> str:
    """The name under `parent_fd` that is stored for the directory held as `fd`.

    A caller's spelling does not count: a case-insensitive or normalizing volume opens the same
    directory under many spellings, and only the stored one is tested against the reserved names.
    The entry is found by `(st_dev, st_ino)`, not followed. No entry, or more than one, is `EBUSY`."""
    held = os.fstat(fd)
    with os.scandir(parent_fd) as listing:
        found = [
            e.name
            for e in listing
            if (st := e.stat(follow_symlinks=False)).st_ino == held.st_ino
            and st.st_dev == held.st_dev
        ]
    if len(found) != 1:
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))
    return found[0]


def _admit(parent_fd: int, name: str, fd: int, entries: list[tuple[str, bool]]) -> None:
    """Let the walk empty directory `name` only when it is plain or a dead arena; else `EBUSY`.

    Plain means no reserved prefix and no arena marker in its listing. A reserved directory is
    admitted only when `_judge_arena` finds it `dead` or `empty`; that judge's lock stays held
    until `fd` closes. A free lock alone never admits a directory: only an arena has the
    property that a free lock means its owner is gone."""
    # Casefolded too: belt and braces next to the stored-name rule, and a case-folded directory
    # that really is another directory (a case-sensitive volume) stays reserved.
    reserved = name.casefold().startswith(_RESERVED_PREFIXES) or any(
        n == ARENA_MARKER for n, _ in entries
    )
    if reserved and _judge_arena(parent_fd, name, fd) not in ("dead", "empty"):
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))


def _rmtree_fd(
    dir_fd: int,
    parent_fd: int,
    proof: str | None,
    *,
    name: str | None = None,
    keep_proof: bool = False,
) -> None:
    """Remove everything beneath `dir_fd` without following any link or crossing a mount.

    One iterative walk holds an explicit stack of descriptors, at most `_MAX_TREE_DEPTH`, so no
    tree depth reaches the interpreter's recursion limit. Every directory, `dir_fd` itself
    included, is tested by `_mount_guard` after it is opened and before anything under it is
    listed, so no entry beneath a mount is removed. `parent_fd` is the held parent of `dir_fd`,
    whose device the root is compared with.

    Exactly one of `proof` and `name` is given (`EINVAL` otherwise). `proof` names the marker at
    the root of the caller's own tree (a stage or an arena marker): the caller made it or proved it
    dead, so the root is not judged, and the marker goes last, so a removal stopped part way leaves
    the proof a later reclaim needs. `keep_proof` leaves that root marker in place, for a caller
    that renames the root and unlinks the marker itself (`_scratch._apply_arena_reclaim`); it needs
    a `proof`. `name` is the root's name under `parent_fd`, for a caller
    with no proof: the root is judged like any directory below it. Every directory but an own
    root is admitted by `_admit` before one entry of it is removed, and is listed with the arena
    marker last. A limit, a mount, mounts that cannot be discovered or a directory that is not
    admitted raise `OSError` (`EMFILE`, `EBUSY`) for the caller to report as retained. A no-op on
    win32."""
    if (proof is None) == (name is None) or (keep_proof and proof is None):
        raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))
    if not _osflags.WINDOWS:
        mounts = _mount_roots(dir_fd)
        root_dev = _mount_guard(dir_fd, os.fstat(parent_fd).st_dev, mounts).st_dev
        # One frame per held directory: its descriptor, the name to remove from the parent, its
        # device and its still-unremoved entries (None until listed).
        frames: list[list[Any]] = [
            [dir_fd, "" if name is None else _stored_name(parent_fd, dir_fd), root_dev, None]
        ]
        try:
            while frames:
                top = frames[-1]
                if top[3] is None:
                    own = len(frames) == 1 and proof is not None
                    skip = _marker_inode(top[0], proof) if own and keep_proof and proof else None
                    listed = _listing(top[0], proof if own else ARENA_MARKER, skip)
                    top[3] = listed
                    if not own:
                        above = frames[-2][0] if len(frames) > 1 else parent_fd
                        _admit(above, top[1], top[0], listed)
                if not top[3]:
                    frames.pop()
                    if frames:  # a descended directory: its contents are gone, so remove it
                        try:
                            os.rmdir(top[1], dir_fd=frames[-1][0])
                        finally:
                            _close(top[0])  # after the rmdir: a judged arena's lock outlives it
                    continue
                entry, is_dir = top[3].pop()
                if not is_dir:
                    os.unlink(entry, dir_fd=top[0])
                    continue
                if len(frames) >= _MAX_TREE_DEPTH:
                    raise OSError(errno.EMFILE, os.strerror(errno.EMFILE))
                child = os.open(
                    entry,
                    _osflags.RDONLY | _osflags.DIRECTORY | _osflags.NOFOLLOW | _osflags.CLOEXEC,
                    dir_fd=top[0],
                )
                try:
                    child_dev = _mount_guard(child, top[2], mounts).st_dev
                except BaseException:
                    _close(child)
                    raise
                frames.append([child, entry, child_dev, None])
        finally:
            for held in frames[1:]:  # the root descriptor is the caller's
                _close(held[0])


def _try_exclusive(fd: int) -> str | None:
    """Take a cleaner's `LOCK_EX|LOCK_NB` on `fd`: None when held (until `fd` closes), `live`
    when an owner holds its lock, `lock_unavailable` for any other `OSError`, whatever the errno."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return "live"
    except OSError:
        return "lock_unavailable"
    return None


def _same_entry(dir_fd: int, name: str, fd: int, *, exact: bool = True) -> bool:
    """`name` under `dir_fd`, not followed, is still the held directory `fd`: same inode, and an
    owned directory with mode exactly 0700 (the post-lock recheck of a name, systemd's
    `xopenat_lock_full_label` pattern). With `exact=False` only the identity is compared, for a
    caller that holds the directory and asks no more than "is this name still that directory"."""
    if not _osflags.WINDOWS:
        try:
            found = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
            held = os.fstat(fd)
        except OSError:
            return False
        same = (found.st_dev, found.st_ino) == (held.st_dev, held.st_ino)
        return same and (
            not exact
            or (_exact_stat(found, stat.S_IFDIR, 0o700) and _exact_stat(held, stat.S_IFDIR, 0o700))
        )
    return False


def _is_empty(fd: int) -> bool:
    """Whether the directory `fd` has no entry; the empty-only fallback's read-only test."""
    with os.scandir(fd) as entries:
        return next(entries, None) is None


def _judge_arena(parent_fd: int, name: str, fd: int) -> str:
    """The one verdict on whether the arena `name` under `parent_fd`, held as `fd`, is dead.

    `dead` (a valid marker for the name's token and a free lock, both checked again after the
    lock), `empty` (no valid marker, nothing inside, lock free), `live`, `lock_unavailable`,
    `unproven` (not an exact arena name, or the name stopped pointing at `fd`) or `kept` (no valid
    marker and something inside). On `dead` and `empty` the exclusive lock stays on `fd`. Raises
    nothing. A free lock is proof for an arena only: it takes its shared lock before its final name
    exists, so a final-named arena with a free lock has no owner."""
    found = _ARENA_NAME.fullmatch(name)
    if found is None or not _same_entry(parent_fd, name, fd):
        return "unproven"
    token = found.group(1)
    proved = _prove_marker(fd, ARENA_MARKER, ARENA_MAGIC, ARENA_HEX) == token
    if fcntl is None:
        return "lock_unavailable"
    if (refused := _try_exclusive(fd)) is not None:
        return refused
    again = _prove_marker(fd, ARENA_MARKER, ARENA_MAGIC, ARENA_HEX) == token
    if not _same_entry(parent_fd, name, fd) or again != proved:
        return "unproven"
    if proved:
        return "dead"
    try:
        return "empty" if _is_empty(fd) else "kept"
    except OSError:
        return "unproven"
