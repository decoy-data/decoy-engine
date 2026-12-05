"""Fixtures for the fake-backed bounded SFTP suites: a source on the shared fake, no paramiko."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from _sftp_fakes import FakeSSHClient, install_stub

from decoy_engine.connectors.sftp import SFTPConfig, SFTPFileSink, SFTPFileSource


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    ssh = FakeSSHClient()
    stub = install_stub(monkeypatch, ssh)
    config = SFTPConfig(host="canary-host.test", username="canary-user", password="pw")
    return SimpleNamespace(
        ssh=ssh,
        client=ssh.client,
        fs=ssh.fs,
        stub=stub,
        config=config,
        source=SFTPFileSource(config),
        sink=SFTPFileSink(config),
    )
