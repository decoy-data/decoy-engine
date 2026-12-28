"""The `faker` root: its fixed sources, and the routes that draw under it away from the frame."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine._opaque import OpaqueBox
from decoy_engine.config import PipelineConfig
from decoy_engine.determinism import derive, purpose_source, strategy_root
from decoy_engine.execution import run_pipeline_isolated
from decoy_engine.execution.native._draw_site_providers import provider_for
from decoy_engine.generation.pool import mask_key_build_seed
from tests._keyed_secret import THROWAWAY_SECRET
from tests.acceptance.key_purposes._cases import CASES, NAMES
from tests.acceptance.key_purposes._run import MASK_ROOT, ROUTE_KWARGS, build_config, run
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


def _under_the_faker_root(values: list[str]) -> list[str]:
    """What a `person_first_name` rule in namespace `ns` draws for `values` under the root."""
    root = strategy_root(MASK_ROOT, "faker")
    return run_handler(pd.Series(values, dtype=object), "person_first_name", None, root).tolist()


@pytest.mark.parametrize("route", ["full_frame", "sequential"])
def test_an_orphan_of_a_faker_key_is_minted_under_the_faker_root(
    route: str, tmp_path: Path
) -> None:
    column = {
        "name": "v",
        "strategy": "faker",
        "provider": "person_first_name",
        "deterministic": True,
        "namespace": "ns",
    }
    tables = {
        "p": (pa.table({"v": ["alice", "bob"]}), [column]),
        "c": (pa.table({"v": ["alice", "zed"]}), [{"name": "v", "strategy": "from_parent"}]),
    }
    edge = {
        "parent": {"table": "p", "columns": ["v"]},
        "children": [{"table": "c", "columns": ["v"]}],
        "orphan_policy": "remap",
        "namespace": "ns",
    }
    result = run(tmp_path, tables, **ROUTE_KWARGS[route], relationships=[edge])
    assert result.outputs["c"].column("v").to_pylist() == _under_the_faker_root(["alice", "zed"])


def test_an_isolated_worker_draws_under_the_faker_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worker resolves the secret itself, from the reference the config names."""
    monkeypatch.setenv("KEY_PURPOSES_SECRET", THROWAWAY_SECRET.hex())
    tables = CASES["faker"].tables
    config = build_config(
        tmp_path,
        tables,
        global_settings={"seed": 7, "mask_secret_ref": "env:KEY_PURPOSES_SECRET"},
    )
    worker = run_pipeline_isolated(
        PipelineConfig.model_validate(config).model_dump(),
        {name: table for name, (table, _) in tables.items()},
        engine_version="0.1.0",
        isolate=True,
    )
    assert worker.outcome == "completed", worker.error
    assert worker.outputs["t"].column("v").to_pylist() == _under_the_faker_root(NAMES)
