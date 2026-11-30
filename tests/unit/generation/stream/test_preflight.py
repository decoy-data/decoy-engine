"""`_preflight` charges a key pool for each `reference` target (S1b-B0 move)."""

from __future__ import annotations

from decoy_engine.generation._bounds import compute_payload_bounds, key_pool_bytes
from decoy_engine.generation.stream._preflight import _preflight
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import prepared_config

ROWS = 2048


def _plan(with_reference: bool):
    parent_cols = [{"name": "id", "type": "sequence"}]
    child_cols = [{"name": "n", "type": "sequence"}]
    if with_reference:
        child_cols.append(
            {"name": "pid", "type": "reference", "reference_table": "p", "reference_column": "id"}
        )
    config = prepared_config(
        fx.config([fx.table("p", ROWS, parent_cols), fx.table("c", ROWS, child_cols)])
    )
    tables = list(config["tables"])
    bounds = compute_payload_bounds(config)
    return _preflight(tables, bounds, lambda t: ROWS, None), bounds


def test_a_reference_target_is_charged_its_key_pool() -> None:
    plan, bounds = _plan(True)
    assert plan.key_pools == key_pool_bytes(ROWS, bounds[("p", "id")] or 0)
    assert plan.key_pools > 0


def test_a_plan_without_references_charges_no_key_pool() -> None:
    plan, _ = _plan(False)
    assert plan.key_pools == 0
