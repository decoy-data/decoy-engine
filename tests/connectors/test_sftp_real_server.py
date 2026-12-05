"""F25 G7-2 case 14: the bounded SFTP read against a real paramiko client and server.

An in-process paramiko SFTP server serves a temporary directory on 127.0.0.1. The connector
reaches it through the production `_open_sftp`, so host-key verification and the channel timeout
run as in production. Runs in the `sftp-gate` CI job, which fails on a skip.
"""

from __future__ import annotations

import os
import socket
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

paramiko = pytest.importorskip("paramiko")

from _sftp_fakes import MiB, body  # noqa: E402

from decoy_engine.connectors import _sftp_client  # noqa: E402
from decoy_engine.connectors.sftp import SFTPConfig, SFTPFileSource  # noqa: E402
from decoy_engine.sdk import ConnectorError, PermanentError, TransientError  # noqa: E402

CANARY = "CANARY-5d1e"
USER, PASSWORD = "alice", "pw"


class _Server(paramiko.ServerInterface):
    def check_auth_password(self, username: str, password: str) -> int:
        ok = (username, password) == (USER, PASSWORD)
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_auth_publickey(self, username: str, key) -> int:
        ok = username == USER and key.get_base64() == STATE.authorized
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username: str) -> str:
        return "password,publickey"

    def check_channel_request(self, kind: str, chanid: int) -> int:
        return paramiko.OPEN_SUCCEEDED


STATE = SimpleNamespace(root="", opens=[], stall=None, entered=None, authorized="")


class _Handle(paramiko.SFTPHandle):
    def __init__(self, fobj) -> None:
        super().__init__(os.O_RDONLY)
        self.readfile = fobj

    def read(self, offset: int, length: int):
        if STATE.stall is not None:
            STATE.entered.set()
            STATE.stall.wait(30)
        self.readfile.seek(offset)
        return self.readfile.read(length)

    def stat(self):
        return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))


class _Sftp(paramiko.SFTPServerInterface):
    def _real(self, path: str) -> str:
        return os.path.join(STATE.root, path.lstrip("/"))

    def stat(self, path: str):
        try:
            return paramiko.SFTPAttributes.from_stat(os.stat(self._real(path)), path)
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    lstat = stat

    def open(self, path: str, flags: int, attr):
        STATE.opens.append(path)
        try:
            return _Handle(open(self._real(path), "rb"))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    def list_folder(self, path: str):
        return []


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    root = tmp_path / "root"
    root.mkdir()
    STATE.root, STATE.opens, STATE.stall, STATE.entered = str(root), [], None, threading.Event()
    host_key = paramiko.RSAKey.generate(2048)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(5)
    port = listener.getsockname()[1]
    transports: list = []
    release = threading.Event()

    def accept() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            transport = paramiko.Transport(conn)
            transport.add_server_key(host_key)
            transport.set_subsystem_handler("sftp", paramiko.SFTPServer, _Sftp)
            transports.append(transport)
            transport.start_server(server=_Server())

    threading.Thread(target=accept, daemon=True).start()
    known = tmp_path / "known_hosts"
    hosts = paramiko.HostKeys()
    hosts.add(f"[127.0.0.1]:{port}", "ssh-rsa", host_key)
    hosts.save(str(known))
    monkeypatch.setenv("DECOY_SFTP_KNOWN_HOSTS", str(known))
    config = SFTPConfig(host="127.0.0.1", port=port, username=USER, password=PASSWORD)
    source = SFTPFileSource(config)
    try:
        yield SimpleNamespace(
            root=root, config=config, source=source, port=port, known=known, release=release
        )
    finally:
        if STATE.stall is not None:
            STATE.stall.set()
        release.set()
        source.close()
        for t in transports:
            t.close()
        listener.close()
        STATE.stall = None


def _chunks(data: bytes) -> list[bytes]:
    return [data[i : i + MiB] for i in range(0, len(data), MiB)]


@pytest.mark.parametrize("size", [0, 1, MiB - 1, MiB, MiB + 1, 5 * MiB // 2])
def test_read_matches_main_chunks(server, size: int) -> None:
    data = body(size)
    (server.root / "f.bin").write_bytes(data)
    assert list(server.source.open("f.bin")) == _chunks(data)


def test_append_after_first_chunk_is_source_changed(server) -> None:
    (server.root / "f.bin").write_bytes(body(5 * MiB // 2))
    gen = server.source.open("f.bin")
    first = next(gen)
    assert len(first) == MiB
    with open(server.root / "f.bin", "ab") as fh:
        fh.write(b"appended")
    with pytest.raises(PermanentError) as info:
        next(gen)
    assert info.value.kind == "source_changed"


def test_unknown_host_key_is_refused_before_any_open(server) -> None:
    (server.root / "f.bin").write_bytes(b"x")
    server.known.write_text("")
    with pytest.raises(ConnectorError):
        list(server.source.open("f.bin"))
    assert STATE.opens == []


def test_missing_file_is_not_found_value_free(server) -> None:
    with pytest.raises(PermanentError) as info:
        list(server.source.open(f"{CANARY}.bin"))
    assert info.value.kind == "not_found"
    assert CANARY not in str(info.value) and CANARY not in repr(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None


def _bad_host_key() -> BaseException:
    key = paramiko.RSAKey.generate(1024)
    return paramiko.BadHostKeyException("h", key, key)


@pytest.mark.parametrize(
    ("make", "cls", "kind"),
    [
        (_bad_host_key, PermanentError, "host_key_rejected"),
        (
            lambda: paramiko.BadAuthenticationType(CANARY, ["password"]),
            PermanentError,
            "credentials",
        ),
        (lambda: paramiko.AuthenticationException(CANARY), PermanentError, "credentials"),
        (lambda: paramiko.PasswordRequiredException(CANARY), PermanentError, "credentials"),
        (lambda: paramiko.SSHException(CANARY), TransientError, "transient"),
        (lambda: paramiko.SFTPError(CANARY), PermanentError, "unexpected"),
    ],
)
def test_real_paramiko_exception_types(make, cls, kind: str) -> None:
    err = _sftp_client.sftp_error(make())
    assert type(err) is cls and err.kind == kind
    assert CANARY not in str(err) + repr(err) + repr(err.args)
    assert err.__cause__ is None and err.__context__ is None


def test_stalled_request_times_out_as_transient(server, monkeypatch) -> None:
    (server.root / "f.bin").write_bytes(body(MiB))
    monkeypatch.setattr(_sftp_client, "SFTP_REQUEST_TIMEOUT_S", 0.5)
    STATE.stall = threading.Event()
    result: dict = {}

    def run() -> None:
        try:
            list(server.source.open("f.bin"))
        except BaseException as exc:  # captured, asserted in the test thread
            result["err"] = exc

    reader = threading.Thread(target=run, daemon=True)
    reader.start()
    assert STATE.entered.wait(10), "the server never reached the READ handler"
    reader.join(5)
    stalled = reader.is_alive()
    STATE.stall.set()  # release the server before any assertion can leave it blocked
    reader.join(5)
    assert not stalled, "the read did not time out"
    err = result["err"]
    assert isinstance(err, TransientError) and err.kind == "transient"
    assert err.__cause__ is None and err.__context__ is None


def _pem(key) -> str:
    import io

    out = io.StringIO()
    key.write_private_key(out)
    return out.getvalue()


def _ed25519_pem() -> tuple[str, str]:
    """An OpenSSH-format Ed25519 private key and its paramiko public blob."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    raw = (
        Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,
            serialization.NoEncryption(),
        )
        .decode()
    )
    import io

    return raw, paramiko.Ed25519Key.from_private_key(io.StringIO(raw)).get_base64()


@pytest.mark.parametrize("kind", ["rsa", "ed25519"])
def test_a_private_key_authenticates_on_the_installed_paramiko(server, kind: str) -> None:
    """paramiko 5 has no DSSKey: loading a valid key must not depend on it."""
    if kind == "rsa":
        key = paramiko.RSAKey.generate(2048)
        pem, blob = _pem(key), key.get_base64()
    else:
        pem, blob = _ed25519_pem()
    STATE.authorized = blob
    (server.root / "f.bin").write_bytes(b"key-auth-ok")
    config = SFTPConfig(host="127.0.0.1", port=server.port, username=USER, private_key=pem)
    other = SFTPFileSource(config)
    try:
        assert b"".join(other.open("f.bin")) == b"key-auth-ok"
    finally:
        other.close()
