"""The `FileAccess` policy contract: roles, requests, capability protocols and the two errors.

Pattern: object capabilities (Miller, "Robust Composition", 2006) as in Capsicum and
WASI preopens. A path string in a config is only a request; authority is the handle,
directory capability or output transaction a policy issued for it. Docs:
docs/security/file-access-policy.md.
"""

from __future__ import annotations

import enum
import errno as _errno
import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, BinaryIO, Literal, Protocol, TextIO, runtime_checkable

from decoy_engine.errors import DecoyError

if TYPE_CHECKING:
    from decoy_engine.fileaccess._errors import EncodedKey
    from decoy_engine.fileaccess._scratch_reports import CleanupReport

# Bumped when a platform built against an older policy must refuse the engine.
CONTRACT_VERSION = 1


class FileRole(str, enum.Enum):
    """What the engine wants a file for; the policy decides per role."""

    SOURCE = "source"
    SUBSET_INPUT = "subset_input"
    REFERENCE = "reference"
    CORPUS = "corpus"
    SNAPSHOT = "snapshot"
    LOOKUP = "lookup"
    SECRET = "secret"  # noqa: S105 - a role name, not a credential
    VAULT = "vault"
    CONFIG = "config"
    FIXED_WIDTH_LAYOUT = "fixed_width_layout"
    QUARANTINE_OUTPUT = "quarantine_output"
    TARGET_OUTPUT = "target_output"
    SPILL_HINT = "spill_hint"
    JOB_OUTPUT = "job_output"
    CUSTOM_PROVIDER_ROOT = "custom_provider_root"
    MODEL_PACK_ROOT = "model_pack_root"
    DISGUISE_ROOT = "disguise_root"
    LOG_OUTPUT = "log_output"


Access = Literal["read", "stat", "read_dir", "write"]
StageLabel = Literal[
    "table_sink",
    "quarantine",
    "quarantine_direct",
    "isolated",
    "subset",
    "vault",
    "pack",
    "publication",
    "delivery_slots",
    "pointer",
]


@dataclass(frozen=True)
class FileRequest:
    """One request: a bare locator (scheme already stripped) for a role at a config position."""

    role: FileRole
    access: Access
    locator: str
    field_key: str


#: The closed, value-free reasons a no-follow open reports. ``None`` is every other denial.
DenialKind = Literal["absent", "link", "not_regular", "unreadable"]
_DENIAL_KINDS = ("absent", "link", "not_regular", "unreadable")


def _rebuild_denied(encoded_key: str, kind: DenialKind | None) -> object:
    """Unpickle helper for a denial: the key is already encoded and the kind is kept."""
    return FileAccessDenied(encoded_key, encoded=True, kind=kind)


def _rebuild(cls: type, encoded_key: str) -> object:
    """Unpickle helper: rebuild a file-access error around a key that is already encoded."""
    return cls(encoded_key, encoded=True)


class FileAccessDenied(DecoyError):  # noqa: N818 - the plan's name for the one denial
    """The one denial. `str()` is `file access denied: <encoded field key>` and nothing else.

    Raised `from None` so no cause, context or locator rides with it across a boundary.

    `kind` is an optional closed word (`absent`, `link`, `not_regular`, `unreadable`) a no-follow
    open sets from the errno it already holds. It is not part of `str()`; every other denial
    leaves it `None`."""

    def __init__(
        self, field_key: str, *, encoded: bool = False, kind: DenialKind | None = None
    ) -> None:
        from decoy_engine.fileaccess._errors import encode_field_key

        if kind is not None and kind not in _DENIAL_KINDS:
            raise ValueError("unknown denial kind")
        self.field_key: str = field_key if encoded else encode_field_key(field_key)
        self.kind: DenialKind | None = kind
        super().__init__(f"file access denied: {self.field_key}")

    def __reduce__(self) -> tuple[object, tuple[str, DenialKind | None]]:
        # The stored key is already encoded; a rebuild must not escape it again.
        return (_rebuild_denied, (self.field_key, self.kind))


class FileAccessReadError(DecoyError):
    """A library failed on a file the policy authorized (corrupt data, a decode error).

    Not a denial: the policy said yes. `str()` is `file could not be read: <encoded field
    key>` and nothing else, raised `from None`, so the library's text (which can carry a
    locator or a cell value) never rides with it."""

    def __init__(self, field_key: str, *, encoded: bool = False) -> None:
        from decoy_engine.fileaccess._errors import encode_field_key

        self.field_key: str = field_key if encoded else encode_field_key(field_key)
        super().__init__(f"file could not be read: {self.field_key}")

    def __reduce__(self) -> tuple[object, tuple[type, str]]:
        # The stored key is already encoded; a rebuild must not escape it again.
        return (_rebuild, (FileAccessReadError, self.field_key))


class FileAccessUnavailable(DecoyError):  # noqa: N818 - the plan's name
    """No policy where one is required, or a route a strict policy cannot serve."""


class _ErrnoOnly:
    """Mixin for file-access failures that keep only their errno name: no path, no name, no OS
    text. Not an exception itself, so each plan-named error below is its own `DecoyError`."""

    summary = "file access failed"

    def __init__(self, errno_value: int) -> None:
        self.errno = errno_value
        self.errno_name = _errno.errorcode.get(errno_value, "EIO")
        super().__init__(f"{self.summary}: {self.errno_name}")  # type: ignore[call-arg]

    def __reduce__(self) -> tuple[object, tuple[int]]:
        return (type(self), (self.errno,))


class CommitUncertain(_ErrnoOnly, DecoyError):  # noqa: N818 - the plan's name
    """The unit is bound under its name, but an fsync on its chain failed: visible, not
    confirmed durable. The leaf is kept; a later `sync_chain()` can confirm it."""

    summary = "output bound, durability not confirmed"


class LockUnavailable(_ErrnoOnly, DecoyError):  # noqa: N818 - the plan's name
    """The destination lock cannot be taken here (no `flock`, or its file cannot be opened);
    there is no lock-free fallback."""

    summary = "publication lock unavailable"


class LockTimeout(_ErrnoOnly, DecoyError):  # noqa: N818 - the plan's name
    """Another holder kept the destination lock past the deadline."""

    summary = "publication lock timed out"


class LeafTooLarge(_ErrnoOnly, DecoyError):  # noqa: N818 - the plan's name
    """A bounded read found more bytes than its limit."""

    summary = "file over the read limit"


class LinkUnsupported(DecoyError, OSError):  # noqa: N818 - the one named limit, as the plan names
    """The target cannot hard-link, or ignores `chmod`: the claim cannot give the member its
    final identity. A `DecoyError` that stays an `OSError`, so a caller keyed on the errno still
    sees it; text is the errno name only."""

    def __init__(self, errno_value: int) -> None:
        self.errno_name = _errno.errorcode.get(errno_value, "EIO")
        super().__init__(errno_value, f"file system cannot claim a file: {self.errno_name}")

    def __reduce__(self) -> tuple[object, tuple[int]]:
        return (type(self), (self.errno or _errno.EIO,))


@dataclass(frozen=True, slots=True)
class FileSeal:
    """What `StageDir.seal_of` sees of one name, read without following a link: the inode
    (`dev`, `ino`), its link count and its full `st_mode`. A claim returns the seal it made
    (a regular file, one link, `0o600`); an equal seal later means nothing swapped, linked or
    chmodded it in between."""

    dev: int
    ino: int
    nlink: int
    mode: int


class EntryView(Protocol):
    """What a directory listing exposes: a name and type queries that, for a strict policy,
    never follow a symlink (a link inside a granted directory can point outside it)."""

    @property
    def name(self) -> str: ...

    def is_file(self, *, follow_symlinks: bool = True) -> bool: ...

    def is_dir(self, *, follow_symlinks: bool = True) -> bool: ...

    def is_symlink(self) -> bool: ...


class StageEntry(EntryView, Protocol):
    """A stage listing entry: its kind, read without following a link, as one closed token."""

    @property
    def kind(self) -> Literal["file", "dir", "link", "other"]: ...


@runtime_checkable
class FileHandle(Protocol):
    """An open, already-authorized regular file."""

    display: str
    strict: bool

    def fileno(self) -> int: ...

    def library_path(self) -> str:
        """Only the adapter modules may call this (the sentry enforces it)."""
        ...

    def stat(self) -> os.stat_result: ...

    def identity(self) -> str: ...

    def read_all(self, limit: int | None = None) -> bytes: ...

    def open_binary(self, opener: Callable[..., BinaryIO] | None = None) -> BinaryIO: ...

    def open_text(self, encoding: str = "utf-8") -> TextIO: ...

    def close(self) -> None: ...

    def __enter__(self) -> FileHandle: ...

    def __exit__(self, *exc: object) -> None: ...


@runtime_checkable
class DirHandle(Protocol):
    """An open, already-authorized directory; children open relative to its own descriptor."""

    display: str

    def entries(self) -> Iterator[EntryView]: ...

    def open_file(self, rel: str) -> FileHandle: ...

    def open_dir(self, rel: str) -> DirHandle: ...

    def close(self) -> None: ...

    def __enter__(self) -> DirHandle: ...

    def __exit__(self, *exc: object) -> None: ...


@runtime_checkable
class WritableDir(Protocol):
    """What a file writer needs of a directory: the display and policy its errors carry, and a
    descriptor for a new file. Arrow writers (`adapters.arrow`) take this, so a stage and a
    scratch child share one adapter. `StageDir` has these members and satisfies it by shape; it
    does not inherit, so the public `OutputTxn` closure gains no new type."""

    display: str
    strict: bool

    def create_file(self, component: str) -> int: ...


@runtime_checkable
class StageDir(Protocol):
    """Name-taking operations over one stage directory. Every name is validated by the stage."""

    display: str
    strict: bool

    def create_file(self, component: str) -> int: ...

    def open_file(self, component: str) -> int: ...

    def create_dir(self, component: str) -> StageDir: ...

    def remove(self, component: str) -> None: ...

    def rename(self, src: str, dst: str) -> None: ...

    def local_stage_path(self) -> str:
        """The stage path, for the one subprocess route; strict policies raise."""
        ...

    def open_subdir(self, component: str) -> StageDir:
        """One existing folder of this stage as a read-only stage, opened without following a
        link. Every change through it is refused, and it refuses after the owning stage ends."""
        ...

    def entries(self) -> Iterator[StageEntry]:
        """The entries now in this stage, each with its kind read without following a link."""
        ...

    def claim_from(self, source: StageDir, src_component: str, dst_component: str) -> FileSeal:
        """Move one regular file from `source` into this stage with a no-clobber link, so the
        target file system decides whether the name is taken (`FileExistsError`). Both stages
        must be live and writable. The file ends as one link, mode `0o600`; the seal is read
        from the final inode's descriptor."""
        ...

    def seal_of(self, component: str) -> FileSeal | None:
        """The seal of `component` read without following a link; `None` when absent."""
        ...


@runtime_checkable
class ScratchDir(WritableDir, Protocol):
    """One scratch directory a producer writes into: an arena child on POSIX, the stand-in on
    win32. It has the fixed scratch display and `strict=True`. A child is not its owner: only the
    `ScratchScope` that opened it removes the whole tree."""

    def local_path(self, component: str | None = None) -> str: ...

    def create_dir(self, component: str) -> ScratchDir: ...

    def remove_tree(self, component: str) -> CleanupReport:
        """Remove a child tree. Never raises `OSError`: a failure is `RETAINED`."""
        ...

    def rename(self, src: str, dst: str) -> None:
        """Rename one child of this directory onto another name in it, replacing a file there."""
        ...

    def reader(self) -> FileAccess:
        """A SOURCE reader confined to this directory, for relative components."""
        ...


@runtime_checkable
class ScratchScope(Protocol):
    """What the opener of a stage or arena holds: one final report, the same on every call."""

    def reclaim(self) -> CleanupReport: ...


@runtime_checkable
class OutputTxn(StageDir, Protocol):
    """An opaque, policy-issued stage capability: publishes once or aborts, never both."""

    label: StageLabel
    owner: object  # the `OutputDir` that issued this stage

    def publish(self) -> None: ...

    def abort(self) -> None: ...

    def __enter__(self) -> OutputTxn: ...

    def __exit__(self, *exc: object) -> None: ...


@runtime_checkable
class OutputDir(Protocol):
    """A write capability: an output parent plus one allowed leaf."""

    display: str
    locator: str
    strict: bool
    leaf: str  # the exact final component this capability may create

    def parent_identity(self) -> tuple[int, int]:
        """`(st_dev, st_ino)` of the leaf's parent folder, read from a descriptor opened the way
        the policy opens it (a strict root refuses a link beneath it)."""
        ...

    def begin(
        self,
        kind: Literal["file", "dir"],
        mode: Literal["exclusive", "replace"],
        *,
        label: StageLabel,
    ) -> OutputTxn: ...

    def ensure_dir(self) -> None: ...

    def is_empty_or_absent(self) -> bool: ...

    def lock(self, timeout_s: float) -> AbstractContextManager[None]:
        """Hold `flock(LOCK_EX)` on `.<leaf>.decoy-lock` in the leaf's parent until exit."""
        ...

    def read_member(self, component: str, *, limit: int) -> bytes | None:
        """One file inside a bound directory leaf, at most `limit` bytes; `None` if absent."""
        ...

    def sync_chain(self) -> None:
        """fsync the bound leaf's tree, then its parent and each directory up to the anchor."""
        ...

    def adopt_file(self, *, limit: int) -> bytes | None:
        """The bytes of the file leaf (read-only, never through a link), at most `limit`, returned
        only after that descriptor and then the chain were fsynced; `None` if absent."""
        ...


@runtime_checkable
class FileAccess(Protocol):
    def open_read(self, req: FileRequest) -> FileHandle: ...

    def open_dir(self, req: FileRequest) -> DirHandle: ...

    def stat(self, req: FileRequest) -> os.stat_result: ...

    def output_dir(self, req: FileRequest) -> OutputDir: ...

    def allows_subprocess(self) -> bool: ...


__all__ = [
    "CONTRACT_VERSION",
    "Access",
    "CommitUncertain",
    "DirHandle",
    "EncodedKey",
    "FileAccess",
    "FileAccessDenied",
    "FileAccessUnavailable",
    "FileHandle",
    "FileRequest",
    "FileRole",
    "FileSeal",
    "LeafTooLarge",
    "LinkUnsupported",
    "LockTimeout",
    "LockUnavailable",
    "OutputDir",
    "OutputTxn",
    "ScratchDir",
    "ScratchScope",
    "StageDir",
    "StageLabel",
    "WritableDir",
]
