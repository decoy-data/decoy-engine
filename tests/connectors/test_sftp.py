"""SFTPFileSource + SFTPFileSink contract tests.

paramiko has server-side classes but standing up a full SSH server in a
unit test is heavy (key generation, socket binding, transport
negotiation). Instead this module installs an in-memory fake SFTP
client onto the paramiko surface for the duration of each test. The
fake operates on a single dict[str, bytes] that represents the remote
filesystem. Same dict is exposed to tests via the `remote_fs` fixture
so they can pre-seed reads and assert on writes.

What the fake covers: `listdir_attr`, `stat`, `file` (read + write
modes), plus a minimal SFTPFile that reads/writes against the dict. It lives in
`_sftp_fakes.py`, the one SFTP fake of the tree.
What it does not cover: directory creation, permission errors beyond
"path not found". Tests that need those should use a real paramiko
server fixture (out of scope for Sprint G Week 3).
"""

from __future__ import annotations

import pytest

# paramiko (the `sftp` extra) is out of the R1.0 cutline (file + cloud
# object storage only; SFTP ships in S18). Default-extras CI does not
# install it, so skip the whole module rather than error at collection.
pytest.importorskip("paramiko")

from _sftp_fakes import FakeSSHClient
from sdk_contract_tests import FileSinkContract, FileSourceContract

from decoy_engine.connectors.sftp import (
    SFTPConfig,
    SFTPFileSink,
    SFTPFileSource,
)
from decoy_engine.sdk import PermanentError

# ----- Fixtures -----------------------------------------------------------


@pytest.fixture
def remote_fs() -> dict:
    """In-memory remote-filesystem dict shared across the test.

    Tests pre-seed `remote_fs[path] = bytes` to set up reads; the
    connector's writes also land here, so post-write asserts can inspect
    the same dict.
    """
    return {}


@pytest.fixture
def patched_paramiko(monkeypatch, remote_fs):
    """Patch paramiko.SSHClient so connections go to our fake."""
    import paramiko

    fake_client = FakeSSHClient(remote_fs)
    monkeypatch.setattr(paramiko, "SSHClient", lambda: fake_client)
    # AutoAddPolicy and connection-class types only need to exist; the
    # fake set_missing_host_key_policy accepts whatever the SDK passes.
    return fake_client


@pytest.fixture
def sftp_config() -> SFTPConfig:
    return SFTPConfig(
        host="sftp.test",
        port=22,
        username="alice",
        password="hunter2",
    )


# ----- Contract conformance (FileSource side) ----------------------------


class TestSFTPFileSourceContract(FileSourceContract):
    @pytest.fixture
    def source(self, sftp_config, patched_paramiko, remote_fs):
        # Seed at the root: SFTP listdir is non-recursive, so the
        # contract test's `source.list()` (no prefix) only sees files
        # in the base directory. For S3 the equivalent works under any
        # path because list_objects_v2 is flat.
        remote_fs["hello.txt"] = b"contract-fixture-body\n"
        return SFTPFileSource(sftp_config)

    @pytest.fixture
    def seeded_path(self):
        return "hello.txt"


# ----- Contract conformance (FileSink side) ------------------------------


class TestSFTPFileSinkContract(FileSinkContract):
    @pytest.fixture
    def sink(self, sftp_config, patched_paramiko):
        return SFTPFileSink(sftp_config)

    @pytest.fixture
    def reader_for(self, remote_fs):
        def _read(path: str) -> bytes:
            return remote_fs[path]

        return _read


# ----- SFTP-specific behavior --------------------------------------------


class TestSFTPSourceBehavior:
    def test_check_succeeds_when_connect_works(self, sftp_config, patched_paramiko):
        source = SFTPFileSource(sftp_config)
        result = source.check()
        assert result.ok is True
        # The fake SSHClient recorded the connect kwargs; verify we passed
        # the right host + password through.
        assert patched_paramiko.connect_kwargs["hostname"] == "sftp.test"
        assert patched_paramiko.connect_kwargs["password"] == "hunter2"

    def test_list_returns_size_and_skips_dirs(self, sftp_config, patched_paramiko, remote_fs):
        remote_fs["data/one.txt"] = b"first"
        remote_fs["data/two.txt"] = b"second-body"
        source = SFTPFileSource(sftp_config)
        listing = sorted(source.list(prefix="data"), key=lambda m: m.path)
        assert [m.path for m in listing] == ["data/one.txt", "data/two.txt"]
        assert listing[0].size == len(b"first")
        assert listing[1].size == len(b"second-body")
        # None of them have a content_type: SFTP doesn't track it.
        assert all(m.content_type is None for m in listing)

    def test_head_returns_size(self, sftp_config, patched_paramiko, remote_fs):
        remote_fs["sized.bin"] = b"x" * 17
        source = SFTPFileSource(sftp_config)
        meta = source.head("sized.bin")
        assert meta.path == "sized.bin"
        assert meta.size == 17

    def test_head_missing_raises_permanent(self, sftp_config, patched_paramiko):
        source = SFTPFileSource(sftp_config)
        with pytest.raises(PermanentError):
            source.head("does-not-exist.bin")

    def test_qa7_f4_bad_host_key_is_permanent(self, sftp_config, patched_paramiko):
        """QA-7 F4 (2026-06-01): BadHostKeyException (MITM signal)
        must classify as PermanentError. Pre-fix it fell through to
        the generic SSHException branch and was retried -- amplifying
        MITM exposure time + burning the retry budget."""
        import paramiko

        # Construct a minimal BadHostKeyException.
        try:
            exc = paramiko.BadHostKeyException(
                "sftp.example.com",
                paramiko.RSAKey.generate(1024),
                paramiko.RSAKey.generate(1024),
            )
        except Exception:
            # Some paramiko versions need a different signature; use
            # a generic stand-in if generation fails.
            class _FakeBadHostKey(paramiko.BadHostKeyException):
                def __init__(self):
                    pass

            exc = _FakeBadHostKey()
        patched_paramiko.connect_exc = exc
        with pytest.raises(PermanentError) as info:
            next(SFTPFileSource(sftp_config).open("x"))
        assert info.value.kind == "host_key_rejected", (
            "BadHostKeyException must classify as PermanentError, not "
            "TransientError (MITM signal should not be retried)"
        )

    def test_qa7_f4_bad_auth_type_is_permanent(self, sftp_config, patched_paramiko):
        """QA-7 F4: BadAuthenticationType (server rejects the auth
        method) must classify as PermanentError. Retrying the same
        rejected auth method against the same server will fail the
        same way."""
        import paramiko

        patched_paramiko.connect_exc = paramiko.BadAuthenticationType(
            "auth rejected", ["publickey"]
        )
        with pytest.raises(PermanentError):
            next(SFTPFileSource(sftp_config).open("x"))

    def test_open_streams_full_body(self, sftp_config, patched_paramiko, remote_fs):
        body = b"streaming-sftp-body " * 200
        remote_fs["streamed.bin"] = body
        source = SFTPFileSource(sftp_config)
        chunks = list(source.open("streamed.bin"))
        assert b"".join(chunks) == body

    def test_base_path_scopes_listing(self, patched_paramiko, remote_fs):
        remote_fs["scoped/inside.txt"] = b"yes"
        remote_fs["outside.txt"] = b"no"
        cfg = SFTPConfig(
            host="sftp.test",
            username="alice",
            password="hunter2",
            base_path="scoped",
        )
        listing = [m.path for m in SFTPFileSource(cfg).list()]
        # base_path joins with empty call-prefix to scope at "scoped".
        # outside.txt is at root and never listed.
        assert "scoped/inside.txt" in listing
        assert "outside.txt" not in listing

    def test_config_requires_password_or_private_key(self):
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            SFTPConfig(host="sftp.test", username="alice")


class TestSFTPSinkBehavior:
    def test_write_round_trip(self, sftp_config, patched_paramiko, remote_fs):
        body = b"sink-round-trip\n"
        sink = SFTPFileSink(sftp_config)
        result = sink.write("written.txt", iter([body]))
        assert result.path == "written.txt"
        assert result.bytes_written == len(body)
        assert remote_fs["written.txt"] == body

    def test_write_multi_chunk(self, sftp_config, patched_paramiko, remote_fs):
        chunks = [b"part-1\n", b"part-2\n", b"part-3\n"]
        sink = SFTPFileSink(sftp_config)
        sink.write("multi.txt", iter(chunks))
        assert remote_fs["multi.txt"] == b"".join(chunks)

    def test_base_path_joined_to_write(self, patched_paramiko, remote_fs):
        cfg = SFTPConfig(
            host="sftp.test",
            username="alice",
            password="hunter2",
            base_path="outbox",
        )
        result = SFTPFileSink(cfg).write("subdir/file.txt", iter([b"prefixed"]))
        assert result.path == "outbox/subdir/file.txt"
        assert remote_fs["outbox/subdir/file.txt"] == b"prefixed"
