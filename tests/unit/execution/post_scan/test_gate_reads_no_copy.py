"""The column checks write no value of a source to disk: every temp file is read while they run,
and again after a run is killed in the middle of them. All values are made up."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from decoy_engine.declared_casting import profile_descriptors
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._transactional_sink import ParquetTransactionalSink
from decoy_engine.execution.pipeline.post_scan import _gate, _judge
from decoy_engine.profile import build_lazy_source
from tests.unit.execution.post_scan.test_gate_sees_declared_casts import MASKS, _texts
from tests.unit.execution.post_scan.test_gate_source_spelling import ROUTES, _job

MARK = "zzmarker"
# The checks' own entry points: what they wrote is still there when each is called.
CHECKS = ((_judge, "judge_frames"), (_gate, "run_post_mask"), (_gate, "run_post_mask_tables"))
# Out of core stages the typed input itself, before any check: that is its own writer, not the
# check's, and a separate ticket.
CHECKED_ROUTES = [r for r in ROUTES if r != "out-of-core"]


def _marked() -> dict[str, list[str]]:
    texts = _texts()
    texts["m"] = [f"{MARK}{i}" for i in range(len(texts["s"]))]
    return texts


def _run(folder: Path, route: str, *, sink: bool, **extra: Any) -> Any:
    MASKS["m"] = {"strategy": "hash", "namespace": "m"}
    config = _job(folder, route, _marked())
    sources = {n: build_lazy_source(n, d) for n, d in profile_descriptors(config).items()}
    knobs = dict(ROUTES[route])
    if sink:
        knobs["sink"] = ParquetTransactionalSink(folder / "out")
    return run_pipeline(config, sources, engine_version="no-copy", **knobs, **extra)


def _marked_files(root: Path) -> list[str]:
    found = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        data = path.read_bytes()
        if data[:4] == b"PAR1" and data[-4:] == b"PAR1":
            data = repr(pq.read_table(path).to_pylist()).encode()
        if MARK.encode() in data:
            found.append(path.name)
    return found


@pytest.mark.parametrize("sink", [True, False], ids=["sink", "collected"])
@pytest.mark.parametrize("route", CHECKED_ROUTES)
def test_no_source_value_is_on_disk_while_the_checks_run(
    route: str, sink: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if route == "chunked" and not sink:
        pytest.skip("a stream run needs a sink")
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    monkeypatch.setitem(MASKS, "m", {"strategy": "hash", "namespace": "m"})
    seen: list[list[str]] = []

    def spy_on(module: Any, name: str) -> None:
        real = getattr(module, name)

        def spy(*args: Any, **kwargs: Any) -> Any:
            seen.append(_marked_files(temp))
            result = real(*args, **kwargs)
            seen.append(_marked_files(temp))
            return result

        monkeypatch.setattr(module, name, spy)

    for module, name in CHECKS:
        spy_on(module, name)

    _run(tmp_path, route, sink=sink)

    assert seen and not [files for files in seen if files]


KILLED = """
import os, signal, sys
from pathlib import Path
from decoy_engine.execution.pipeline.post_scan import _judge
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.execution.post_scan import test_gate_reads_no_copy as t

_judge.judge_frames = lambda *a, **k: os.kill(os.getpid(), signal.SIGKILL)
t._run(Path(sys.argv[1]), "sequential", sink=False, key_provider=THROWAWAY_KEY_PROVIDER)
"""


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL is POSIX")
def test_a_run_killed_in_the_checks_leaves_no_source_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))

    done = subprocess.run(  # noqa: S603
        [sys.executable, "-c", KILLED, str(tmp_path)],
        cwd=Path(__file__).parents[4],
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == -9, done.stderr[-2000:]
    assert _marked_files(temp) == []
