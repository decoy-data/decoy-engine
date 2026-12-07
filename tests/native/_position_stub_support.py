"""A stand-in `derive_position_index_batch` for the fake companions the loader tests install."""

from __future__ import annotations

from typing import Any

import pyarrow as pa

from decoy_engine.determinism import derive_positional_indices

_SITE_BY_CODE = {
    1: "mask.faker_nondeterministic",
    2: "mask.categorical_nondeterministic",
    3: "mask.faker_computed_position",
}


def reference_position_fn(positions: pa.Array, **kwargs: Any) -> pa.Array:
    """What a correct compiled entry returns, computed with the Python reference."""
    out = derive_positional_indices(
        kwargs["root"],
        kwargs["namespace"],
        site=_SITE_BY_CODE[kwargs["site_code"]],
        positions=positions.to_numpy(zero_copy_only=False),
        pool_size=kwargs["pool_size"],
    )
    return pa.array(out, type=pa.uint64())
