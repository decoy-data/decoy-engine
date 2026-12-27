"""A mask secret is needed on the same columns whether a run starts from a config or from a
compiled plan: every strategy name, classified both ways."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.determinism import STRATEGY_NAMES
from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.keyprovider import KeyedStrategyRequiresSecret
from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from decoy_engine.secret_providers._requirements import (
    keyed_columns_for_config,
    plan_column_is_keyed,
)

# `<composite>` and `<group>` name group nodes, which a config cannot write as a strategy.
_NAMES = sorted(n for n in STRATEGY_NAMES if not n.startswith("<"))
# A hand-built plan may carry a `faker` column that draws by position from the job seed, which
# reads no secret. A config cannot write one: validation refuses the flag.
_POSITION_DRAW_ON_THE_JOB_SEED = {"faker"}


def _seed(strategy: str) -> ColumnSeed:
    return ColumnSeed(
        namespace="ns",
        strategy=strategy,
        provider=strategy,
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=(("categories", ("x", "y")),) if strategy == "categorical" else (),
        coherent_with=(),
    )


@pytest.mark.parametrize("strategy", _NAMES)
def test_a_config_and_a_plan_classify_a_strategy_alike(strategy: str) -> None:
    seed = _seed(strategy)
    column: dict[str, Any] = {"name": "c", "strategy": strategy}
    config = {"tables": [{"name": "t", "columns": [column]}]}
    from_config = bool(keyed_columns_for_config(config))
    if strategy in _POSITION_DRAW_ON_THE_JOB_SEED:
        assert (from_config, plan_column_is_keyed(seed)) == (True, False)
    else:
        assert from_config == plan_column_is_keyed(seed)


def test_the_adapter_refuses_a_categorical_column_without_a_secret() -> None:
    plan: Any = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=bytes(8),
            per_table=(("t", TableSeed(per_column=(("c", _seed("categorical")),), per_group=())),),
        )
    )
    with pytest.raises(KeyedStrategyRequiresSecret):
        PandasExecutionAdapter().run_single(
            plan,
            pa.table({"c": ["a", "b"]}),
            registry=get_default_registry(),
            relationship_graph=RelationshipGraph(edges=(), ordering=()),
            namespace_registry=NamespaceRegistry(bindings=()),
        )
