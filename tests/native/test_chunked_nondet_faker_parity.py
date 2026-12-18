"""C5b-ii acceptance: the resolver and pool checks of the position-keyed REUSE faker.

Since MASK-VALUE-KEYED S2 every masking faker is value-keyed, so the native-versus-oracle parity
cases of the position draw (global row offset, frozen position KATs, uint64 edges) were removed:
no config reaches them. The resolver and pool-identity checks that remain call internal functions
directly. The streamed-sink case now runs a value-keyed faker.
"""

from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pytest

from decoy_engine import run_mask_chunked, run_mask_pipeline_chunked
from decoy_engine._opaque import OpaqueBox
from tests._declared_schema import declared_schema
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    key_provider,
    make_config,
    passthrough,
    split,
)
from tests.native._chunked_faker_support import (
    default_namespace,
)

# ---------------------------------------------------------------------------
# 1. Parity matrix: native chunked == oracle chunked.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 2. Global offset and uint64 domain.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 3. Key and namespace KATs (frozen literals).
# ---------------------------------------------------------------------------


def test_the_default_selection_namespace_is_the_documented_literal_per_table() -> None:
    from decoy_engine.execution._strategies._faker_positional import faker_selection_namespace

    assert default_namespace("t", "f") == "faker-nd/1:t/1:f"
    assert faker_selection_namespace("t", "f", None) == default_namespace("t", "f")
    assert faker_selection_namespace("t", "f", "") == default_namespace("t", "f")
    assert faker_selection_namespace("u", "f", None) != faker_selection_namespace("t", "f", None)
    assert faker_selection_namespace("t", "f", "ns") == "ns"


@pytest.mark.parametrize("namespace", [None, "ns_f"], ids=["none", "configured"])
def test_the_resolver_carries_the_selection_namespace_of_the_table(namespace: str | None) -> None:
    from decoy_engine.execution.native._operator_params import (
        FakerParams,
        resolve_params_by_column,
    )
    from tests.native._chunked_faker_support import seed_of

    seed = seed_of(namespace)
    params = resolve_params_by_column({"f": seed}, {}, excluded=frozenset(), table="t")["f"]
    other = resolve_params_by_column({"f": seed}, {}, excluded=frozenset(), table="u")["f"]
    assert isinstance(params, FakerParams) and isinstance(other, FakerParams)
    assert params.positional is True
    assert params.namespace == namespace
    assert params.selection_namespace == (namespace or "faker-nd/1:t/1:f")
    assert other.selection_namespace == (namespace or "faker-nd/1:u/1:f")


@pytest.mark.parametrize("mode", ["unique", "match_source_cardinality", "scale_source_cardinality"])
def test_a_whole_column_mode_is_never_resolved_as_position_keyed(mode: str) -> None:
    from decoy_engine.execution.native._operator_params import (
        FakerParams,
        resolve_params_by_column,
    )
    from tests.native._chunked_faker_support import seed_of

    seed = seed_of("ns_f", mode=mode)
    params = resolve_params_by_column({"f": seed}, {}, excluded=frozenset(), table="t")["f"]
    assert params == FakerParams("ns_f")


def test_the_deterministic_resolver_path_is_unchanged() -> None:
    from decoy_engine.execution.native._operator_params import (
        FakerParams,
        resolve_params_by_column,
    )
    from tests.native._chunked_faker_support import seed_of

    seed = seed_of("ns_f", deterministic=True)
    params = resolve_params_by_column({"f": seed}, {}, excluded=frozenset(), table="t")["f"]
    assert params == FakerParams("ns_f")
    assert params.positional is False and params.selection_namespace is None


@pytest.mark.parametrize("namespace", [None, "ns_f"], ids=["none", "configured"])
def test_the_pool_built_natively_equals_the_oracles_pool(namespace: str | None) -> None:
    from decoy_engine.execution.native._chunk_masking import _resolve_faker_pools
    from decoy_engine.generation.pool import PoolCache
    from tests.native._chunked_faker_support import oracle_pool_for, seed_of

    seed = seed_of(namespace)
    job_seed = b"\x00\x00\x00\x00\x01\x35\x28\x89"
    native = _resolve_faker_pools(
        {"f": seed}, job_seed=job_seed, key_box=OpaqueBox(job_seed), pool_cache=PoolCache()
    )["f"]
    oracle = oracle_pool_for(seed, job_seed)
    assert native.identity == oracle.identity
    assert list(native.values) == list(oracle.values)


# ---------------------------------------------------------------------------
# 6b. The type contract of plan section 3f, literally.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
def test_the_streamed_sink_pins_the_same_type(tmp_path: Path) -> None:
    from tests.unit.execution import _auto_chunk_support as support
    from tests.unit.execution import _b6a_support as b6a

    values = [None] * (2 * support.CHUNK) + [f"v{i}" for i in range(16)]
    src = pa.table({"f": pa.array(values, pa.string()), "p": pa.array(range(len(values)))})
    path = support.write_source(src, tmp_path / "s.parquet")
    cfg = support.make_cfg([support.faker_col("f"), support.pass_col("p")], path=path)
    spill = tmp_path / "spill"
    spill.mkdir()
    sink, _target = b6a.real_sink(spill)
    result = b6a.run_streamed(cfg, src, sink)
    block = result.quality_metrics["auto_chunk"]["output"]
    assert block["held_back_chunks"] == 0
    assert sink.schemas[support.TABLE].field("f").type == pa.string()
    expected = b6a.reference(cfg, src)[support.TABLE]
    assert sink.table(support.TABLE).column("f").to_pylist() == expected.column("f").to_pylist()


# ---------------------------------------------------------------------------
# 7. The keyed faker over the chunked entry equals the public oracle.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("chunk_rows", [3, 5, 100])
def test_the_chunked_entry_gives_the_oracle_values_for_a_keyed_faker(chunk_rows: int) -> None:
    keyed = {"name": "f", "strategy": "faker", "provider": "person_first_name", "pool_size": 64}
    config = make_config([keyed, passthrough("p")])
    table = pa.table(
        {
            "f": pa.array(["a", "b", None, "a", "c", "b", "d", None, "a"], pa.string()),
            "p": pa.array(range(9)),
        }
    )
    chunks = split(table, chunk_rows)
    got = list(
        run_mask_chunked(
            config,
            list(chunks),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
        )
    )
    want = list(
        run_mask_pipeline_chunked(
            config,
            list(chunks),
            table=TABLE,
            source_schema=declared_schema(config, TABLE),
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
        )
    )
    assert [c.column("f").to_pylist() for c in got] == [c.column("f").to_pylist() for c in want]
    values = [v for c in got for v in c.column("f").to_pylist()]
    assert values[0] == values[3] == values[8]  # one source value, one output, across chunks
    assert values[2] is None and values[7] is None


# ---------------------------------------------------------------------------
# 9. Evidence.
# ---------------------------------------------------------------------------
