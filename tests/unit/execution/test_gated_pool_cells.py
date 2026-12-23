"""GATED-TYPE-LEAK: the positional Faker pool, the uuid-to-integer pool and the chunking pin.

Each cell asserts one exact outcome: the output values and Arrow type, or one reason code.
Fixtures hold a synthetic marker where a retained source value would sit.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.execution._chunked import check_chunked_compatibility
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.native import _chunk_masking
from decoy_engine.execution.native._index_ext import reference_index_derivation
from decoy_engine.execution.native._operator_params import FakerParams
from decoy_engine.execution.native._operator_step import run_kernel_step_masked
from decoy_engine.generation.pool import PoolCache, ValuePool
from decoy_engine.plan import PlanCompileError
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._namespace import NamespaceRegistry
from tests._keyed_secret import THROWAWAY_KEY_PROVIDER
from tests.unit.execution import _c8_iii_c_support as sup
from tests.unit.execution import _multi_table_support as mt

_REG = get_default_registry()
_POOL_CODE = "chunked_faker_nondeterministic_pool_not_string"
_K = "gated_string_output_on_numeric_unsupported"
_MARKER = "zq-retained-marker"
_TABLE = "t"
_SELECTION = "faker-nd/1:t/1:f"
_JOB = (0x0123456789).to_bytes(8, "big")


class _PoolAdapter:
    """A poolable adapter whose pool cycles through `entries` (of any value type)."""

    backend_type = "test_pool"
    backend_version = "1"

    def __init__(self, provider: str, entries: tuple[Any, ...]) -> None:
        self._provider = provider
        self._entries = entries

    def generate(self, provider: str, *, spec: Any, source_value: bytes | None = None) -> Any:
        return self._entries[0]

    def generate_batch(self, provider: str, *, spec: Any, count: int) -> list[Any]:
        return [self._entries[i % len(self._entries)] for i in range(count)]

    def capability_matrix(self, provider: str) -> Any:
        return _REG.get_capabilities(self._provider)


def _rebound(provider: str, *entries: Any) -> Any:
    """`provider` rebound to a pool binding (person_first_name's) whose pool holds `entries`."""
    caps = _REG.get_capabilities("person_first_name").model_copy(update={"provider": provider})
    return _REG.override(provider, _PoolAdapter("person_first_name", entries), caps)


# ---------------------------------------------------------------------------
# Positional Faker: the pre-mask pool check, then the masked kernel with the verified pool
# ---------------------------------------------------------------------------


def _positional_seed() -> ColumnSeed:
    return ColumnSeed(
        namespace=None,
        strategy="faker",
        provider="person_first_name",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=(),
        coherent_with=(),
    )


def _state(registry: Any) -> Any:
    table_seed = SimpleNamespace(per_column=[("f", _positional_seed())], per_group=[])
    return SimpleNamespace(
        first=pa.table({"f": pa.array(["a", "keep"], pa.string())}),
        plan=SimpleNamespace(
            seed_envelope=SimpleNamespace(job_seed=_JOB, per_table=[(_TABLE, table_seed)])
        ),
        pool_cache=PoolCache(),
        registry=registry,
        key_provider=THROWAWAY_KEY_PROVIDER,
    )


def _verified_pool(state: Any) -> ValuePool:
    [pool] = _chunk_masking._resolve_faker_pools(
        {"f": _positional_seed()},
        job_seed=_JOB,
        key_box=_chunk_masking.state_key_box(state),
        pool_cache=state.pool_cache,
        registry=state.registry,
    ).values()
    return pool


def test_a_string_pool_passes_the_check_and_the_masked_kernel_keeps_the_retained_text() -> None:
    state = _state(_rebound("person_first_name", "X"))
    _chunk_masking.reject_nonstring_positional_pools(state, table=_TABLE)
    result = run_kernel_step_masked(
        FakerParams(None, positional=True, selection_namespace=_SELECTION),
        pa.array(["a", "keep"], pa.string()),
        pa.array([True, False]),
        mask_key=None,
        native_threads=None,
        index_kernel=reference_index_derivation(),
        pool=_verified_pool(state),
        row_offset=0,
        job_seed=_JOB,
        table=_TABLE,
        column="f",
    )
    assert result.out.to_pylist() == ["X", "keep"]
    assert result.out.type == pa.string()


def test_an_integer_pool_under_the_same_name_is_refused_before_any_masking() -> None:
    state = _state(_rebound("person_first_name", 17))
    with pytest.raises(ExecutionError) as exc:
        _chunk_masking.reject_nonstring_positional_pools(state, table=_TABLE)
    assert exc.value.code == _POOL_CODE
    assert exc.value.__cause__ is None


# ---------------------------------------------------------------------------
# uuid rebound to an integer pool, resident, through the live registry
# ---------------------------------------------------------------------------


def _uuid_col(when: str) -> dict[str, Any]:
    return {
        "name": "c",
        "strategy": "faker",
        "provider": "uuid",
        "deterministic": True,
        "namespace": "ns",
        "pool_size": 2,
        "when": when,
    }


def _run_resident(tmp_path: Path, values: list[Any], typ: Any, registry: Any) -> Any:
    table = pa.table(
        {"c": pa.array(values, typ), "g": pa.array(list(range(1, len(values) + 1)), pa.int64())}
    )
    columns = [_uuid_col("g == 1"), {"name": "g", "strategy": "passthrough"}]
    cfg, sources = mt.build_job(tmp_path, {_TABLE: (columns, table)})
    plan, graph, _ns, _default = sup.compile_job(cfg)
    out = PandasExecutionAdapter().run(
        plan,
        sources,
        registry=registry,
        relationship_graph=graph,
        namespace_registry=NamespaceRegistry(bindings=()),
    )
    return out.outputs[_TABLE]


def test_uuid_rebound_to_an_integer_pool_writes_integers_beside_a_retained_integer(
    tmp_path: Path,
) -> None:
    # Two entries: a keyed masking pool of one value is refused as having no alternative.
    out = _run_resident(tmp_path, [3, 9], pa.int64(), _rebound("uuid", 17, 18))
    drawn, kept = out.column("c").to_pylist()
    assert drawn in (17, 18) and kept == 9
    assert out.schema.field("c").type == pa.int64()


def test_uuid_rebound_to_an_integer_pool_over_text_is_refused_without_the_value(
    tmp_path: Path,
) -> None:
    with pytest.raises(ExecutionError) as exc:
        _run_resident(tmp_path, ["a", _MARKER], pa.string(), _rebound("uuid", 17, 18))
    assert exc.value.code == _K
    assert _MARKER not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None


# ---------------------------------------------------------------------------
# Explicit chunking: a gated computed draw is refused at compatibility checking
# ---------------------------------------------------------------------------


def test_explicit_chunking_refuses_a_gated_computed_draw_at_compatibility_checking() -> None:
    column = {
        "name": "c",
        "strategy": "faker",
        "provider": "random_int_range",
        "deterministic": True,
        "namespace": "ns",
        "provider_config": {"min": 7, "max": 7},
        "when": "g == 1",
    }
    config = {
        "tables": [{"name": _TABLE, "columns": [column, {"name": "g", "strategy": "passthrough"}]}]
    }
    with pytest.raises(PlanCompileError) as exc:
        check_chunked_compatibility(config, table=_TABLE, registry=_REG)
    assert exc.value.code == "chunked_strategy_conditions_unmet"
