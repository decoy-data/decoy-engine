"""NTD-S1b A3 and A4: the run's thread count reaches the index draws and the FF1 pool.

Plan: docs/plans/2026-11-22-native-threads-default.md, section 5 (S1b). A3: under a two-core
affinity or a two-core cgroup quota the run, the kernel call and the FF1 pool all see 2. A4: two
runs in one process each see their own explicit count, and no budget is left behind after a failed
run.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine.determinism._positional_prf import POSITIONAL_SITES
from decoy_engine.execution import pipeline
from decoy_engine.execution._strategies import _fpe
from decoy_engine.execution.pipeline import _host, run_native_threads, run_native_threads_budget
from decoy_engine.generation.pool import _sampler
from tests.parity import _gap9_jobs as jobs
from tests.unit.execution.run_stream.test_e1d_detect_usable_cpus import _v2

pytestmark = pytest.mark.serial  # patches the host probe and the shared kernel loader


class _Recorder:
    """The reference index kernel, noting the count each call was handed."""

    def __init__(self, *, fail: bool = False) -> None:
        self.seen: list[int | None] = []
        self._fail = fail
        self._real = _sampler.reference_index_kernel()

    def derive_index_batch(self, values: Any, **kw: Any) -> Any:
        self.seen.append(kw.get("native_threads"))
        if self._fail:
            raise RuntimeError("kernel refused")
        return self._real.derive_index_batch(values, **kw)

    def derive_position_index_batch(self, positions: Any, **kw: Any) -> Any:
        self.seen.append(kw.get("native_threads"))
        return self._real.derive_position_index_batch(positions, **kw)


def _draw(kernel: Any) -> None:
    _sampler.derive_validated_indices(
        pa.array(["a", "b", "c"]).to_pylist(),
        mask_key=bytes(32),
        namespace="ns",
        pool_size=7,
        kernel=kernel,
    )


class _PositionalRecorder:
    """The reference kernel, noting the count each positional call was handed."""

    def __init__(self) -> None:
        self.seen: list[int | None] = []
        self._real = _sampler.reference_index_kernel()

    def derive_position_index_batch(self, positions: Any, **kw: Any) -> Any:
        self.seen.append(kw.get("native_threads"))
        return self._real.derive_position_index_batch(positions, **kw)


def _positional_draw(kernel: Any) -> None:
    _sampler.derive_positional_indices(
        np.arange(3, dtype=np.uint64),
        root=bytes(32),
        namespace="ns",
        site=next(iter(POSITIONAL_SITES)),
        pool_size=7,
        kernel=kernel,
    )


def test_positional_draw_gets_the_run_budget_and_none_outside_a_run() -> None:
    rec = _PositionalRecorder()
    _positional_draw(rec)
    with run_native_threads(3):
        _positional_draw(rec)
    _positional_draw(rec)
    assert rec.seen == [None, 3, None]


def test_no_budget_outside_a_run_and_no_count_is_passed() -> None:
    rec = _Recorder()
    _draw(rec)
    assert run_native_threads_budget() is None
    assert rec.seen == [None]


def test_budget_is_read_by_the_index_draw_and_cleared_on_exit() -> None:
    rec = _Recorder()
    with run_native_threads(3):
        assert run_native_threads_budget() == 3
        _draw(rec)
    assert run_native_threads_budget() is None
    assert rec.seen == [3]


def test_budget_is_cleared_when_the_body_raises() -> None:
    with pytest.raises(RuntimeError), run_native_threads(5):
        raise RuntimeError("boom")
    assert run_native_threads_budget() is None


def _job(tmp_path: Path) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    return jobs.seq_job(tmp_path, legacy_faker=True)


def _patch_pool(monkeypatch: pytest.MonkeyPatch, rec: _Recorder) -> None:
    """Serve the pool draws from `rec`, and keep the run on the Python sequential route.

    With the companion present the sequential route binds its own kernels, each carrying the
    run's count, and the faker column never reaches `_sampler`. Hiding the companion keeps the
    legacy pool sampler, the draw these tests watch, in play with or without a build."""
    monkeypatch.setitem(sys.modules, "decoy_engine_native", None)
    monkeypatch.setattr(_sampler, "compiled_index_kernel", lambda: rec)


def test_two_runs_in_one_process_each_see_their_own_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = _Recorder()
    _patch_pool(monkeypatch, rec)
    config, sources = _job(tmp_path)
    jobs.run_seq(config, sources, native_threads=3)
    first = set(rec.seen)
    rec.seen.clear()
    jobs.run_seq(config, sources, native_threads=5)
    assert first == {3}
    assert set(rec.seen) == {5}
    assert run_native_threads_budget() is None


def test_no_budget_is_left_after_a_failed_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rec = _Recorder(fail=True)
    _patch_pool(monkeypatch, rec)
    config, sources = _job(tmp_path)
    with pytest.raises(Exception):
        jobs.run_seq(config, sources, native_threads=4)
    assert rec.seen, "the failing kernel was never reached, so the test proved nothing"
    assert run_native_threads_budget() is None


def _two_core_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "root"
    _v2(root, "/worker", {"sys/fs/cgroup/worker/cpu.max": "200000 100000\n"})
    real = _host.detect_usable_cpus

    def quota(**_: object) -> int:
        return real(fs_root=root, affinity=8)

    # The default budget reads the detector from `_host`; FF1 reads it from the public facade.
    monkeypatch.setattr(_host, "detect_usable_cpus", quota)
    monkeypatch.setattr(pipeline, "detect_usable_cpus", quota)


def test_quota_of_two_cores_reaches_the_run_and_the_kernel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _two_core_quota(tmp_path, monkeypatch)
    rec = _Recorder()
    _patch_pool(monkeypatch, rec)
    config, sources = _job(tmp_path)
    result = jobs.run_seq(config, sources)
    assert result.quality_metrics["execution"]["native_threads"] == {"count": 2, "source": "auto"}
    assert set(rec.seen) == {2}


def test_quota_of_two_cores_sizes_the_python_ff1_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Python FF1 path is driven directly: with the companion present the sequential route
    sends FPE through the native kernel and never builds this pool."""
    _two_core_quota(tmp_path, monkeypatch)
    pools: list[int] = []
    real_pool = _fpe.ThreadPoolExecutor

    def _spy_pool(max_workers: int) -> Any:
        pools.append(max_workers)
        return real_pool(max_workers=max_workers)

    monkeypatch.setattr(_fpe, "ThreadPoolExecutor", _spy_pool)
    run_count = _host.native_threads_for_run(None).count
    assert run_count == 2
    handler = _fpe.FpeStrategyHandler(chunk_count=8)
    values = [f"{i:04d}" for i in range(40)]
    with run_native_threads(run_count):
        out = handler._encrypt_values(values, lambda v: v[::-1])
    assert out == [v[::-1] for v in values]
    assert pools == [2]


def test_an_explicit_request_above_the_quota_does_not_oversubscribe_the_ff1_pool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _two_core_quota(tmp_path, monkeypatch)
    pools: list[int] = []
    real_pool = _fpe.ThreadPoolExecutor

    def _spy_pool(max_workers: int) -> Any:
        pools.append(max_workers)
        return real_pool(max_workers=max_workers)

    monkeypatch.setattr(_fpe, "ThreadPoolExecutor", _spy_pool)
    assert _host.native_threads_for_run(8).count == 8
    handler = _fpe.FpeStrategyHandler(chunk_count=8)
    with run_native_threads(8):
        handler._encrypt_values([f"{i:04d}" for i in range(40)], lambda v: v)
    assert pools == [2]


_CHILD = textwrap.dedent(
    """
    import os, sys
    os.sched_setaffinity(0, set(sorted(os.sched_getaffinity(0))[:2]))
    from decoy_engine.execution.pipeline import native_threads_for_run
    from decoy_engine.execution.pipeline import native_thread_clamp
    print(native_threads_for_run(None).count, native_thread_clamp(64)["applied"])
    """
)


@pytest.mark.skipif(
    not hasattr(os, "sched_setaffinity") or len(os.sched_getaffinity(0)) < 3,
    reason="needs a Linux host with at least three usable cores",
)
def test_a_child_pinned_to_two_cpus_resolves_two() -> None:
    out = subprocess.run(  # noqa: S603  fixed argv, the test's own interpreter
        [sys.executable, "-c", _CHILD],
        check=True,
        capture_output=True,
        text=True,
        env={k: v for k, v in os.environ.items() if k != "DECOY_NATIVE_MASK_THREAD_KNEE"},
    ).stdout.split()
    count, applied = out
    assert count == "2"
    assert applied in ("2", "None")  # None when the companion is absent
