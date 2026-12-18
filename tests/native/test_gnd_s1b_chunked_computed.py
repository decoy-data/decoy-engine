"""GEN-NONFAKER-DRAWS S1b: the chunked route runs exact-string computed faker draws natively.

A computed draw (`uuid`, a string `random_choice`) has no pool. Over a string source the chunked
native route runs it through the same batch function as the sequential route, and the chunked
oracle runs it when native declines. Every leg must give the whole-frame bytes for every chunk
size. Expected values are the whole-frame pipeline's, never recomputed by the code under test.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from decoy_engine.execution._chunked import run_mask_pipeline_chunked
from decoy_engine.execution._strategies._faker_positional import faker_selection_namespace
from decoy_engine.execution.native import _chunked_pools
from decoy_engine.execution.native._dispatch import NodeRouteRecord
from decoy_engine.execution.native._operator_params import ComputedDrawSource, FakerParams
from decoy_engine.execution.native._operator_step import run_kernel_step
from decoy_engine.execution.native._real_type_admission import real_type_decline
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode, column_decline
from decoy_engine.execution.native.draw import _computed_batch
from decoy_engine.generation.pool import computed_draw_spec, computed_selection_namespace
from decoy_engine.plan import PlanCompileError
from tests.native._b8_support import FORCE, run_one, with_force
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    force_oracle,
    force_whole_oracle,
    key_provider,
    make_config,
    passthrough,
    split,
)
from tests.native._chunked_faker_support import nd_faker
from tests.unit.execution.strategies.test_faker_computed import (
    CHOICE_KW,
    INT_KW,
    TestChunkedRouting,
)
from tests.unit.execution.strategies.test_faker_computed_variant import uuid_as_int

UUID = ("uuid", {})
STR_CHOICE = ("random_choice", CHOICE_KW)

by_provider = pytest.mark.parametrize(
    ("provider", "config"), [UUID, STR_CHOICE], ids=["uuid", "choice"]
)
by_mode = pytest.mark.parametrize(
    "deterministic", [True, False], ids=["deterministic", "positional"]
)

_columns = TestChunkedRouting._columns
_table = TestChunkedRouting._table


def _pipeline(columns: list[dict[str, Any]], table: pa.Table, tmp_path: Path, **kw: Any) -> Any:
    """`run_pipeline` over `table`, keeping the whole result (its quality metrics included)."""
    cfg = make_config(columns)
    src, dst = str(tmp_path / "in.parquet"), str(tmp_path / "out.parquet")
    pq.write_table(table, src)
    cfg["sources"][TABLE] = {"type": "file", "format": "parquet", "path": src}
    cfg["targets"][TABLE] = {"type": "file", "format": "parquet", "path": dst}
    return run_pipeline(
        cfg, {TABLE: table}, engine_version=ENGINE_VERSION, key_provider=key_provider(), **kw
    )


def _whole(columns: list[dict[str, Any]], table: pa.Table, tmp_path: Path, **kw: Any) -> pa.Table:
    out = _pipeline(columns, table, tmp_path, auto_chunk=False, **kw).outputs[TABLE]
    assert isinstance(out, pa.Table)
    return out


def _route_of(run: Any, column: str) -> str:
    return next(n.route for n in run.ev[0].node_routes if n.column == column)


# ---------------------------------------------------------------------------
# AT-1 to AT-3: every leg equals the whole frame.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
@by_mode
@by_provider
@pytest.mark.parametrize("size", [1, 4, 7, 30])
def test_chunked_native_equals_whole_frame(provider, config, deterministic, size, tmp_path):
    columns = _columns(provider, config, deterministic)
    whole = _whole(columns, _table(), tmp_path)
    run = run_one(make_config(columns), split(_table(), size))
    out = pa.concat_tables(run.out)
    assert run.ev[0].native_admitted, run.ev[0].reroute_reason
    assert out.schema.field("f").type == pa.string()
    assert out.column("f").to_pylist() == whole.column("f").to_pylist()
    assert out.column("f").to_pylist()[3] is None
    assert _route_of(run, "f") == "native_pool"


@by_mode
@by_provider
def test_chunked_oracle_equals_whole_frame(provider, config, deterministic, tmp_path, monkeypatch):
    force_whole_oracle(monkeypatch)  # f itself must run on the oracle, not ride the mixed split
    columns = _columns(provider, config, deterministic)
    whole = _whole(columns, _table(), tmp_path)
    chunks = [with_force(c) for c in split(_table(), 7)]
    run = run_one(make_config([*columns, force_oracle(FORCE)]), chunks)
    assert run.ev[0].native_admitted is False
    assert _route_of(run, "f") == "oracle"
    out = pa.concat_tables(run.out)
    assert out.column("f").to_pylist() == whole.column("f").to_pylist()
    assert out.schema.field("f").type == pa.string()


@NEEDS_COMPANION
@by_mode
@by_provider
def test_chunked_mixed_split_equals_whole_frame(provider, config, deterministic, tmp_path):
    """A Python-only column beside the computed column splits the table: f stays native, the
    forced column goes to Python, and f still equals the whole-frame result."""
    columns = _columns(provider, config, deterministic)
    whole = _whole(columns, _table(), tmp_path)
    chunks = [with_force(c) for c in split(_table(), 7)]
    run = run_one(make_config([*columns, force_oracle(FORCE)]), chunks)
    assert run.ev[0].native_admitted, run.ev[0].reroute_reason
    assert _route_of(run, "f") == "native_pool"
    assert _route_of(run, FORCE) == "oracle"
    out = pa.concat_tables(run.out)
    assert out.column("f").to_pylist() == whole.column("f").to_pylist()
    assert out.schema.field("f").type == pa.string()


@NEEDS_COMPANION
@by_mode
@by_provider
def test_auto_routing_runs_chunked_and_equals_whole_frame(
    provider, config, deterministic, tmp_path
):
    columns = _columns(provider, config, deterministic)
    whole = _whole(columns, _table(), tmp_path)
    auto = _pipeline(columns, _table(), tmp_path, auto_chunk_threshold_rows=3, chunk_size_rows=4)
    assert auto.quality_metrics["auto_chunk"]["mode"] == "chunked"
    out = auto.outputs[TABLE]
    assert out.column("f").to_pylist() == whole.column("f").to_pylist()
    assert out.schema.field("f").type == pa.string()
    route = auto.quality_metrics["chunked_route"]
    assert route["native_admitted"] is True
    backend = {c["column"]: c for c in route["columns"]}["f"]["executed_backend"]
    # A computed draw runs the compiled hash kernel: it is not a pool selection.
    assert backend == "rust_companion"


# ---------------------------------------------------------------------------
# AT-4, AT-7, AT-14: what stays whole-frame.
# ---------------------------------------------------------------------------

_INT_CHOICE = {"elements": [1, 2, 3]}


@by_mode
@pytest.mark.parametrize(
    ("provider", "config"),
    [("random_int_range", INT_KW), ("random_choice", _INT_CHOICE)],
    ids=["int_range", "int_choice"],
)
def test_non_string_computed_keeps_whole_frame_refusal(provider, config, deterministic):
    columns = _columns(provider, config, deterministic)
    with pytest.raises(PlanCompileError) as exc:
        run_one(make_config(columns), split(_table(), 7))
    assert exc.value.code == "chunked_strategy_conditions_unmet"


def _gated_table(all_null: bool) -> pa.Table:
    n = TestChunkedRouting.ROWS
    f = [None] * n if all_null else [None if i % 7 == 3 else f"v{i % 5}" for i in range(n)]
    q = ["x" if i % 3 == 0 else "y" for i in range(n)]
    return pa.table({"f": pa.array(f, pa.string()), "q": pa.array(q), "p": pa.array(range(n))})


def _gated_columns(provider, config, deterministic) -> list[dict[str, Any]]:
    f, p = _columns(provider, config, deterministic)
    return [{**f, "when": "q == 'x'"}, passthrough("q"), p]


@by_mode
@by_provider
@pytest.mark.parametrize("all_null", [False, True], ids=["values", "all_null"])
def test_computed_with_when_keeps_whole_frame(provider, config, deterministic, all_null, tmp_path):
    columns = _gated_columns(provider, config, deterministic)
    table = _gated_table(all_null)
    if not all_null:
        with pytest.raises(PlanCompileError) as exc:
            run_one(make_config(columns), split(table, 7))
        assert exc.value.code == "chunked_strategy_conditions_unmet"
    whole = _whole(columns, table, tmp_path)
    auto = _pipeline(columns, table, tmp_path, auto_chunk_threshold_rows=3, chunk_size_rows=4)
    out = auto.outputs[TABLE]
    assert out.column("f").to_pylist() == whole.column("f").to_pylist()
    assert out.schema.field("f").type == whole.schema.field("f").type


@by_mode
def test_rebound_uuid_keeps_whole_frame(deterministic, tmp_path):
    from decoy_engine.execution._chunked import check_chunked_compatibility

    columns = _columns("uuid", {}, deterministic)
    registry = uuid_as_int()
    with pytest.raises(PlanCompileError) as exc:
        check_chunked_compatibility(make_config(columns), table=TABLE, registry=registry)
    assert exc.value.code == "chunked_strategy_conditions_unmet"
    whole = _whole(columns, _table(), tmp_path, registry=registry)
    auto = _pipeline(
        columns,
        _table(),
        tmp_path,
        registry=registry,
        auto_chunk_threshold_rows=3,
        chunk_size_rows=4,
    )
    out = auto.outputs[TABLE]
    assert out.column("f").to_pylist() == whole.column("f").to_pylist()
    assert out.schema.field("f").type == whole.schema.field("f").type


# ---------------------------------------------------------------------------
# AT-5, AT-6: the kernel need and the key namespace.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
@by_mode
def test_uuid_without_crypto_kernel_downgrades_with_code(deterministic, monkeypatch, tmp_path):
    from decoy_engine.execution.native._crypto_ext import CryptoExtensionUnavailableError

    def unavailable() -> Any:
        raise CryptoExtensionUnavailableError("injected")

    monkeypatch.setattr(_chunked_pools, "load_compiled_crypto_kernel", unavailable)
    columns = _columns("uuid", {}, deterministic)
    whole = _whole(columns, _table(), tmp_path)
    run = run_one(make_config(columns), split(_table(), 7))
    assert run.ev[0].native_admitted is False
    assert (run.ev[0].reroute_reason or "").startswith("crypto_extension_unavailable")
    assert pa.concat_tables(run.out).column("f").to_pylist() == whole.column("f").to_pylist()


@NEEDS_COMPANION
@by_provider
def test_positional_namespace_matches_sequential(provider, config, monkeypatch):
    seen: list[str] = []
    real = _computed_batch.computed_draw_array

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs["selection_namespace"])
        return real(*args, **kwargs)

    monkeypatch.setattr(_computed_batch, "computed_draw_array", spy)
    run_one(make_config(_columns(provider, config, False)), split(_table(), 7))
    expected = computed_selection_namespace(faker_selection_namespace(TABLE, "f", None), provider)
    assert seen and set(seen) == {expected}


# ---------------------------------------------------------------------------
# AT-8, AT-9: admission and the empty batch.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("provider", "config"),
    [UUID, STR_CHOICE, ("random_int_range", INT_KW)],
    ids=["uuid", "choice", "int"],
)
def test_real_type_admits_exact_string_computed(provider, config):
    cfg = make_config(_columns(provider, config, True))
    node = (NodeRouteRecord(column="f", strategy="faker", route="native_kernel"),)
    found = real_type_decline(cfg, node, pa.schema([("f", pa.string())]), table=TABLE, profile=None)
    if provider == "random_int_range":
        assert found is not None
        assert found.record == column_decline(
            RouteDeclineCode.FAKER_COMPUTED_OUTPUT_TYPE_UNSUPPORTED, TABLE, "f"
        )
        assert found.reason == "faker_computed_output_type_unsupported:f:random_int_range"
    else:
        assert found is None


@pytest.mark.parametrize("positional", [False, True], ids=["deterministic", "positional"])
def test_empty_chunk_makes_no_kernel_call(positional):
    calls: list[str] = []

    def derive_index_batch(*_a: Any, **_k: Any) -> Any:
        calls.append("index")
        raise AssertionError("an empty batch reached the index kernel")

    stub = SimpleNamespace(derive_index_batch=derive_index_batch)
    spec = computed_draw_spec("mask", "random_choice", CHOICE_KW)
    assert spec is not None
    params = FakerParams(
        "ns", positional=positional, selection_namespace="sel" if positional else None
    )
    result = run_kernel_step(
        params,
        pa.array([], pa.string()),
        pool=ComputedDrawSource(spec, None),
        mask_key=b"k" * 32,
        job_seed=b"j" * 8,
        native_threads=None,
        index_kernel=stub,  # type: ignore[arg-type]
    )
    assert result.out.type == pa.string()
    assert len(result.out) == 0
    assert result.ran is False
    assert calls == []


# ---------------------------------------------------------------------------
# AT-11, AT-12, AT-15: source types and the oracle legs.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
@by_provider
def test_float_source_with_nan_declines_to_oracle(provider, config, tmp_path):
    n = TestChunkedRouting.ROWS
    f = [None if i == 3 else (float("nan") if i == 2 else float(i)) for i in range(n)]
    table = pa.table({"f": pa.array(f, pa.float64()), "p": pa.array(range(n))})
    columns = _columns(provider, config, False)
    whole = _whole(columns, table, tmp_path)
    run = run_one(make_config(columns), split(table, 7))
    # Only f declines, so the table runs mixed: f goes to the oracle by itself and the decline
    # stays on the record against f.
    assert _route_of(run, "f") == "oracle"
    assert [(r.code, r.column, r.table_wide) for r in run.ev[0].decline_records] == [
        (RouteDeclineCode.FAKER_SOURCE_NOT_STRING, "f", False)
    ]
    values = pa.concat_tables(run.out).column("f").to_pylist()
    assert values == whole.column("f").to_pylist()
    assert values[2] is None and values[3] is None


@by_mode
def test_oracle_prewarm_builds_no_pool_for_computed(deterministic, monkeypatch, tmp_path):
    force_whole_oracle(monkeypatch)
    from decoy_engine.generation.pool import PoolBuilder

    columns = _columns("uuid", {}, deterministic)
    whole = _whole(columns, _table(), tmp_path)

    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a pool was built for a computed column")

    monkeypatch.setattr(PoolBuilder, "build", boom)
    table = _table()
    direct = run_mask_pipeline_chunked(
        make_config(columns),
        split(table, 7),
        table=TABLE,
        engine_version=ENGINE_VERSION,
        source_schema=table.schema,
        key_provider=key_provider(),
    )
    assert pa.concat_tables(list(direct)).column("f").to_pylist() == whole.column("f").to_pylist()
    chunks = [with_force(c) for c in split(table, 7)]
    forced = run_one(make_config([*columns, force_oracle(FORCE)]), chunks)
    assert forced.ev[0].native_admitted is False
    assert _route_of(forced, "f") == "oracle"
    assert pa.concat_tables(forced.out).column("f").to_pylist() == whole.column("f").to_pylist()


@by_mode
@by_provider
def test_direct_oracle_all_null_chunk_is_string(provider, config, deterministic, tmp_path):
    table = pa.table({"f": pa.array([None, "a", None, "b"], pa.string()), "p": pa.array(range(4))})
    columns = _columns(provider, config, deterministic)
    whole = _whole(columns, table, tmp_path)
    chunks = list(
        run_mask_pipeline_chunked(
            make_config(columns),
            split(table, 1),
            table=TABLE,
            engine_version=ENGINE_VERSION,
            source_schema=table.schema,
            key_provider=key_provider(),
        )
    )
    assert len(chunks) == 4
    assert {c.schema.field("f").type for c in chunks} == {pa.string()}
    assert pa.concat_tables(chunks).column("f").to_pylist() == whole.column("f").to_pylist()


# ---------------------------------------------------------------------------
# AT-13, AT-16: what the evidence counts.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
@by_mode
@by_provider
def test_computed_step_uses_the_compiled_kernel_and_no_pool_counter(
    provider, config, deterministic, monkeypatch
):
    from decoy_engine.execution.native._crypto_ext import load_compiled_crypto_kernel

    real = load_compiled_crypto_kernel()
    batches: list[int] = []

    class Spy:
        def derive_batch(self, values: Any, **kwargs: Any) -> Any:
            batches.append(len(values))
            return real.derive_batch(values, **kwargs)

    monkeypatch.setattr(_chunked_pools, "load_compiled_crypto_kernel", lambda: Spy())
    run = run_one(make_config(_columns(provider, config, deterministic)), split(_table(), 4))
    ev = run.ev[0]
    assert ev.native_admitted, ev.reroute_reason
    assert ev.compiled_kernel_executed is True
    assert ev.pool_select_executed is False
    assert ev.pool_select_calls == 0
    if provider == "uuid":
        assert len(batches) == sum(1 for c in run.out if c.num_rows)
    else:
        assert batches == []


@NEEDS_COMPANION
@by_mode
def test_pooled_faker_counts_unchanged(deterministic):
    n = TestChunkedRouting.ROWS
    table = pa.table(
        {
            "f": pa.array([None if i % 7 == 3 else f"v{i % 5}" for i in range(n)], pa.string()),
            "g": pa.array([f"n{i % 6}" for i in range(n)], pa.string()),
            "p": pa.array(range(n)),
        }
    )
    pooled = nd_faker("g")
    if deterministic:
        pooled = {**pooled, "deterministic": True, "namespace": "g_ns"}
    f, _p = _columns("uuid", {}, deterministic)
    run = run_one(make_config([f, pooled, passthrough("p")]), split(table, 4))
    ev = run.ev[0]
    assert ev.native_admitted, ev.reroute_reason
    assert ev.pool_select_calls == sum(1 for c in run.out if c.num_rows)
    assert ev.compiled_kernel_executed is True
