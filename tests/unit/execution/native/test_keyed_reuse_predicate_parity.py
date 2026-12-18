"""MASK-VALUE-KEYED S2 (plan 6.2): the config helper and the seed predicate agree.

A lane may run the keyed `reuse` pick only for a value-keyed faker in `reuse` mode with a
namespace. The seed form (`faker_pool_precondition_met_seed`, read by the sequential and
out-of-core lanes) and the config form (`is_keyed_reuse_faker_entry`, read by the chunked
planner and the source-type gate) both ask `keyed_reuse_pick_met`. This test compiles every
(mode, flag, namespace) spelling of a masking faker and requires the two forms to give one answer,
so a lane that reads one form cannot admit a column that the other form declines.
"""

from __future__ import annotations

import itertools
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution._chunked_profile import first_chunk_profile
from decoy_engine.execution.native._faker_deterministic_admission import (
    is_keyed_reuse_faker_entry,
)
from decoy_engine.execution.native._requirements import faker_pool_precondition_met_seed
from decoy_engine.plan import compile_plan
from decoy_engine.plan._errors import PlanCompileError
from tests.native._chunked_entry_support import ENGINE_VERSION, TABLE, make_config

MODES = [None, "reuse", "unique", "match_source_cardinality", "scale_source_cardinality"]
FLAGS = ["omitted", "true", "allow_collisions"]
NAMESPACES = [None, "ns_written"]


def _column(mode: str | None, flag: str, namespace: str | None) -> dict[str, Any]:
    col: dict[str, Any] = {
        "name": "f",
        "strategy": "faker",
        "provider": "person_first_name",
        "pool_size": 400,
    }
    if mode is not None:
        col["cardinality_mode"] = mode
    if flag == "true":
        col["deterministic"] = True
    elif flag == "allow_collisions":
        col["allow_collisions"] = True
    if namespace is not None:
        col["namespace"] = namespace
    return col


def _config(mode: str | None, flag: str, namespace: str | None) -> dict[str, Any]:
    return make_config([_column(mode, flag, namespace), {"name": "p", "strategy": "passthrough"}])


def _seed_of(config: dict[str, Any]) -> Any:
    source = pa.table({"f": pa.array(["a", "b", "c", "a"]), "p": pa.array([1, 2, 3, 4])})
    profile = first_chunk_profile(source, table=TABLE, engine_version=ENGINE_VERSION)
    plan = compile_plan(
        config, profile, decoy_engine_version=ENGINE_VERSION, no_profile=True, sources=NO_SOURCES
    )
    table_seed = next(ts for (name, ts) in plan.seed_envelope.per_table if name == TABLE)
    return dict(table_seed.per_column)["f"]


_COMBINATIONS = list(itertools.product(MODES, FLAGS, NAMESPACES))


@pytest.mark.parametrize(("mode", "flag", "namespace"), _COMBINATIONS)
def test_the_config_helper_and_the_seed_predicate_agree(
    mode: str | None, flag: str, namespace: str | None
) -> None:
    config = _config(mode, flag, namespace)
    entry = config["tables"][0]["columns"][0]
    try:
        seed = _seed_of(config)
    except PlanCompileError as exc:
        # `allow_collisions` forces reuse, so it refuses any other written mode.
        assert flag == "allow_collisions" and mode not in (None, "reuse"), exc.code
        return
    assert is_keyed_reuse_faker_entry(entry) == faker_pool_precondition_met_seed(seed)


def test_only_reuse_may_run_the_keyed_pick() -> None:
    admitted: set[str | None] = set()
    for mode, flag, namespace in _COMBINATIONS:
        try:
            seed = _seed_of(_config(mode, flag, namespace))
        except PlanCompileError:
            continue
        if faker_pool_precondition_met_seed(seed):
            admitted.add(mode)
    assert admitted == {None, "reuse"}
