"""KEY-ONE E3 review: the compiled index kernel and the Python reference hash the same bytes for
text whose NFC form depends on the Unicode data version.

The locked Rust normalizer composes U+105D2 U+0307 into U+105C9 (Unicode 16 and later). The
reference used the interpreter's `unicodedata`, which does not on Python 3.12 and older, so the
two routes picked different fakes for the same keyed input. The reference now normalizes with the
pinned data; this test compares the two kernels row for row.
"""

from __future__ import annotations

import importlib.util

import pyarrow as pa
import pytest

from decoy_engine.execution.native._index_ext import (
    load_compiled_index_kernel,
    reference_index_derivation,
)

_NEEDS_COMPANION = pytest.mark.skipif(
    importlib.util.find_spec("decoy_engine_native") is None,
    reason="decoy-engine-native companion not installed; the companion-present CI job covers this",
)

NEW_IN_PINNED_DATA = ["\U000105d2̇", "x\U000105d2̇y", "\U000105c9"]
OLDER_DATA = ["é", "café", "각", "Å", "plain", ""]


@_NEEDS_COMPANION
@pytest.mark.parametrize(
    "values", [NEW_IN_PINNED_DATA, OLDER_DATA, NEW_IN_PINNED_DATA + OLDER_DATA]
)
def test_native_and_reference_pick_the_same_index(values: list[str]) -> None:
    args = {"mask_key": bytes(range(32)), "namespace": "people.name", "pool_size": 2**56}
    column = pa.array(values, type=pa.string())
    native = load_compiled_index_kernel().derive_index_batch(column, **args)
    reference = reference_index_derivation().derive_index_batch(column, **args)
    assert native.equals(reference), (native.to_pylist(), reference.to_pylist())


def test_reference_keys_the_decomposed_and_composed_forms_alike() -> None:
    """No companion needed: the pair and its composed character are one source value."""
    args = {"mask_key": bytes(range(32)), "namespace": "people.name", "pool_size": 2**56}
    out = reference_index_derivation().derive_index_batch(
        pa.array([NEW_IN_PINNED_DATA[0], NEW_IN_PINNED_DATA[2]], type=pa.string()), **args
    )
    first, second = out.to_pylist()
    assert first == second
