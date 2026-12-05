"""Child process for `test_kill_leaves_only_arenas`: run one stage and block once it holds its
first scratch directory, so the parent can kill it mid-stage.

The hook sits on the arena's `create_dir` and, so the test can also fail against a stage that
still makes its own plain directories, on `protected_scratch_dir`."""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from _pytest.monkeypatch import MonkeyPatch

from decoy_engine import fileaccess
from decoy_engine.fileaccess import ScratchArena
from tests.conftest import _install_default_secret
from tests.unit.execution._sample_run_support import VAR
from tests.unit.execution.scratch._stage_probe import run_stage


def _block(sentinel: str) -> None:
    Path(sentinel).write_text("up", encoding="utf-8")
    sys.stdin.read()  # the parent never writes: this waits for SIGKILL


def main(stage: str, work: str, sentinel: str) -> None:
    os.environ[VAR] = "ab" * 32
    _install_default_secret(MonkeyPatch())  # the keyed work the conftest fixture covers in-process
    real_dir = ScratchArena.create_dir
    real_plain = fileaccess.protected_scratch_dir

    def arena_child(self: ScratchArena, component: str) -> ScratchArena:
        child = real_dir(self, component)
        _block(sentinel)
        return child

    @contextlib.contextmanager
    def plain(*args: Any, **kwargs: Any) -> Iterator[Path]:
        with real_plain(*args, **kwargs) as root:
            _block(sentinel)
            yield root

    ScratchArena.create_dir = arena_child  # type: ignore[method-assign]
    fileaccess.protected_scratch_dir = plain  # type: ignore[assignment]
    run_stage(stage, Path(work))


if __name__ == "__main__":
    main(*sys.argv[1:4])
