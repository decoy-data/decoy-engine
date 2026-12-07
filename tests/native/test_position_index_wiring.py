"""A17: the positional PRF entry is reachable on the index kernel and safe to miss.

NATIVE-THREADS-DEFAULT S2c. Nothing in a run calls the entry yet. These tests pin the four
stages (the known-answer constant, the loader, the status probe, the checked entry) and every
place a kernel object enters the engine: a companion that lacks the new symbol, or answers it
wrongly, is declined at load or bound to the reference, and never gives an `AttributeError`
at the first positional draw.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest

from decoy_engine.determinism import DeterminismError, derive_positional_indices
from decoy_engine.execution._sequential_native import _load_index
from decoy_engine.execution.native._companion_status import (
    native_companion_status,
    native_kernel_availability,
)
from decoy_engine.execution.native._crypto_ext import _EXPECTED_ABI_VERSION
from decoy_engine.execution.native._index_ext import (
    POSITION_INDEX_KAT,
    CryptoExtensionUnavailableError,
    load_compiled_index_kernel,
    reference_index_derivation,
)
from decoy_engine.execution.native.draw._kernels import BoundFakerKernel
from decoy_engine.generation.pool import _sampler
from decoy_engine.generation.pool._errors import GenerationError
from decoy_engine.generation.pool._sampler import derive_positional_indices as checked_entry

from ._position_stub_support import reference_position_fn

_KAT_FILE = (
    Path(__file__).resolve().parents[2]
    / "decoy-engine-native"
    / "vectors"
    / "positional_prf_kat.json"
)
_ABSENT = object()
_ROOT = bytes(range(32))
_COMPANION_PRESENT = importlib.util.find_spec("decoy_engine_native") is not None


def _reference_index_fn(values: pa.Array, **kwargs: Any) -> pa.Array:
    return reference_index_derivation().derive_index_batch(
        values,
        mask_key=kwargs["mask_key"],
        namespace=kwargs["namespace"],
        pool_size=kwargs["pool_size"],
    )


def _install_stub_companion(
    monkeypatch: pytest.MonkeyPatch,
    *,
    position: Callable[..., pa.Array] | object = reference_position_fn,
    abi: str = _EXPECTED_ABI_VERSION,
) -> None:
    """A stand-in `decoy_engine_native._kernel`; `position=_ABSENT` leaves the symbol out."""
    kernel = types.ModuleType("decoy_engine_native._kernel")
    kernel.abi_version = lambda: abi  # type: ignore[attr-defined]
    kernel.derive_index_batch = _reference_index_fn  # type: ignore[attr-defined]
    if position is not _ABSENT:
        kernel.derive_position_index_batch = position  # type: ignore[attr-defined]
    package = types.ModuleType("decoy_engine_native")
    package._kernel = kernel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "decoy_engine_native", package)
    monkeypatch.setitem(sys.modules, "decoy_engine_native._kernel", kernel)
    monkeypatch.setattr(_sampler, "_COMPILED_INDEX_KERNEL_LOADED", False)


def _wrong_position_fn(positions: pa.Array, **kwargs: Any) -> pa.Array:
    return pa.array([0] * len(positions), type=pa.uint64())


# -- stage 1: the known-answer constant ---------------------------------------------------------


def test_position_kat_matches_the_python_reference_and_the_vector_file() -> None:
    kat = POSITION_INDEX_KAT
    reference = derive_positional_indices(
        kat.root,
        kat.namespace,
        site=kat.site,
        positions=np.array(kat.positions, dtype=np.uint64),
        pool_size=kat.pool_size,
    )
    assert tuple(int(i) for i in reference) == kat.expected
    cases = json.loads(_KAT_FILE.read_text())["index_cases"]
    assert any(
        bytes.fromhex(c["root_hex"]) == kat.root
        and c["namespace"] == kat.namespace
        and c["site"] == kat.site
        and c["pool_size"] == kat.pool_size
        and tuple(int(p) for p in c["positions"]) == kat.positions
        and tuple(c["expected_index"]) == kat.expected
        for c in cases
    )


# -- stage 2: the loader ------------------------------------------------------------------------


def test_loader_refuses_a_companion_without_the_symbol(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_stub_companion(monkeypatch, position=_ABSENT)
    with pytest.raises(CryptoExtensionUnavailableError) as info:
        load_compiled_index_kernel()
    assert "too old" in str(info.value)
    assert "derive_position_index_batch" in str(info.value)


def test_loader_refuses_a_wrong_position_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_stub_companion(monkeypatch, position=_wrong_position_fn)
    with pytest.raises(CryptoExtensionUnavailableError) as info:
        load_compiled_index_kernel()
    assert "known-answer" in str(info.value)
    assert "derive_position_index_batch" in str(info.value)


def test_loader_refuses_a_raising_position_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raises(positions: pa.Array, **kwargs: Any) -> pa.Array:
        raise RuntimeError("boom")

    _install_stub_companion(monkeypatch, position=_raises)
    with pytest.raises(CryptoExtensionUnavailableError):
        load_compiled_index_kernel()


def test_loader_accepts_a_good_companion_and_the_wrapper_matches_the_reference(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_stub_companion(monkeypatch)
    compiled = load_compiled_index_kernel()
    reference = reference_index_derivation()
    positions = np.arange(50, dtype=np.uint64)
    kwargs: dict[str, Any] = {
        "root": _ROOT,
        "namespace": "pool.city",
        "site": "mask.categorical_nondeterministic",
        "pool_size": 97,
    }
    got = compiled.derive_position_index_batch(positions, **kwargs)
    assert got.type == pa.uint64()
    assert got.to_pylist() == reference.derive_position_index_batch(positions, **kwargs).to_pylist()


def test_wrappers_refuse_an_unknown_site_with_the_same_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_stub_companion(monkeypatch)
    for kernel in (load_compiled_index_kernel(), reference_index_derivation()):
        with pytest.raises(ValueError, match="unknown positional site"):
            kernel.derive_position_index_batch(
                np.zeros(2, dtype=np.uint64),
                root=_ROOT,
                namespace="n",
                site="mask.nope",
                pool_size=5,
            )


def test_compiled_wrapper_translates_coded_kernel_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def _coded(positions: pa.Array, **kwargs: Any) -> pa.Array:
        if kwargs["namespace"] == "":
            raise ValueError("namespace_empty: namespace must not be empty")
        return reference_position_fn(positions, **kwargs)

    _install_stub_companion(monkeypatch, position=_coded)
    with pytest.raises(DeterminismError) as info:
        load_compiled_index_kernel().derive_position_index_batch(
            np.zeros(1, dtype=np.uint64),
            root=_ROOT,
            namespace="",
            site="mask.faker_nondeterministic",
            pool_size=5,
        )
    assert info.value.code == "namespace_empty"


# -- stage 3: the status probe ------------------------------------------------------------------


@pytest.mark.parametrize("position", [_ABSENT, _wrong_position_fn])
def test_status_is_never_present_ok_when_the_entry_is_missing_or_wrong(
    monkeypatch: pytest.MonkeyPatch, position: object
) -> None:
    _install_stub_companion(monkeypatch, position=position)
    monkeypatch.setattr(importlib.util, "find_spec", lambda *a, **k: object())
    status = native_companion_status()
    assert not status.ok
    assert status.reason in ("load-error", "kat-corrupt")
    assert status.cause is not None
    assert native_kernel_availability().index is False


# -- stage 4: the injection points --------------------------------------------------------------


def test_the_sampler_and_the_sequential_route_decline_a_companion_without_the_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_stub_companion(monkeypatch, position=_ABSENT)
    assert _sampler.compiled_index_kernel() is None
    with pytest.raises(CryptoExtensionUnavailableError):
        _load_index(None)


class _IndexOnlyKernel:
    """A kernel object from before the new method: HMAC index only."""

    def derive_index_batch(self, values: Any, **kwargs: Any) -> pa.Array:
        raise AssertionError("not called")


def test_the_faker_binding_swaps_a_kernel_without_the_method_for_the_reference() -> None:
    bound = BoundFakerKernel.bind(_IndexOnlyKernel(), None)  # type: ignore[arg-type]
    assert bound.compiled is False
    assert hasattr(bound.kernel, "derive_position_index_batch")
    full = BoundFakerKernel.bind(reference_index_derivation(), None)
    assert full.compiled is True


# -- the checked entry --------------------------------------------------------------------------


def test_checked_entry_matches_the_reference_and_returns_a_numpy_array() -> None:
    positions = np.arange(20, dtype=np.uint64)
    got = checked_entry(
        positions, root=_ROOT, namespace="n", site="mask.faker_computed_position", pool_size=11
    )
    want = derive_positional_indices(
        _ROOT, "n", site="mask.faker_computed_position", positions=positions, pool_size=11
    )
    assert isinstance(got, np.ndarray)
    assert got.tolist() == want.tolist()


def test_checked_entry_refuses_a_pool_size_before_anything_else() -> None:
    with pytest.raises(DeterminismError) as info:
        checked_entry(
            np.zeros(1, dtype=np.uint64),
            root=b"bad",
            namespace="n",
            site="mask.faker_nondeterministic",
            pool_size=0,
        )
    assert info.value.code == "pool_size_invalid"


def test_checked_entry_validates_the_kernel_result() -> None:
    class _OutOfBounds:
        def derive_position_index_batch(self, positions: Any, **kwargs: Any) -> pa.Array:
            return pa.array([kwargs["pool_size"]] * len(positions), type=pa.uint64())

    with pytest.raises(GenerationError):
        checked_entry(
            np.zeros(2, dtype=np.uint64),
            root=_ROOT,
            namespace="n",
            site="mask.faker_nondeterministic",
            pool_size=5,
            kernel=_OutOfBounds(),  # type: ignore[arg-type]
        )


# -- the real companion -------------------------------------------------------------------------


@pytest.mark.skipif(not _COMPANION_PRESENT, reason="needs the abi-5 companion")
def test_real_companion_matches_the_reference_on_every_vector() -> None:
    compiled = load_compiled_index_kernel()
    reference = reference_index_derivation()
    for case in json.loads(_KAT_FILE.read_text())["index_cases"]:
        kwargs: dict[str, Any] = {
            "root": bytes.fromhex(case["root_hex"]),
            "namespace": case["namespace"],
            "site": case["site"],
            "pool_size": case["pool_size"],
        }
        positions = np.array([int(p) for p in case["positions"]], dtype=np.uint64)
        want = case["expected_index"]
        assert compiled.derive_position_index_batch(positions, **kwargs).to_pylist() == want
        assert reference.derive_position_index_batch(positions, **kwargs).to_pylist() == want
    assert native_companion_status().ok
