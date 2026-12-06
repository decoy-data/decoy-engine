"""Hand-built arenas for the sweep tests: a directory with an arena name and, if asked, the marker
the engine's creator writes. No lock is held, so it reads as a dead arena."""

from __future__ import annotations

import os
import secrets
from pathlib import Path

FINAL, RECLAIM = "decoy-arena-v1-", "._decoy_arena_reclaim_"
MARKER = ".decoy-arena"
MAGIC = b"decoy-arena-v1:"


def plant(
    root: Path, prefix: str = FINAL, defect: str | None = None, *, files: tuple[str, ...] = ("a",)
) -> Path:
    """An arena-named directory under `root`. `defect` is None (a valid marker), `missing`,
    `wrong_magic`, `wrong_token`, `symlink` or `wrong_mode`."""
    token = secrets.token_hex(8)
    path = root / (prefix + token)
    path.mkdir()
    for name in files:
        (path / name).write_bytes(b"data-" + name.encode())
    marker = path / MARKER
    if defect == "wrong_magic":
        marker.write_bytes(b"decoy-arena-v0:" + token.encode() + b"\n")
    elif defect == "wrong_token":
        marker.write_bytes(MAGIC + secrets.token_hex(8).encode() + b"\n")
    elif defect == "symlink":
        (path / "real").write_bytes(MAGIC + token.encode() + b"\n")
        marker.symlink_to("real")
    elif defect != "missing":
        marker.write_bytes(MAGIC + token.encode() + b"\n")
    if defect not in ("missing", "symlink"):
        os.chmod(marker, 0o644 if defect == "wrong_mode" else 0o600)
    os.chmod(path, 0o700)
    return path
