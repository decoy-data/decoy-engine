"""NO-OWN-VALUE S2: fixtures and scalar oracles for the pooled and Python computed picks.

Every expectation here comes from the scalar primitive `derive_index` and a plain list scan, never
from the code under test. Pinned keys are found by searching `CANDIDATE_KEYS` with that oracle for
the first key under which a named source value draws itself, so a test that is red before the
no-own-value rule is red for a certain reason.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine import run_mask_chunked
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
from tests.acceptance.no_own_value._delivery import Spelling, text_spelling
from tests.native._b8_support import Run
from tests.native._chunked_entry_support import ENGINE_VERSION, key_provider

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


def self_picking_namespace(
    prefix: str,
    pool: Sequence[Any],
    cells: Sequence[Any],
    *,
    key: bytes,
    at_least: int,
    scope: Callable[[str], str] = lambda name: name,
    spelling: Spelling = text_spelling,
) -> tuple[str, list[Any]]:
    """The first column namespace `prefix_<i>` under which at least `at_least` of `cells` draw
    their own value on the first pick, with those cells. `scope` maps the column namespace to the
    one the draw keys on (a computed provider adds its own part)."""
    for i in range(500):
        name = f"{prefix}_{i}"
        namespace = scope(name)
        found = [
            c
            for c in cells
            if spelling(pool[scalar_first(key, namespace, c, len(pool))]) == spelling(c)
        ]
        if len(found) >= at_least:
            return name, found
    raise AssertionError(f"no candidate namespace gives {at_least} self-picks")


def native_pool_output(run: Run) -> pa.Table:
    """The delivered table of a native chunked run, after checking the run stayed native and drew
    every node on the native pool. The caller picks the producer, so a trusted one stays trusted."""
    evidence = run.ev[0]
    assert evidence.native_admitted, evidence.reroute_reason
    assert {n.route for n in evidence.node_routes} == {"native_pool"}
    return pa.concat_tables(run.out)


def run_chunked(config: dict[str, Any], producer: Iterable[pa.Table]) -> Run:
    """`run_mask_chunked` over `producer` as given. It is not copied to a list, so a trusted
    producer keeps its schema guarantee."""
    sink: list[Any] = []
    evidence: list[Any] = []
    out = list(
        run_mask_chunked(
            config,
            producer,
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
            chunk_result_sink=sink,
            route_evidence_sink=evidence,
        )
    )
    return Run(out, sink, evidence, frozenset())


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
