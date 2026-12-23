"""NO-OWN-VALUE S2-bind-native: the native faker draw never delivers a row its own value.

AT-N7 (native cells), AT-N12 (native), AT-D2c (native chunked) and the redraw faults of the native
index kernel. The direct tests call `sample_faker_array`, the one funnel every native route ends
in, with the pure-Python reference kernel, so they run without the compiled companion. The
pipeline tests that drive the native chunked route need the companion, so they live in
`tests/native/test_no_own_value_native_routes.py`, the directory a companion CI job runs.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.errors import DecoyError
from decoy_engine.execution.native._index_ext import reference_index_derivation
from decoy_engine.execution.native.draw._faker_array import (
    sample_faker_array,
    sample_faker_array_positional,
)
from decoy_engine.generation.pool import GenerationError, computed_draw_spec
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from tests.acceptance.no_own_value._cases import (
    CANDIDATE_KEYS,
    computed_namespace,
    first_key,
    own_cells,
    real_pool,
    scalar_first,
    scalar_pick,
)

CHOICE = "random_choice"
NS = "ns"
THREADS = 3
POOL = ["a", "b", "c", "d", "e", "f"]


class _Kernel:
    """The reference index kernel, recording each call and optionally faulting a redraw."""

    def __init__(self, fault: Callable[[int, int], object] | None = None) -> None:
        self.calls: list[tuple[int, str, int, int | None]] = []
        self._fault = fault
        self._real = reference_index_derivation()

    def derive_index_batch(
        self,
        values: pa.Array,
        *,
        mask_key: bytes | None,
        namespace: str,
        pool_size: int,
        native_threads: int | None = None,
    ) -> object:
        self.calls.append((len(values), namespace, pool_size, native_threads))
        good = self._real.derive_index_batch(
            values,
            mask_key=mask_key,
            namespace=namespace,
            pool_size=pool_size,
            native_threads=native_threads,
        )
        if self._fault is not None and namespace.endswith(OWN_SUFFIX):
            return self._fault(len(values), pool_size)
        return good


def _run(source: list[str | None], pool: Any, key: bytes, kernel: _Kernel | None = None) -> list:
    out = sample_faker_array(
        pa.array(source, type=pa.string()),
        pool=pool,
        namespace=NS,
        mask_key=key,
        index_kernel=kernel or _Kernel(),  # type: ignore[arg-type]
        native_threads=THREADS,
    )
    return out.to_pylist()


def _own(source: list[str | None], delivered: list) -> int:
    return own_cells(pd.Series(source, dtype=object), pd.Series(delivered, dtype=object))


def _self_pick_key(cell: str = "c") -> bytes:
    return first_key(lambda k: POOL[scalar_first(k, NS, cell, len(POOL))] == cell)


# -- AT-N7 native, direct --------------------------------------------------------------------


def test_n7_a_pinned_self_pick_is_redrawn_over_the_allowed_slots() -> None:
    key = _self_pick_key()
    source: list[str | None] = ["c", None, "a", "zz", "c", None, "b"]
    got = _run(source, real_pool(POOL), key)
    for cell, value in zip(source, got, strict=True):
        if cell is None:
            assert value is None
        elif cell in POOL:
            assert value == scalar_pick(POOL, cell, key, NS)
        else:
            assert value == POOL[scalar_first(key, NS, cell, len(POOL))]
    assert got[0] != "c"


def test_n7_no_candidate_key_delivers_a_row_its_own_value() -> None:
    source: list[str | None] = [*POOL, None, *POOL]
    pool = real_pool(POOL)
    for key in CANDIDATE_KEYS:
        assert _own(source, _run(source, pool, key)) == 0


def test_n7_a_computed_choice_goes_through_the_same_funnel() -> None:
    spec = computed_draw_spec("mask", CHOICE, {"elements": POOL})
    assert spec is not None
    ns = computed_namespace(CHOICE)
    key = first_key(lambda k: POOL[scalar_first(k, ns, "c", len(POOL))] == "c")
    out = sample_faker_array(
        pa.array(["c", "a", None, "c"], type=pa.string()),
        pool=spec,
        namespace=ns,
        mask_key=key,
        index_kernel=_Kernel(),  # type: ignore[arg-type]
        native_threads=None,
    ).to_pylist()
    assert out[0] == scalar_pick(POOL, "c", key, ns) != "c"
    assert out[0] == out[3]
    assert out[2] is None


def test_n7_a_batch_with_no_valid_row_draws_nothing_and_refuses_nothing() -> None:
    kernel = _Kernel()
    got = _run([None, None], real_pool(["only"]), CANDIDATE_KEYS[0], kernel)
    assert got == [None, None]
    assert kernel.calls == []


# -- kernel invocation count (one source for every caller's native_calls and evidence) -------


def test_the_count_is_zero_for_a_deterministic_batch_of_nulls() -> None:
    kernel = _Kernel()
    calls: list[int] = []
    sample_faker_array(
        pa.array([None, None, None], type=pa.string()),
        pool=real_pool(POOL),
        namespace=NS,
        mask_key=CANDIDATE_KEYS[0],
        index_kernel=kernel,  # type: ignore[arg-type]
        native_threads=None,
        kernel_calls=calls,
    )
    assert calls == [] and kernel.calls == []


def test_the_count_is_one_for_a_positional_batch_of_nulls() -> None:
    class _Positional:
        seen = 0

        def derive_position_index_batch(self, positions: Any, **_kw: Any) -> pa.Array:
            self.seen += 1
            return pa.array([0] * len(positions), type=pa.uint64())

    kernel = _Positional()
    calls: list[int] = []
    out = sample_faker_array_positional(
        pa.array([None, None, None], type=pa.string()),
        pool=real_pool(POOL),
        row_offset=0,
        job_seed=b"\x01" * 8,
        namespace=NS,
        index_kernel=kernel,  # type: ignore[arg-type]
        native_threads=None,
        site="mask.faker_nondeterministic",
        kernel_calls=calls,
    )
    assert out.to_pylist() == [None, None, None]
    assert calls == [1] and kernel.seen == 1


def test_the_count_is_two_for_a_pinned_self_pick() -> None:
    kernel = _Kernel()
    calls: list[int] = []
    sample_faker_array(
        pa.array(["c", "a"], type=pa.string()),
        pool=real_pool(POOL),
        namespace=NS,
        mask_key=_self_pick_key(),
        index_kernel=kernel,  # type: ignore[arg-type]
        native_threads=None,
        kernel_calls=calls,
    )
    assert calls == [1, 1] and len(kernel.calls) == 2


def test_a_faulted_draw_is_not_counted_as_completed() -> None:
    kernel = _Kernel(lambda n, size: [0] * n)
    calls: list[int] = []
    with pytest.raises(GenerationError):
        sample_faker_array(
            pa.array(["c", "a"], type=pa.string()),
            pool=real_pool(POOL),
            namespace=NS,
            mask_key=_self_pick_key(),
            index_kernel=kernel,  # type: ignore[arg-type]
            native_threads=None,
            kernel_calls=calls,
        )
    assert calls == [1] and len(kernel.calls) == 2


# -- redraw faults ----------------------------------------------------------------------------

_FAULTS: list[Any] = [
    pytest.param(
        lambda n, size: pa.array([0] * n, type=pa.int64()),
        reasons.runtime.INDEX_BATCH_TYPE_MISMATCH,
        id="type",
    ),
    pytest.param(
        lambda n, size: pa.array([0] * (n + 1), type=pa.uint64()),
        reasons.runtime.INDEX_BATCH_LENGTH_MISMATCH,
        id="length",
    ),
    pytest.param(
        lambda n, size: pa.array([None] * n, type=pa.uint64()),
        reasons.runtime.INDEX_BATCH_NULL_MASK_MISMATCH,
        id="null_mask",
    ),
    pytest.param(
        lambda n, size: pa.array([size] * n, type=pa.uint64()),
        reasons.runtime.INDEX_BATCH_OUT_OF_BOUNDS,
        id="bound_is_the_reduced_size",
    ),
    pytest.param(
        lambda n, size: list(range(n)), reasons.runtime.INDEX_BATCH_TYPE_MISMATCH, id="list"
    ),
]


@pytest.mark.parametrize(("fault", "code"), _FAULTS)
def test_a_fault_on_the_redraw_only_is_refused_with_the_existing_code(
    fault: Callable[[int, int], object], code: str
) -> None:
    key = _self_pick_key()
    kernel = _Kernel(fault)
    source: list[str | None] = ["c", "a", None, "c"]
    with pytest.raises(GenerationError) as caught:
        _run(source, real_pool(POOL), key, kernel)
    assert caught.value.code == code
    # First call: the three valid rows at the pool size. Redraw: the two own rows, the reduced
    # bound (one excluded slot) and the suffixed namespace, with the same thread count.
    assert kernel.calls == [
        (3, NS, len(POOL), THREADS),
        (2, NS + OWN_SUFFIX, len(POOL) - 1, THREADS),
    ]


def test_a_valid_redraw_with_interleaved_nulls_lands_on_the_valid_rows() -> None:
    key = _self_pick_key()
    kernel = _Kernel()
    source: list[str | None] = [None, "c", None, "a", "c", None]
    got = _run(source, real_pool(POOL), key, kernel)
    assert [v is None for v in got] == [c is None for c in source]
    assert got[1] == got[4] == scalar_pick(POOL, "c", key, NS) != "c"
    assert got[3] == scalar_pick(POOL, "a", key, NS)
    assert kernel.calls[0][0] == 3
    assert [c[1] for c in kernel.calls[1:]] == [NS + OWN_SUFFIX]


# -- AT-N12 native ----------------------------------------------------------------------------


def _choice_refusal(elements: list[str], source: list[str | None]) -> DecoyError:
    spec = computed_draw_spec("mask", CHOICE, {"elements": elements})
    assert spec is not None
    with pytest.raises(DecoyError) as caught:
        sample_faker_array(
            pa.array(source, type=pa.string()),
            pool=spec,
            namespace=computed_namespace(CHOICE),
            mask_key=CANDIDATE_KEYS[0],
            index_kernel=_Kernel(),  # type: ignore[arg-type]
            native_threads=None,
        )
    return caught.value


@pytest.mark.parametrize(
    ("elements", "source"),
    [(["Y", "N"], ["Y", "N", "Y"]), (["1", "1.0", "2"], ["1", "2"])],
    ids=["two_keys", "equal_spellings"],
)
def test_n12_a_forced_swap_is_refused_before_any_draw(
    elements: list[str], source: list[str]
) -> None:
    error = _choice_refusal(elements, list(source))
    assert getattr(error, "code", None) == reasons.runtime.OWN_VALUE_FORCED_SWAP
    text = str(error)
    for cell in {*elements, *source}:
        assert f"'{cell}'" not in text and f'"{cell}"' not in text


def test_n12_a_two_key_set_over_unrelated_sources_delivers() -> None:
    spec = computed_draw_spec("mask", CHOICE, {"elements": ["Y", "N"]})
    assert spec is not None
    out = sample_faker_array(
        pa.array(["x", None, "y"], type=pa.string()),
        pool=spec,
        namespace=computed_namespace(CHOICE),
        mask_key=CANDIDATE_KEYS[0],
        index_kernel=_Kernel(),  # type: ignore[arg-type]
        native_threads=None,
    ).to_pylist()
    assert out[1] is None
    assert out[0] in {"Y", "N"} and out[2] in {"Y", "N"}
