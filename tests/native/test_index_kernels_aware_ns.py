"""The reference index kernel and the compiled one key an aware-ns timestamp column the same.

Lives under tests/native so the companion-present lane runs it (ci/companion-runs.toml covers the
directory); the unit lane has no companion and could only skip it.
"""

from __future__ import annotations

import pandas as pd
import pyarrow as pa
import pytest

SEED = bytes(range(32))
_BASE = pd.Timestamp("2024-01-01", tz="UTC")
_NS_APART = [_BASE, _BASE + pd.Timedelta(1, "ns")]


def test_both_index_kernels_agree_on_aware_ns_timestamps() -> None:
    """The reference keys the raw scalars; the compiled kernel keys the typed Arrow array. Equal."""
    from decoy_engine.execution.native._crypto_ext import CryptoExtensionUnavailableError
    from decoy_engine.execution.native._index_ext import (
        load_compiled_index_kernel,
        reference_index_derivation,
    )

    try:
        compiled = load_compiled_index_kernel()
    except CryptoExtensionUnavailableError:
        pytest.skip("needs the native companion")
    arrow = pa.array(_NS_APART, type=pa.timestamp("ns", tz="UTC"))
    args = {"mask_key": SEED, "namespace": "ns.col", "pool_size": 10**6}
    native = compiled.derive_index_batch(arrow, **args).to_pylist()
    reference = reference_index_derivation().derive_index_batch(_NS_APART, **args).to_pylist()
    assert native == reference and native[0] != native[1]
