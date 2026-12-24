"""NO-OWN-VALUE S2: fixtures and scalar oracles for the pooled and Python computed picks.

Every expectation here comes from the scalar primitive `derive_index` and a plain list scan, never
from the code under test. Pinned keys are found by searching `CANDIDATE_KEYS` with that oracle for
the first key under which a named source value draws itself, so a test that is red before the
no-own-value rule is red for a certain reason.
"""

from __future__ import annotations

import functools
import itertools
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine.determinism import derive, derive_index
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._strategies._faker import FakerStrategyHandler
from decoy_engine.generation.composite import frame_members
from decoy_engine.generation.pool import (
    PoolBuilder,
    ValuePool,
    computed_selection_namespace,
    faker_key_bytes,
)
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.generation.pool._own_value import OWN_SUFFIX
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.acceptance.no_own_value._delivery import Spelling, text_spelling
from tests.native._b8_support import Run

CANDIDATE_KEYS: tuple[bytes, ...] = tuple(bytes([i]) * 32 for i in range(1, 201))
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


# -- composite members (NO-OWN-VALUE S3a) -----------------------------------------------------------
# Oracles for the composite generators. They read the 32 bytes of `derive` as four big-endian words
# and scan plain lists; nothing here calls the generators or `keyed_slots`.

PIPELINE_KEY = THROWAWAY_KEY_PROVIDER.mask_key()  # the mask key of every pipeline run in tests
POOL_SIZE = 10_000  # the pool size every composite generator builds with


@functools.cache
def stock_pool(provider: str, key: bytes, namespace: str) -> tuple[Any, ...]:
    """The stock pool a composite builds for `provider`: job seed = mask key, the group namespace."""
    built = PoolBuilder(get_default_registry()).build(
        provider=provider,
        size=POOL_SIZE,
        job_seed=key,
        locale="en_US",
        config={},
        namespace=namespace,
    )
    return tuple(built.values.tolist())


def frames_of(rows: Sequence[Sequence[Any]]) -> list[bytes | None]:
    """The engine's own frame of each candidate row, in one batch: `None` for an all-null row,
    which the engine does not draw for."""
    width = len(rows[0]) if rows else 0
    members = [pd.Series([row[i] for row in rows], dtype=object) for i in range(width)]
    return frame_members(members)


def row_frame(row: Sequence[Any]) -> bytes:
    """The frame of one row that has at least one value (an all-null row has no frame)."""
    (frame,) = frames_of([row])
    assert frame is not None, "an all-null row has no frame and no draw"
    return frame


def latent_word(key: bytes, namespace: str, frame: bytes, part: int) -> int:
    return int.from_bytes(derive(key, namespace, frame)[8 * part : 8 * part + 8], "big")


_FROM_ROW = object()


def member_oracle(
    key: bytes,
    namespace: str,
    row: Sequence[Any],
    position: int,
    part: int,
    pool: Sequence[Any],
    spelling: Spelling = text_spelling,
    *,
    cell: Any = _FROM_ROW,
) -> Any:
    """The delivered member: the first pick, or when it is the cell the second pick over the slots
    whose value is not the cell, in pool order, keyed under `OWN_SUFFIX`.

    The frame is `row`. The cell is `row[position]`, or `cell` for a member outside the group
    (its source is not part of the frame)."""
    (frame,) = frames_of([row])
    if frame is None:
        return None  # the engine makes no draw for an all-null row
    cell = row[position] if cell is _FROM_ROW else cell
    first = pool[latent_word(key, namespace, frame, part) % len(pool)]
    if cell is None or spelling(first) != spelling(cell):
        return first
    allowed = [v for v in pool if spelling(v) != spelling(cell)]
    return allowed[latent_word(key, namespace + OWN_SUFFIX, frame, part) % len(allowed)]


_BATCH = 512  # candidate rows framed per `frame_members` call


def self_picking_tuple(
    key: bytes,
    namespace: str,
    candidates: Iterable[Sequence[Any]],
    targets: Sequence[tuple[int, int, Sequence[Any]]],
    spelling: Spelling = text_spelling,
) -> tuple[Any, ...]:
    """The first candidate tuple whose every targeted member draws its own value on the first pick.

    `targets` holds (position in the tuple, word of the first latent, the member's pool)."""
    iter_candidates = iter(candidates)
    batches = iter(lambda: list(itertools.islice(iter_candidates, _BATCH)), [])
    for batch in batches:
        for row, frame in zip(batch, frames_of(batch), strict=True):
            if frame is not None and all(
                spelling(pool[latent_word(key, namespace, frame, part) % len(pool)])
                == spelling(row[pos])
                for pos, part, pool in targets
            ):
                return tuple(row)
    raise AssertionError("no candidate tuple draws its own value on every targeted member")


def varied_candidates(
    order: Sequence[str],
    column: str,
    values: Sequence[Any],
    filler: Callable[[str, int], Any],
    *,
    rounds: int = 40,
) -> Iterator[tuple[Any, ...]]:
    """Tuples with `column` taking each distinct value of `values` and every companion varied."""
    distinct = list(dict.fromkeys(values))
    for j, value in itertools.product(range(rounds), distinct):
        yield tuple(value if c == column else filler(c, j) for c in order)
