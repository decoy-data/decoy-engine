"""NO-OWN-VALUE S2: fixtures and scalar oracles for the pooled and Python computed picks.

Every expectation here comes from the scalar primitive `derive_index` and a plain list scan, never
from the code under test. Pinned keys are found by searching `CANDIDATE_KEYS` with that oracle for
the first key under which a named source value draws itself, so a test that is red before the
no-own-value rule is red for a certain reason.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine.determinism import derive_index
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.generation.pool import ValuePool, computed_selection_namespace, faker_key_bytes
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry

CANDIDATE_KEYS: tuple[bytes, ...] = tuple(bytes([i]) * 32 for i in range(1, 200))
JOB = (0x0123456789).to_bytes(8, "big")
NS = "ns"
TABLE = "t"
COLUMN = "v"


def first_key(draws_self: Callable[[bytes], bool]) -> bytes:
    """The first candidate mask key for which `draws_self(key)` holds."""
    for key in CANDIDATE_KEYS:
        if draws_self(key):
            return key
    raise AssertionError("no candidate key makes the fixture draw its own value")


def scalar_first(key: bytes, namespace: str, cell: object, size: int) -> int:
    return derive_index(key, namespace, faker_key_bytes(cell), pool_size=size)


def scalar_pick(values: Sequence[Any], cell: Any, key: bytes, namespace: str) -> Any:
    """The delivered value for one source cell: the first draw unless it is the cell, else the
    suffixed draw over the allowed slots in pool order."""
    first = values[scalar_first(key, namespace, cell, len(values))]
    if first != cell:
        return first
    allowed = [v for v in values if v != cell]
    rank = scalar_first(key, namespace + OWN_SUFFIX, cell, len(allowed))
    return allowed[rank]


def real_pool(values: Sequence[Any], *, dtype: Any = object) -> ValuePool:
    return ValuePool(
        values=np.array(list(values), dtype=dtype),
        provider="p",
        locale="en_US",
        config_hash="no-own-value",
        seed=b"\x00" * 8,
        size=len(values),
        build_time_ms=0.0,
        backend_type="stub",
        backend_version="0",
        distinct_count=len(set(values)),
    )


def computed_namespace(provider: str) -> str:
    return computed_selection_namespace(NS, provider)


def column_seed(provider: str, config: dict[str, Any] | None = None) -> ColumnSeed:
    return ColumnSeed(
        namespace=NS,
        strategy="faker",
        provider=provider,
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=True,
        provider_config=tuple((config or {}).items()),
        coherent_with=(),
    )


def handler_ctx(mask_key: bytes, pool_cache: PoolCache | None = None) -> StrategyContext:
    return StrategyContext(
        registry=get_default_registry(),
        pool_cache=pool_cache if pool_cache is not None else PoolCache(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
        job_seed=JOB,
        mask_key=mask_key,
        current_table=TABLE,
    )


def run_handler(
    source: pd.Series,
    provider: str,
    config: dict[str, Any] | None,
    mask_key: bytes,
    pool_cache: PoolCache | None = None,
) -> pd.Series:
    """The masking faker handler on one column, as the whole-frame pandas route runs it."""
    frame = pd.DataFrame({COLUMN: source})
    out, _ = FakerStrategyHandler().run(
        frame, COLUMN, column_seed(provider, config), handler_ctx(mask_key, pool_cache)
    )
    return out[COLUMN]


def own_cells(source: pd.Series, delivered: pd.Series) -> int:
    """How many delivered cells equal their own source cell, by the product's own comparison."""
    from decoy_engine.internal.own_value import own_value_rows

    keep = source.notna().to_numpy()
    src = source[keep].reset_index(drop=True)
    out = pd.Series(delivered[keep].tolist(), dtype=object)
    return int(np.count_nonzero(own_value_rows(src, out)))
