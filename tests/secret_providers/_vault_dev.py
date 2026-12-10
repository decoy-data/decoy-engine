"""A throwaway Vault dev server over TLS for the live KV v2 tests.

The server binary comes from ``DECOY_TEST_VAULT_BIN`` (``scripts/ci/vault_live.sh`` downloads and
checks one). The server is a ``vault server -dev -dev-tls`` child bound to 127.0.0.1 on a free
port, with an in-memory store and a random root token. Its CA file is returned so a client can
verify the certificate: the tests prove TLS verification, never bypass it.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

_READY_SECONDS = 30.0


@dataclass(frozen=True)
class DevServer:
    addr: str
    token: str = field(repr=False)
    cacert: str


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_ca(cert_dir: Path, proc: subprocess.Popen[bytes]) -> Path:
    ca = cert_dir / "vault-ca.pem"
    deadline = time.monotonic() + _READY_SECONDS
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("the Vault dev server exited before it was ready")
        if ca.exists() and ca.stat().st_size > 0:
            return ca
        time.sleep(0.1)
    raise RuntimeError("the Vault dev server wrote no CA file in time")


def _wait_for_listen(port: int, proc: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + _READY_SECONDS
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("the Vault dev server exited before it was ready")
        with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 0.5):
            return
        time.sleep(0.1)
    raise RuntimeError("the Vault dev server did not listen in time")


@contextlib.contextmanager
def dev_server(binary: str) -> Iterator[DevServer]:
    token = secrets.token_hex(16)
    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="decoy-vault-dev-") as tmp:
        cert_dir = Path(tmp)
        proc = subprocess.Popen(  # noqa: S603 - the binary path is the test harness's own input
            [
                binary,
                "server",
                "-dev",
                "-dev-tls",
                f"-dev-tls-cert-dir={cert_dir}",
                "-dev-no-store-token",
                f"-dev-listen-address=127.0.0.1:{port}",
            ],
            # The token goes through the environment so it never shows in the process list.
            env={**os.environ, "VAULT_DEV_ROOT_TOKEN_ID": token},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ca = _wait_for_ca(cert_dir, proc)
            _wait_for_listen(port, proc)
            yield DevServer(addr=f"https://127.0.0.1:{port}", token=token, cacert=str(ca))
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
