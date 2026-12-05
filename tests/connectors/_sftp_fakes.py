"""The one SFTP fake for the connector tests (F25 G7-2).

A client, a file handle and an SSH client share one call ledger, so a test can assert what the
connector asked for: the path stats, the opens, each `read(n)`, each handle `fstat` and each
close. The fake raises on the unbounded paramiko primitives (`prefetch`, `readv`, `getfo`,
`get`). Attributes carry a fixed mtime until a test changes them.

Hooks let a test change the remote while a read is running:
* `client.on_file(path)` runs at the start of `file()`, before the path is resolved.
* `client.on_open(handle)` runs once the handle exists, before the connector sees it.
* `client.on_read(handle, k)` runs after piece `k` (0-based) was read from the handle.
Faults: `client.faults[point] = (k, exc)` raises `exc` on call number `k` (0-based) of `point`.
"""

from __future__ import annotations

import io
import stat as stat_lib
import sys
import types
from collections.abc import Callable
from typing import Any

MTIME = 1_700_000_000
REG = stat_lib.S_IFREG | 0o644


class FakeAttrs:
    """Stand-in for paramiko.SFTPAttributes."""

    def __init__(
        self, filename: str, size: int | None, mtime: int | None = MTIME, mode: int | None = REG
    ):
        self.filename = filename
        self.st_size = size
        self.st_mtime = mtime
        self.st_mode = mode


class FakeHandle:
    """File-like handle over the bytes seen at open."""

    def __init__(self, client: FakeClient, path: str, mode: str) -> None:
        self.client = client
        self.path = path
        self.mode = mode
        self.reads = 0
        self.closed = 0
        if mode not in ("r", "rb", "w", "wb"):
            raise ValueError(f"unsupported mode: {mode}")  # r+b would write
        self.infinite = False
        self.total_read = 0
        if "r" in mode:
            if path not in client.fs:
                raise FileNotFoundError(f"No such file: {path}")
            self.data = client.fs[path]
            self._buf = io.BytesIO(self.data)
            bits = client.handle_modes.get(path, client.modes.get(path, REG))
            self.attrs = FakeAttrs(path, len(self.data), client.mtimes.get(path, MTIME), bits)
        elif "w" in mode:
            self.data = b""
            self._buf = io.BytesIO()
            self.attrs = FakeAttrs(path, 0)
        else:
            raise ValueError(f"unsupported mode: {mode}")

    def stat(self) -> FakeAttrs:
        self.client.ledger.append(("fstat", self.path))
        self.client.hit("fstat")
        return self.attrs

    def read(self, n: int = -1) -> bytes:
        self.client.ledger.append(("read", n))
        self.client.hit("read")
        k = self.reads
        self.reads += 1
        if self.infinite:
            out = b"\0" * n
            self.total_read += len(out)
            if self.total_read > 2 * (self.attrs.st_size or 0) + (1 << 21):
                raise AssertionError("read past twice the size on an endless handle")
        else:
            out = self._buf.read(n)
        if self.client.on_read is not None:
            self.client.on_read(self, k)
        return out

    def truncate_to(self, size: int) -> None:
        """Shrink the remote file; later reads see only the first `size` bytes."""
        pos = self._buf.tell()
        self._buf = io.BytesIO(self.data[:size])
        self._buf.seek(min(pos, size))

    def write(self, data: bytes) -> int:
        self.client.hit("write")
        return self._buf.write(data)

    def close(self) -> None:
        self.client.ledger.append(("close", self.path))
        self.closed += 1
        if "w" in self.mode:
            self.client.fs[self.path] = self._buf.getvalue()
        if self.client.close_raises is not None:
            raise self.client.close_raises

    def _banned(self, *a: Any, **k: Any) -> Any:
        raise AssertionError("unbounded paramiko read primitive called")

    prefetch = readv = getfo = get = _banned


class FakeChannel:
    def __init__(self) -> None:
        self.timeouts: list[float] = []

    def settimeout(self, seconds: float) -> None:
        self.timeouts.append(seconds)


class FakeClient:
    """Stand-in for paramiko.SFTPClient over a dict[path, bytes]."""

    def __init__(self, fs: dict[str, bytes] | None = None, alive: bool = True) -> None:
        self.fs: dict[str, bytes] = {} if fs is None else fs
        self.alive = alive
        self.closed = False
        self.stat_calls = 0
        self.ledger: list[tuple] = []
        self.mtimes: dict[str, int] = {}
        self.modes: dict[str, int | None] = {}
        self.handle_modes: dict[str, int | None] = {}
        self.faults: dict[str, tuple[int, BaseException]] = {}
        self.counts: dict[str, int] = {}
        self.on_file: Callable[[str], None] | None = None
        self.on_open: Callable[[FakeHandle], None] | None = None
        self.on_read: Callable[[FakeHandle, int], None] | None = None
        self.close_raises: BaseException | None = None
        self.channel = FakeChannel()
        self.handles: list[FakeHandle] = []

    def hit(self, point: str) -> None:
        k = self.counts.get(point, 0)
        self.counts[point] = k + 1
        fault = self.faults.get(point)
        if fault is not None and fault[0] == k:
            raise fault[1]

    def count(self, kind: str) -> int:
        return sum(1 for e in self.ledger if e[0] == kind)

    def get_channel(self) -> FakeChannel:
        return self.channel

    def listdir_attr(self, path: str = ".") -> list[FakeAttrs]:
        self.ledger.append(("listdir_attr", path))
        self.hit("listdir_attr")
        norm = "" if path in ("", ".") else path.rstrip("/")
        results = []
        for full, body in self.fs.items():
            parent, _, name = full.rpartition("/")
            if parent == norm:
                results.append(FakeAttrs(name, len(body), self.mtimes.get(full, MTIME)))
        if not results and norm and not any(k.startswith(norm + "/") for k in self.fs):
            raise FileNotFoundError(f"No such directory: {path}")
        return results

    def stat(self, path: str) -> FakeAttrs:
        if path == ".":  # the session liveness probe, kept out of the ledger
            self.stat_calls += 1
            if not self.alive:
                raise OSError("simulated stale SFTP session")
            return FakeAttrs(".", 0, MTIME, stat_lib.S_IFDIR | 0o755)
        self.ledger.append(("stat", path))
        self.hit("stat")
        if path not in self.fs:
            raise FileNotFoundError(f"No such file: {path}")
        return FakeAttrs(
            path.rsplit("/", 1)[-1],
            len(self.fs[path]),
            self.mtimes.get(path, MTIME),
            self.modes.get(path, REG),
        )

    def file(self, path: str, mode: str = "r") -> FakeHandle:
        self.ledger.append(("file", path, mode))
        if self.on_file is not None:
            self.on_file(path)
        self.hit("file")
        handle = FakeHandle(self, path, mode)
        self.handles.append(handle)
        if self.on_open is not None:
            self.on_open(handle)
        return handle

    def open(self, path: str, mode: str = "r") -> FakeHandle:
        self.ledger.append(("open", path, mode))
        return self.file(path, mode)

    def close(self) -> None:
        self.closed = True


class FakeSSHClient:
    """Stand-in for paramiko.SSHClient. Hands out one FakeClient."""

    def __init__(self, fs: dict[str, bytes] | None = None, client: FakeClient | None = None):
        self.client = client if client is not None else FakeClient(fs)
        self.fs = self.client.fs
        self.connected = False
        self.closed = False
        self.connect_kwargs: dict | None = None
        self.connect_exc: BaseException | None = None

    def set_missing_host_key_policy(self, policy: object) -> None:
        return None

    def load_host_keys(self, path: str) -> None:
        return None

    def connect(self, **kwargs: Any) -> None:
        self.connect_kwargs = kwargs
        if self.connect_exc is not None:
            raise self.connect_exc
        self.connected = True

    def open_sftp(self) -> FakeClient:
        if not self.connected:
            raise RuntimeError("open_sftp() before connect()")
        return self.client

    def close(self) -> None:
        self.connected = False
        self.closed = True


def stub_paramiko(
    ssh_client: FakeSSHClient | None = None, *, without: tuple[str, ...] = ()
) -> types.ModuleType:
    """A `paramiko` module for base-environment tests, with paramiko 5.0.0's hierarchy for these
    names. `without` leaves the named classes out."""
    mod = types.ModuleType("paramiko")

    class SSHException(Exception):  # noqa: N818
        pass

    class BadHostKeyException(SSHException):
        pass

    class AuthenticationException(SSHException):
        pass

    class BadAuthenticationType(AuthenticationException):
        pass

    class PasswordRequiredException(AuthenticationException):
        pass

    class SFTPError(Exception):
        pass

    class RejectPolicy:
        pass

    classes: dict[str, Any] = {
        "SSHException": SSHException,
        "BadHostKeyException": BadHostKeyException,
        "AuthenticationException": AuthenticationException,
        "BadAuthenticationType": BadAuthenticationType,
        "PasswordRequiredException": PasswordRequiredException,
        "SFTPError": SFTPError,
        "RejectPolicy": RejectPolicy,
    }
    for name, value in classes.items():
        if name not in without:
            setattr(mod, name, value)
    holder = ssh_client if ssh_client is not None else FakeSSHClient()
    mod.SSHClient = lambda: holder  # type: ignore[attr-defined]
    return mod


def install_stub(monkeypatch: Any, ssh_client: FakeSSHClient | None = None, **kw: Any) -> Any:
    """Put a stub `paramiko` in `sys.modules` and return it."""
    mod = stub_paramiko(ssh_client, **kw)
    monkeypatch.setitem(sys.modules, "paramiko", mod)
    return mod


MiB = 1 << 20
PATH = "data.bin"


def body(size: int) -> bytes:
    """Deterministic bytes of the given size."""
    return (bytes(range(251)) * (size // 251 + 1))[:size]
