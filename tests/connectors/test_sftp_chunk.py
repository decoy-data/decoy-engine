"""SFTP reads stream in pieces of at most 1 MiB (F25 G7-1, B12; bound tightened in G7-2).

SFTP has no profile table reader in 1.0; its connector `open` is the only object read. This
pins that `open` asks paramiko for at most 1 MiB per read, never more than the bytes left, and
never for the whole file.
"""

from __future__ import annotations

import pytest
from _sftp_fakes import FakeSSHClient, install_stub

MiB = 1 << 20


def test_open_reads_one_mib(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.connectors import sftp as sftp_mod

    data = bytes(range(256)) * (3 * MiB // 256 + 5)
    ssh = FakeSSHClient({"f": data})
    install_stub(monkeypatch, ssh)
    config = sftp_mod.SFTPConfig(host="h", username="u", password="p")
    chunks = list(sftp_mod.SFTPFileSource(config).open("f"))

    assert [e for e in ssh.client.ledger if e[0] in ("file", "open")] == [("file", "f", "rb")]
    sizes = [e[1] for e in ssh.client.ledger if e[0] == "read"]
    assert b"".join(chunks) == data
    assert max(len(c) for c in chunks) == MiB
    # Every ask is at most 1 MiB and at most the bytes left, so the last one is short and the
    # reader never asks past the size it saw at open.
    assert sizes and all(s <= MiB for s in sizes)
    assert sizes[:-1] == [MiB] * (len(sizes) - 1)
    assert sum(sizes) == len(data)
