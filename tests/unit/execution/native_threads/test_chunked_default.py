"""NTD-S1: `run_mask_chunked()` with no `native_threads` uses the usable cores.

Plan: docs/plans/2026-11-22-native-threads-default.md, section 5 (S1) and tests A1, A2. The thread
count never changes output, so the public chunked entry takes the same default `run_pipeline` took
in ENGINE-THREADS-DEFAULT: `None` resolves through `native_threads_for_run`.
"""

from __future__ import annotations

import inspect
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons, run_mask_chunked
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.native import _chunked_entry
from decoy_engine.execution.pipeline import _host
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    TABLE,
    faker_col,
    hash_col,
    key_provider,
    make_config,
    passthrough,
    split,
)

pytestmark = pytest.mark.serial  # patches the host CPU probe

_ROWS = 5000
_CHUNK = 1999  # uneven tail on purpose


def _source() -> pa.Table:
    return pa.table(
        {
            "h": pa.array([f"user{i % 97}@x.example" for i in range(_ROWS)], pa.string()),
            "f": pa.array([f"first{i % 31}" for i in range(_ROWS)], pa.string()),
            "p": pa.array(range(_ROWS), pa.int64()),
        }
    )


def _mask(**kw: Any) -> pa.Table:
    config = make_config([hash_col("h"), faker_col("f"), passthrough("p")])
    chunks = run_mask_chunked(
        config,
        split(_source(), _CHUNK),
        table=TABLE,
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        **kw,
    )
    return pa.concat_tables(list(chunks))


def _ipc_bytes(table: pa.Table) -> bytes:
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table.combine_chunks())
    return sink.getvalue().to_pybytes()


def _spy_threads(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Record the count the public entry hands to the chunk runner (kernel plumbing of an int is
    covered by `test_native_threads_reaches_the_hash_kernel_and_output_is_identical`)."""
    seen: list[Any] = []
    real = _chunked_entry._run_chunked

    def _recording(*args: Any, native_threads: Any = None, **kw: Any) -> Any:
        seen.append(native_threads)
        return real(*args, native_threads=native_threads, **kw)

    monkeypatch.setattr(_chunked_entry, "_run_chunked", _recording)
    return seen


def _patch_cpus(monkeypatch: pytest.MonkeyPatch, cpus: int) -> None:
    monkeypatch.setattr(_host, "detect_usable_cpus", lambda **_: cpus)


def test_public_default_is_none() -> None:
    default = inspect.signature(run_mask_chunked).parameters["native_threads"].default
    assert default is None


def test_default_reaches_the_kernel_as_the_usable_cores(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_cpus(monkeypatch, 3)
    seen = _spy_threads(monkeypatch)
    _mask()
    assert seen
    assert set(seen) == {3}


def test_explicit_count_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_cpus(monkeypatch, 8)
    seen = _spy_threads(monkeypatch)
    _mask(native_threads=2)
    assert set(seen) == {2}


def test_detection_failure_falls_back_to_one(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(**_: Any) -> int:
        raise ExecutionError(
            code=reasons.runtime.CPU_DETECTION_FAILED, message="cpu_limit_unreadable (test)"
        )

    monkeypatch.setattr(_host, "detect_usable_cpus", boom)
    seen = _spy_threads(monkeypatch)
    _mask()
    assert set(seen) == {1}


def test_default_is_capped_at_the_native_maximum(monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.execution.native import MAX_NATIVE_THREADS

    _patch_cpus(monkeypatch, 5000)
    seen = _spy_threads(monkeypatch)
    _mask()
    assert set(seen) == {MAX_NATIVE_THREADS}


@pytest.mark.parametrize("bad", [0, -1, 1025, True, "4"])
def test_invalid_explicit_value_is_still_refused(bad: Any) -> None:
    with pytest.raises(ExecutionError) as caught:
        _mask(native_threads=bad)
    assert caught.value.code == reasons.runtime.INVALID_NATIVE_THREADS


@pytest.mark.parametrize("cpus", [2, 4, 26])
def test_output_bytes_do_not_depend_on_the_default_count(
    monkeypatch: pytest.MonkeyPatch, cpus: int
) -> None:
    """The plan's determinism test: fixed seed, one thread against the new default."""
    _patch_cpus(monkeypatch, cpus)
    one = _mask(native_threads=1)
    default = _mask()
    assert _ipc_bytes(one) == _ipc_bytes(default)


def test_output_bytes_match_with_the_real_host_default() -> None:
    assert _ipc_bytes(_mask(native_threads=1)) == _ipc_bytes(_mask())


def test_denied_affinity_probe_falls_back_to_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real probe failure (not an injected coded error) must not abort a default run."""

    def denied(_pid: int) -> set[int]:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr("os.sched_getaffinity", denied, raising=False)
    monkeypatch.setattr(_host, "_cached_usable_cpus", _host._cached_usable_cpus.__wrapped__)
    seen = _spy_threads(monkeypatch)
    assert _ipc_bytes(_mask()) == _ipc_bytes(_mask(native_threads=1))
    assert seen[0] == 1


def test_affinity_probe_failure_is_a_value_free_coded_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def denied(_pid: int) -> set[int]:
        raise PermissionError(1, "/secret/path")

    monkeypatch.setattr("os.sched_getaffinity", denied, raising=False)
    with pytest.raises(ExecutionError) as caught:
        _host.detect_usable_cpus(fs_root=_host.Path("/nonexistent-root"))
    assert caught.value.code == reasons.runtime.CPU_DETECTION_FAILED
    assert "/secret/path" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None
