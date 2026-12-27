"""The two fixed sources of the `faker` root: purpose sources, the same bytes in every copy."""

from __future__ import annotations

import hashlib

import pandas as pd

from decoy_engine._opaque import OpaqueBox
from decoy_engine.determinism import derive, purpose_source, strategy_root
from decoy_engine.execution.native._draw_site_providers import provider_for
from decoy_engine.generation.pool import mask_key_build_seed
from tests.acceptance.no_own_value._cases import run_handler

# The fixed vector of the compatibility contract.
ROOT = strategy_root(hashlib.sha256(b"decoy-probe/v1").digest(), "faker")
SEED = "1f7d874d79e0db4b"


def test_the_protocol_copy_of_the_pool_build_uses_the_product_bytes() -> None:
    want = derive(ROOT, "faker/pool-build", purpose_source("faker/pool-build/v1"))[:8]
    protocol = provider_for("gen.pool_build_faker_keyed").build_seed(OpaqueBox(ROOT))
    assert protocol == mask_key_build_seed(OpaqueBox(ROOT)) == want
    assert want.hex() == SEED


def test_the_fixed_faker_value() -> None:
    delivered = run_handler(pd.Series(["alice"], dtype=object), "person_first_name", None, ROOT)
    assert delivered.tolist() == ["Lindsey"]
