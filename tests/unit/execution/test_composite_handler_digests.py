"""The masking `CompositeHandler` output, pinned as canonical Arrow fingerprints.

GEN-PROVIDERS E2 moved every composite's constructor call into one factory table, and these digests
guarded that move. MASK-VALUE-KEYED S3 (decided 2026-12-11, section 14 of the plan) keys every
composite on the framed tuple of its whole source row from `mask_key`, so each digest moved once and
the non-keyed `job_seed` handler path is gone. The fixture holds a null in the first sorted member
of one row: that member stays null and the rest of the tuple still draws its bundle. A digest that
moves again is a masking output change, not a test to update. The one exception was recorded on
2027-01-01: the digest no longer covers the pyarrow version in the pandas metadata, with every value
and type unchanged.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._runner import WorkNode
from decoy_engine.execution._strategies._composite import CompositeHandler
from decoy_engine.generation.composite import COMPOSITES
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceBinding, NamespaceRegistry
from tests.parity._f0_canonical import table_fingerprint

ROWS = 12
JOB_SEED = (0x1122334455667788).to_bytes(8, "big")
MASK_KEY = bytes(range(32))
CUSTOM_BUNDLE = [
    {"column": "a", "provider": "person_first_name"},
    {"column": "b", "provider": "person_last_name"},
]
# provider -> (the columns the handler writes, the provider_config its ColumnSeed carries)
CASES: dict[str, tuple[tuple[str, ...], tuple[tuple[str, Any], ...]]] = {
    "composite_name_email": (("email", "first_name", "last_name"), ()),
    "composite_city_state_zip": (("city", "state", "zip"), ()),
    "composite_person": (("dob", "email", "first_name", "last_name"), ()),
    "composite_address": (("city", "state", "street_address", "zip"), ()),
    "composite_provider": (("npi", "practice_address", "provider_name"), ()),
    "composite_custom": (("a", "b"), (("bundle", CUSTOM_BUNDLE),)),
}
# Recorded on the S3 handler: provider -> table digest. The address, city_state_zip and provider
# digests were re-recorded by GEO-KEEP G0 (2026-12-21), when the locality table grew to GeoNames.
EXPECTED: dict[str, str] = {
    "composite_name_email": "af7de72ad9908a8b2f0787a3cc4deef352a5e9499d457ff4ce4e66844ba05bc7",
    "composite_city_state_zip": "cea78a7f67d304985202e8274b5f03c97f5bf2ef8ea7d58d22eafe2af2622627",
    "composite_person": "aab7b34ad211e5f6234be7d5f0704d64ae13db6d159655de03f420d1d389148d",
    "composite_address": "45aa748ab55af7ac7430cafe3448205b98bd666411e4a92531953b0291d3fd36",
    "composite_provider": "3b2dc95dbd904eef7f820299b6f5590dfee244bf4e40e4b1caa3724f10164d84",
    "composite_custom": "5ab9ffc1e9c54d6c19c64838ee6aea0fc679d307df8a97875bec34d19f677ffe",
}


def _frame(columns: tuple[str, ...]) -> pd.DataFrame:
    """Source values per column; the first sorted member holds a null in one row."""
    data: dict[str, list[Any]] = {c: [f"{c}-{i}" for i in range(ROWS)] for c in columns}
    data[columns[0]][3] = None
    return pd.DataFrame(data)


def run_handler(provider: str) -> pa.Table:
    columns, provider_config = CASES[provider]
    node = WorkNode(
        table="t",
        columns=columns,
        kind="composite",
        strategy="<composite>",
        provider=provider,
        plan_slice=ColumnSeed(
            namespace=None,
            strategy="<composite>",
            provider=provider,
            backend_type="faker",
            backend_version="v",
            cardinality_mode="reuse",
            deterministic=True,
            provider_config=provider_config,
            coherent_with=columns[1:],
        ),
    )
    ctx = StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(
            bindings=(NamespaceBinding(namespace="ns", declared_by=(("t", columns),)),)
        ),
        job_seed=JOB_SEED,
        mask_key=MASK_KEY,
    )
    out, _ = CompositeHandler().run(_frame(columns), node, ctx)
    return pa.Table.from_pandas(out, preserve_index=False)


def digests() -> dict[str, str]:
    return {p: table_fingerprint(run_handler(p))["table"] for p in CASES}


def test_the_cases_cover_every_composite_in_the_table() -> None:
    assert set(CASES) == set(COMPOSITES)


@pytest.mark.parametrize("provider", sorted(CASES))
def test_the_handler_output_matches_its_recorded_digest(provider: str) -> None:
    got = table_fingerprint(run_handler(provider))["table"]
    assert got == EXPECTED[provider]


def test_a_malformed_custom_bundle_is_refused_by_the_handler() -> None:
    columns = ("a", "b")
    node = WorkNode(
        table="t",
        columns=columns,
        kind="composite",
        strategy="<composite>",
        provider="composite_custom",
        plan_slice=ColumnSeed(
            namespace=None,
            strategy="<composite>",
            provider="composite_custom",
            backend_type="faker",
            backend_version="v",
            cardinality_mode="reuse",
            deterministic=True,
            provider_config=(("bundle", "notalist"),),
            coherent_with=("b",),
        ),
    )
    ctx = StrategyContext(
        registry=get_default_registry(),
        pool_cache=PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(
            bindings=(NamespaceBinding(namespace="ns", declared_by=(("t", columns),)),)
        ),
        job_seed=JOB_SEED,
    )
    with pytest.raises(ExecutionError) as exc:
        CompositeHandler().run(_frame(columns), node, ctx)
    assert exc.value.code == "composite_custom_bundle_shape"
