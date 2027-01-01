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
    "composite_name_email": "893f554455bae2f61416941b5cdedd956fd0c72327ecb39329dd438ce66dce65",
    "composite_city_state_zip": "924116a92b861ddb5c89c71046808e2c7a3477bf45214d9c9d272fc0fb87d928",
    "composite_person": "fc36698cbb2c6569258c17bfef9882df5cf445f90d5b10b5606bc311042c2633",
    "composite_address": "f6ceb34366d219d8605ff987655b79ac2d3c74f76bd3fefebaaf6f987ebef3f9",
    "composite_provider": "64994d8100e1b532bf72ab26c4edf4da732c67e54a389da3736ff717a204cd3f",
    "composite_custom": "19fec39ff42be8b847fcd72352e4d3b321bfb5437659ff18f7db831685c3dde9",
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
