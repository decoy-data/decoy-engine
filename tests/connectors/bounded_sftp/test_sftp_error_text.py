"""F25 G7-2 acceptance cases 10 and 12: SFTP failures are classified and value-free."""

from __future__ import annotations

import errno
import logging
import sys

import pytest
from _sftp_fakes import PATH, MiB, body, install_stub, stub_paramiko

from decoy_engine.connectors._clients import _text
from decoy_engine.connectors.sftp import SFTPConfig, SFTPFileSource, _open_sftp
from decoy_engine.sdk import ConnectorError, PermanentError, TransientError

CANARY = "CANARY-9f3a7c"
SECRETS = (CANARY, "canary-host.test", "canary-user", "canary-path")

# (exception factory, class, kind): the Behaviour table.
CORPUS = {
    "not_found": (
        lambda: FileNotFoundError(2, f"No such file {CANARY}"),
        PermanentError,
        "not_found",
    ),
    "denied": (lambda: PermissionError(13, f"denied {CANARY}"), PermanentError, "access_denied"),
    "reset": (lambda: OSError(errno.ECONNRESET, f"reset {CANARY}"), TransientError, "transient"),
    "timeout": (lambda: TimeoutError(f"timed out {CANARY}"), TransientError, "transient"),
    "eof": (lambda: EOFError(f"eof {CANARY}"), TransientError, "transient"),
    "runtime": (lambda: RuntimeError(f"bug {CANARY}"), PermanentError, "unexpected"),
    "typed": (
        lambda: PermanentError(f"typed {CANARY}", kind="credentials"),
        PermanentError,
        "credentials",
    ),
}
POINTS = ["stat", "file", "read", "fstat", "listdir_attr", "head", "connect", "write"]


def assert_value_free(err: BaseException, caplog: pytest.LogCaptureFixture) -> None:
    surfaces = [str(err), repr(err), repr(err.args), repr(getattr(err, "__notes__", []))]
    for text in surfaces + [r.getMessage() for r in caplog.records]:
        for secret in SECRETS:
            assert secret not in text
    assert err.__cause__ is None and err.__context__ is None


def trigger(env, point: str) -> BaseException:
    """Run the operation that reaches `point` and return the error that leaves the connector."""
    env.fs[PATH] = body(2 * MiB)
    if point == "connect":
        with pytest.raises(ConnectorError) as info:
            list(env.source.open(PATH))
    elif point == "listdir_attr":
        with pytest.raises(ConnectorError) as info:
            list(env.source.list())
    elif point == "head":
        with pytest.raises(ConnectorError) as info:
            env.source.head(PATH)
    elif point == "write":
        with pytest.raises(ConnectorError) as info:
            env.sink.write("out.bin", iter([b"x"]))
    else:
        with pytest.raises(ConnectorError) as info:
            list(env.source.open(PATH))
    return info.value


@pytest.mark.parametrize("name", CORPUS)
@pytest.mark.parametrize("point", POINTS)
def test_failures_are_classified_and_value_free(env, caplog, name: str, point: str) -> None:
    make, cls, kind = CORPUS[name]
    caplog.set_level(logging.DEBUG)
    exc = make()
    if point == "connect":
        env.ssh.connect_exc = exc
    else:
        # head and the open's path stat both reach `stat` first; read and fstat fail on the
        # second call so one piece was already read.
        fault_point, k = {"head": ("stat", 0), "read": ("read", 1), "fstat": ("fstat", 1)}.get(
            point, (point, 0)
        )
        env.client.faults[fault_point] = (k, exc)
    err = trigger(env, point)
    assert type(err) is cls and err.kind == kind
    assert str(err) == _text("SFTP", kind)
    assert_value_free(err, caplog)


def test_check_detail_is_fixed_text(env) -> None:
    env.ssh.connect_exc = OSError(errno.ECONNRESET, f"reset {CANARY}")
    result = env.source.check()
    assert result.ok is False and result.detail == _text("SFTP", "transient")


def test_missing_extra_is_the_fixed_unexpected_text(env, monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "paramiko", None)
    result = SFTPFileSource(env.config).check()
    assert result.ok is False and result.detail == "Unexpected SFTP error"


@pytest.mark.parametrize(
    ("cls_name", "cls_kind"),
    [
        ("BadHostKeyException", "host_key_rejected"),
        ("BadAuthenticationType", "credentials"),
        ("AuthenticationException", "credentials"),
        ("PasswordRequiredException", "credentials"),
        ("SSHException", "transient"),
        ("SFTPError", "unexpected"),
    ],
)
def test_paramiko_types_at_connect(env, cls_name: str, cls_kind: str, caplog) -> None:
    env.ssh.connect_exc = getattr(env.stub, cls_name)(f"server says {CANARY}")
    err = trigger(env, "connect")
    assert err.kind == cls_kind
    assert isinstance(err, PermanentError) is (cls_kind != "transient")
    assert_value_free(err, caplog)


def test_stub_without_a_class_still_classifies_the_rest(env, monkeypatch) -> None:
    stub = install_stub(monkeypatch, env.ssh, without=("PasswordRequiredException",))
    env.ssh.connect_exc = stub.AuthenticationException("x")
    assert trigger(env, "connect").kind == "credentials"


def test_never_imported_paramiko_classifies_without_importing(monkeypatch) -> None:
    from decoy_engine.connectors import _sftp_client

    monkeypatch.delitem(sys.modules, "paramiko", raising=False)
    err = _sftp_client.sftp_error(OSError("x"))
    assert err.kind == "transient"
    assert "paramiko" not in sys.modules


# 12. The request timeout is wired after open_sftp().
def test_channel_timeout_is_set_after_open_sftp(env) -> None:
    from decoy_engine.connectors import _sftp_client

    assert _sftp_client.SFTP_REQUEST_TIMEOUT_S == 60.0
    _open_sftp(env.config)
    assert env.client.channel.timeouts == [60.0]


def test_channel_timeout_is_read_at_call_time(env, monkeypatch) -> None:
    from decoy_engine.connectors import _sftp_client

    monkeypatch.setattr(_sftp_client, "SFTP_REQUEST_TIMEOUT_S", 7.5)
    _open_sftp(env.config)
    assert env.client.channel.timeouts == [7.5]


def test_private_key_parse_failure_is_fixed_text(monkeypatch) -> None:
    stub = stub_paramiko()
    for name in ("Ed25519Key", "ECDSAKey", "RSAKey"):  # paramiko 5 has no DSSKey

        class _Key:
            @classmethod
            def from_private_key(cls, fp):
                raise stub.SSHException(f"bad key {CANARY}")

        setattr(stub, name, _Key)
    monkeypatch.setitem(sys.modules, "paramiko", stub)
    config = SFTPConfig(host="canary-host.test", username="canary-user", private_key="PEM")
    with pytest.raises(PermanentError) as info:
        _open_sftp(config)
    assert CANARY not in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_a_key_loads_when_paramiko_has_no_dsskey(monkeypatch) -> None:
    from decoy_engine.connectors.sftp import _parse_private_key

    stub = stub_paramiko()
    sentinel = object()

    class _Wrong:
        @classmethod
        def from_private_key(cls, fp):
            raise stub.SSHException("wrong type")

    class _Right:
        @classmethod
        def from_private_key(cls, fp):
            return sentinel

    stub.Ed25519Key, stub.ECDSAKey, stub.RSAKey = _Wrong, _Wrong, _Right
    assert not hasattr(stub, "DSSKey")
    monkeypatch.setitem(sys.modules, "paramiko", stub)
    assert _parse_private_key("PEM") is sentinel
