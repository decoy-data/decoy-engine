"""`peak_rss_mb` reads ru_maxrss in the platform's unit when VmHWM is unavailable."""

from __future__ import annotations

import resource
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from decoy_engine.execution import _isolated_common as common


@pytest.fixture(autouse=True)
def _no_proc_status(monkeypatch: pytest.MonkeyPatch) -> None:
    real = Path.read_text

    def read_text(self: Path, *a: object, **k: object) -> str:
        if str(self) == "/proc/self/status":
            raise OSError("unreadable")
        return real(self, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", read_text)


def _fake_rusage(monkeypatch: pytest.MonkeyPatch, value: int) -> None:
    monkeypatch.setattr(resource, "getrusage", lambda _who: SimpleNamespace(ru_maxrss=value))


def test_macos_ru_maxrss_is_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    _fake_rusage(monkeypatch, 160 * 1024 * 1024)
    assert common.peak_rss_mb() == 160.0


def test_linux_ru_maxrss_is_kibibytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    _fake_rusage(monkeypatch, 160 * 1024)
    assert common.peak_rss_mb() == 160.0
