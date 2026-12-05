"""SFTP file source + sink built on the public connector SDK.

Uses paramiko for the SSH/SFTP protocol. paramiko is an optional extra:
`pip install decoy-engine[sftp]`. Customers who only use S3 / GCS do not
pay for paramiko + cryptography in their install footprint.

Auth modes:
* Password (`config.password`).
* Private key as a PEM string (`config.private_key`). Supports RSA,
  Ed25519, ECDSA, DSA.

`base_path` plays the role S3's `prefix` plays: it scopes the connector
to a sub-tree of the SFTP host. Call-level prefixes are joined under
the base path.
"""

from __future__ import annotations

import io
import stat as stat_lib
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import ClassVar

from pydantic import Field, SecretStr, model_validator

from decoy_engine.connectors import _sftp_client
from decoy_engine.connectors._clients import _call
from decoy_engine.connectors._sftp_client import iter_sftp_file, sftp_error
from decoy_engine.sdk import (
    CAP_INTROSPECTION,
    CAP_STREAMING,
    CheckResult,
    ConnectorConfig,
    ConnectorError,
    FileMeta,
    FileSink,
    FileSource,
    PermanentError,
    TransientError,
    WriteResult,
)

__all__ = ["SFTPConfig", "SFTPFileSink", "SFTPFileSource"]


class SFTPConfig(ConnectorConfig):
    """Config for SFTP source/sink.

    Either `password` or `private_key` must be provided. Both can be
    set; paramiko prefers the key when both are present.
    """

    host: str = Field(..., min_length=1, max_length=255)
    port: int = Field(default=22, ge=1, le=65535)
    username: str = Field(..., min_length=1, max_length=255)
    password: SecretStr | None = None
    # PEM-encoded private key text. RSA, Ed25519, ECDSA, DSA all OK;
    # paramiko sniffs the type. Use a service account, not a personal
    # key, for production deploys.
    private_key: SecretStr | None = None
    # Directory on the remote host that scopes the connector. Empty
    # means the SSH user's home directory.
    base_path: str = ""

    @model_validator(mode="after")
    def _require_at_least_one_auth(self):
        if self.password is None and self.private_key is None:
            raise ValueError("SFTPConfig requires either `password` or `private_key`")
        return self


def _open_sftp(config: SFTPConfig):
    """Build a paramiko SSH client + SFTP subchannel for `config`.

    Caller is responsible for closing the returned (client, sftp) pair.
    A failure leaves as a typed SDK error with fixed text (`sftp_error`).
    """
    err: ConnectorError | None = None
    try:
        import os

        import paramiko

        client = paramiko.SSHClient()
        # QA 2026-05-31 session2 F5 (MEDIUM) closure: strict host-key
        # verification by default. The prior AutoAddPolicy silently
        # accepted ANY host key on first connection, making SFTP
        # imports MITM-able. Same fix shape applied to the platform-
        # side _sftp_connect in api/cloud/reader.py (S16b F2).
        #
        # RejectPolicy + load known_hosts from $DECOY_SFTP_KNOWN_HOSTS
        # (default ~/.ssh/known_hosts). Customers configure the SFTP
        # server's host key on initial setup; standard SSH practice.
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        known_hosts_path = os.environ.get(
            "DECOY_SFTP_KNOWN_HOSTS",
            os.path.expanduser("~/.ssh/known_hosts"),
        )
        if os.path.exists(known_hosts_path):
            client.load_host_keys(known_hosts_path)

        connect_kwargs: dict = {
            "hostname": config.host,
            "port": config.port,
            "username": config.username,
            "timeout": 15,
        }
        if config.private_key is not None:
            pkey_text = config.private_key.get_secret_value()
            # Try Ed25519, then ECDSA, then RSA, then DSS in turn. Avoids
            # forcing the customer to declare their key type alongside the
            # key itself.
            pkey = _parse_private_key(pkey_text)
            connect_kwargs["pkey"] = pkey
        elif config.password is not None:
            connect_kwargs["password"] = config.password.get_secret_value()

        client.connect(**connect_kwargs)
        sftp = client.open_sftp()
        # The TCP connect timeout above bounds only the connect. This bounds each blocking
        # channel wait after it, so a black-holed server cannot stop a read for ever.
        sftp.get_channel().settimeout(_sftp_client.SFTP_REQUEST_TIMEOUT_S)
    except Exception as exc:
        err = sftp_error(exc)
    if err is not None:
        raise err
    return client, sftp


def _parse_private_key(pem_text: str):
    """Parse a PEM-encoded private key, trying each algorithm in turn.

    Saves customers from having to know whether their key is RSA vs
    Ed25519 etc. Paramiko's key classes parse the same PEM format but
    reject the wrong type at parse time, so we try each.
    """
    import paramiko

    # paramiko 5 removed DSSKey, so each class is looked up by name and a missing one is skipped.
    names = ("Ed25519Key", "ECDSAKey", "RSAKey", "DSSKey")
    for key_cls in (getattr(paramiko, n) for n in names if hasattr(paramiko, n)):
        try:
            return key_cls.from_private_key(io.StringIO(pem_text))
        except (paramiko.SSHException, ValueError):
            continue
    # Fixed text: the parse errors can quote the key.
    raise PermanentError("Unable to parse private key as RSA/Ed25519/ECDSA/DSS", kind="credentials")


def _join_path(base_path: str, path: str) -> str:
    """Compose base_path + path with single-slash separator.

    Empty `base_path` means the SSH user's home; in that case the path
    flows through unchanged. Leading slashes on `path` are stripped so
    a configured base_path is never silently bypassed.
    """
    bp = (base_path or "").rstrip("/")
    p = (path or "").lstrip("/")
    return f"{bp}/{p}" if bp else p


class _SFTPMixin:
    """Shared connect/close lifecycle for source and sink."""

    def __init__(self, config: SFTPConfig) -> None:
        super().__init__(config)
        self._client = None
        self._sftp = None

    def _connect(self):
        """Open or reuse an SFTP session, probing for liveness on reuse.

        QA 2026-05-31 session2 F2 (HIGH) closure: previously this
        returned the cached ``self._sftp`` without checking liveness.
        After a mid-operation SSH disconnect the cached object is
        non-None but the underlying paramiko channel is dead; the next
        op raises SSHException, the retry loop calls _connect() again,
        gets the same stale object, and the same exception fires
        forever. The fix is to probe for a live session before
        trusting the cached object + reconnect on a dead probe.
        """
        if self._sftp is not None:
            try:
                # Zero-cost probe: stat the SFTP server root. A dead
                # session raises immediately + we fall through to
                # reconnect. A live session returns quickly.
                self._sftp.stat(".")
                return self._sftp
            except Exception:
                # Stale session; tear down + reconnect below.
                try:
                    self._sftp.close()
                except Exception:
                    pass
                try:
                    if self._client is not None:
                        self._client.close()
                except Exception:
                    pass
                self._sftp = None
                self._client = None
        self._client, self._sftp = _open_sftp(self.config)
        return self._sftp

    def close(self) -> None:
        if self._sftp is not None:
            try:
                self._sftp.close()
            except Exception:
                pass
            self._sftp = None
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None


class SFTPFileSource(_SFTPMixin, FileSource[SFTPConfig]):
    """Read files from an SFTP host."""

    name: ClassVar[str] = "sftp"
    version: ClassVar[str] = "1.0.0"
    capabilities: ClassVar[dict[str, bool]] = {
        CAP_STREAMING: True,
        CAP_INTROSPECTION: True,
    }

    def check(self) -> CheckResult:
        try:
            self._connect()
        except (PermanentError, TransientError) as exc:
            return CheckResult(ok=False, detail=str(exc))
        return CheckResult(ok=True)

    def list(self, prefix: str | None = None) -> Iterator[FileMeta]:
        sftp = self._connect()
        target_dir = _join_path(self.config.base_path, prefix or "")
        for entry in _call(sftp_error, sftp.listdir_attr, target_dir or "."):
            # Skip subdirectories: list() returns files, not folders.
            if entry.st_mode is not None and stat_lib.S_ISDIR(entry.st_mode):
                continue
            full_path = (
                f"{target_dir.rstrip('/')}/{entry.filename}" if target_dir else entry.filename
            )
            yield FileMeta(
                path=full_path,
                size=entry.st_size,
                content_type=None,  # SFTP does not surface content type.
                modified=(
                    datetime.fromtimestamp(entry.st_mtime, tz=timezone.utc).isoformat()
                    if entry.st_mtime is not None
                    else None
                ),
            )

    def head(self, path: str) -> FileMeta:
        sftp = self._connect()
        full_path = _join_path(self.config.base_path, path)
        attrs = _call(sftp_error, sftp.stat, full_path)
        return FileMeta(
            path=full_path,
            size=attrs.st_size,
            content_type=None,
            modified=(
                datetime.fromtimestamp(attrs.st_mtime, tz=timezone.utc).isoformat()
                if attrs.st_mtime is not None
                else None
            ),
        )

    def open(self, path: str) -> Iterator[bytes]:
        sftp = self._connect()
        yield from iter_sftp_file(sftp, _join_path(self.config.base_path, path))


class SFTPFileSink(_SFTPMixin, FileSink[SFTPConfig]):
    """Write files to an SFTP host."""

    name: ClassVar[str] = "sftp"
    version: ClassVar[str] = "1.0.0"
    capabilities: ClassVar[dict[str, bool]] = {
        CAP_STREAMING: True,
    }

    def check(self) -> CheckResult:
        try:
            self._connect()
        except (PermanentError, TransientError) as exc:
            return CheckResult(ok=False, detail=str(exc))
        return CheckResult(ok=True)

    def write(self, path: str, chunks: Iterator[bytes]) -> WriteResult:
        sftp = self._connect()
        full_path = _join_path(self.config.base_path, path)

        # paramiko SFTPFile supports streaming writes. Open in wb (truncate
        # + binary), pipe chunks through, count bytes for the WriteResult.
        bytes_written = 0
        remote_fp = _call(sftp_error, sftp.file, full_path, "wb")
        err: ConnectorError | None = None
        try:
            for chunk in chunks:
                if not chunk:
                    continue
                remote_fp.write(chunk)
                bytes_written += len(chunk)
        except Exception as exc:
            err = sftp_error(exc)
        try:
            remote_fp.close()
        except Exception as exc:
            err = err or sftp_error(exc)
        if err is not None:
            raise err

        return WriteResult(path=full_path, bytes_written=bytes_written)
