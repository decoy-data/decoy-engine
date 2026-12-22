"""NO-OWN-VALUE S2-bind-native: a native draw counts only a validated call, and owes one per batch.

The kernel invocation count is the evidence behind every `native_calls` and backend claim, so a
call is booked only after its whole result passes the existing validators, and a batch that owed
a draw but completed none fails closed at the kernel boundary (never an idle batch).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine._opaque import OpaqueBox
from decoy_engine.execution._unified_slice import UnifiedSliceInvariantError
from decoy_engine.execution.native import _operator_step
from decoy_engine.execution.native._operator_params import FakerParams
from decoy_engine.execution.native.draw import _faker_array, keyed_uuid_array
from decoy_engine.execution.native.draw._faker_array import sample_faker_array_positional
from decoy_engine.generation.pool import GenerationError
from tests.acceptance.no_own_value._cases import CANDIDATE_KEYS, real_pool
from tests.physical.test_unified_slice_faker import (
    NEEDS_COMPANION,
    Case,
    faker_column,
    string_source,
)
from tests.physical.test_unified_slice_positional import (
    FAKER_OP,
    _assemble_one,
    _faker_params,
    _recorded,
)

POOL = ["a", "b", "c", "d"]
NS = "ns"


class _PositionalKernel:
    """A positional index kernel that returns one fixed index per key."""

    def __init__(self, index: int) -> None:
        self._index = index

    def derive_position_index_batch(self, positions: Any, **_kw: Any) -> pa.Array:
        return pa.array([self._index] * len(positions), type=pa.uint64())


# -- only a validated positional result is counted ---------------------------------------------


@pytest.mark.parametrize("source", [["x"], [None]], ids=["valid_source_row", "null_source_row"])
def test_an_out_of_range_positional_index_is_refused_and_not_counted(
    source: list[str | None],
) -> None:
    pool = real_pool(POOL)
    calls: list[int] = []
    with pytest.raises(GenerationError) as caught:
        sample_faker_array_positional(
            pa.array(source, type=pa.string()),
            pool=pool,
            row_offset=0,
            job_seed=b"\x01" * 8,
            namespace=NS,
            index_kernel=_PositionalKernel(pool.size),  # type: ignore[arg-type]
            native_threads=None,
            site="mask.faker_nondeterministic",
            kernel_calls=calls,
        )
    assert caught.value.code == reasons.runtime.INDEX_BATCH_OUT_OF_BOUNDS
    assert calls == []


def test_a_malformed_uuid_token_is_refused_and_not_counted() -> None:
    class _ShortTokens:
        def derive_batch(self, values: pa.Array, **_kw: Any) -> pa.Array:
            return pa.array(["abc"] * len(values), type=pa.string())

    calls: list[int] = []
    with pytest.raises(ValueError, match="32 hex"):
        keyed_uuid_array(
            pa.array(["x"], type=pa.string()),
            key=OpaqueBox(CANDIDATE_KEYS[0]),
            namespace=NS,
            hash_kernel=_ShortTokens(),  # type: ignore[arg-type]
            native_threads=None,
            kernel_calls=calls,
        )
    assert calls == []


# -- an owed draw that completes no call fails closed at the kernel boundary --------------------


def _bypass_positional(source: Any, **_kw: Any) -> pa.Array:
    return pa.array(["a"] * len(source), type=pa.string())


def _step(params: FakerParams, source: list[str | None]) -> Any:
    return _operator_step.run_kernel_step(
        params,
        pa.array(source, type=pa.string()),
        mask_key=CANDIDATE_KEYS[0],
        native_threads=None,
        index_kernel=_PositionalKernel(0),  # type: ignore[arg-type]
        pool=real_pool(POOL),
        job_seed=b"\x01" * 8,
    )


_POSITIONAL = FakerParams(NS, positional=True, selection_namespace="sel")
_KEYED = FakerParams(NS)


@pytest.mark.parametrize("source", [["x", None], [None, None]], ids=["valid_row", "all_null"])
def test_a_skipped_positional_draw_on_nonempty_input_raises(
    monkeypatch: pytest.MonkeyPatch, source: list[str | None]
) -> None:
    monkeypatch.setattr(_faker_array, "sample_faker_array_positional", _bypass_positional)
    with pytest.raises(AssertionError, match="owed a kernel call"):
        _step(_POSITIONAL, source)


def test_a_skipped_keyed_draw_on_a_valid_row_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_faker_array, "sample_faker_array", _bypass_positional)
    with pytest.raises(AssertionError, match="owed a kernel call"):
        _step(_KEYED, [None, "x"])


def test_a_keyed_batch_of_nulls_owes_nothing_and_stays_idle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(_faker_array, "sample_faker_array", _bypass_positional)
    result = _step(_KEYED, [None, None])
    assert (result.idle, result.nothing_owed, result.backend) == (True, True, None)


def test_an_empty_positional_batch_owes_nothing_and_stays_idle() -> None:
    result = _step(_POSITIONAL, [])
    assert (result.idle, result.nothing_owed, result.backend) == (True, True, None)


def test_each_batch_is_checked_so_an_earlier_good_call_cannot_hide_a_later_skip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    good = _step(_POSITIONAL, ["x"])
    assert good.backend is not None and not good.idle
    monkeypatch.setattr(_faker_array, "sample_faker_array_positional", _bypass_positional)
    with pytest.raises(AssertionError, match="owed a kernel call"):
        _step(_POSITIONAL, ["y"])


# -- the unified evidence reads the per-batch decision, never a bare idle count ----------------


def test_a_positional_node_with_a_row_and_no_booked_draw_raises() -> None:
    evidence = _recorded(FAKER_OP, compiled=False, rows=1)
    evidence.nothing_owed_batches = 0
    with pytest.raises(UnifiedSliceInvariantError, match="positive"):
        _assemble_one("faker", FAKER_OP, evidence, _faker_params(positional=True))


def test_a_node_whose_every_batch_owed_nothing_passes() -> None:
    evidence = _recorded(FAKER_OP, compiled=False, rows=3)
    evidence.nothing_owed_batches = 1
    out = _assemble_one("faker", FAKER_OP, evidence, _faker_params(positional=False))
    assert out["compiled_kernel_executed"] is False


@NEEDS_COMPANION
def test_a_skipped_draw_on_the_unified_route_is_an_invariant_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = _faker_array.sample_faker_array

    def _uncounted(*args: Any, **kwargs: Any) -> pa.Array:
        kwargs.pop("kernel_calls", None)
        return real(*args, **kwargs)

    monkeypatch.setattr(_faker_array, "sample_faker_array", _uncounted)
    case = Case(tmp_path, string_source(20), [faker_column()])
    with pytest.raises(UnifiedSliceInvariantError):
        case.run(lane=True)
