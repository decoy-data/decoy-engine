"""CODE-SET-NATIVE S2: out-of-core masks a code_set column only where its key matches the oracle's.

The out-of-core kernel keys the corpus pick on the physical Arrow value and the full-frame
oracle keys it on the value pandas rebuilds. An integer column holding a null becomes float64 in
pandas, so `1` is `"1.0"` there and `"1"` here and the two routes mask one source code to two
different codes. The route now admits only text and null-free integer sources, proves the
null-freedom from resident counts or Parquet footers (a forced run also scans a footer that has
no count), and aborts a run whose batch breaks the proof.

Covers AT-7, AT-8, AT-9, AT-9b, AT-9c, AT-11, AT-12 (the routed refusal), AT-14 and AT-15 of
plan section 14.10. Each route test reads a fact the engine records: the admission verdict, the
route taken, the error code, or the bytes in the sink.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.errors import ConfigError
from decoy_engine.execution import PandasExecutionAdapter, ParquetTransactionalSink
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.execution._pipeline_routing_signals import _source_arrow_types
from decoy_engine.execution.out_of_core import (
    CodeSetSourceFacts,
    _mask_group_c,
    _null_int_guard,
    run_fk_out_of_core,
)
from decoy_engine.execution.out_of_core import _preflight as ooc_preflight
from decoy_engine.execution.out_of_core._compat import check_out_of_core_compatibility
from decoy_engine.execution.out_of_core._null_int_guard import null_free_int_columns
from decoy_engine.execution.physical import compile_physical_plan
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.plan._types import TableSeed
from decoy_engine.profile._readers import LazySource
from decoy_engine.reason_adapter import reason_from_exception
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph
from tests._routing_overrides import override_routing
from tests.acceptance._f06_support import column, config, validate
from tests.parity.test_out_of_core_group_c_parity import (
    _NS,
    _REG,
    _assert_value_equal,
    _plan,
    _seed,
)
from tests.unit.execution.run_stream import _support as rs

CODE = "out_of_core_code_set_source_not_text"
_V = "0.1.0"
# The 14.1 witness: pandas turns this column into float64 (`1.0`), so the oracle keys differ.
INT_WITH_NULL = [1, None, 2, 1]
INT_NULL_FREE = [1, 3, 2, 1]
_OPTION_SETS = [
    pytest.param({}, id="default"),
    pytest.param({"mode.string_storage": "pyarrow"}, id="pyarrow-storage"),
    pytest.param({"future.infer_string": True}, id="infer-string"),
]


def _option_context(opts: dict[str, Any]) -> Any:
    if not opts:
        return contextlib.nullcontext()
    flat: list[Any] = []
    for key, value in opts.items():
        flat += [key, value]
    return pd.option_context(*flat)


# ---------------------------------------------------------------------------
# Plan-level jobs: a hash key, a code_set payload on parent and child
# ---------------------------------------------------------------------------

_CODE_SEED = _seed("code_set", namespace="cs", provider_config=(("code_set", "icd10"),))


def _typed_job(
    parent_pay: pa.Array,
    child_pay: pa.Array | None = None,
    *,
    policy: OrphanPolicy = OrphanPolicy.PRESERVE,
) -> tuple[Any, dict[str, pa.Table], RelationshipGraph]:
    n = len(parent_pay)
    key = _seed("hash", namespace="kns")
    parent = pa.table({"pk": pa.array([f"p{i}" for i in range(n)]), "pay": parent_pay})
    child = pa.table({"fk": pa.array([f"p{i}" for i in range(n)]), "cpay": child_pay or parent_pay})
    plan = _plan(
        (
            ("parent", TableSeed(per_column=(("pk", key), ("pay", _CODE_SEED)), per_group=())),
            ("child", TableSeed(per_column=(("fk", key), ("cpay", _CODE_SEED)), per_group=())),
        )
    )
    graph = RelationshipGraph(
        edges=(
            RelationshipEdge(
                parent_table="parent",
                parent_columns=("pk",),
                child_table="child",
                child_columns=("fk",),
                namespace="kns",
                orphan_policy=policy,
            ),
        ),
        ordering=(),
    )
    return plan, {"parent": parent, "child": child}, graph


def _work(plan: Any, graph: RelationshipGraph) -> list[Any]:
    from decoy_engine.execution._runner import build_work_list, order_work

    return list(order_work(build_work_list(plan, _REG), graph))


def _admission(
    plan: Any, graph: RelationshipGraph, sources: dict[str, Any], *, scan: bool = False
) -> Any:
    """The gate verdict routing computes: schema types plus the null-free proof from the sources."""
    facts = CodeSetSourceFacts(
        null_free_int_columns(_work(plan, graph), sources, graph, scan=scan),
        defer_unknown=scan,
    )
    return check_out_of_core_compatibility(
        plan,
        _work(plan, graph),
        graph,
        source_types=_source_arrow_types(sources),
        code_set_facts=facts,
    )


def _lazy(tmp_path: Path, tables: dict[str, pa.Table], **write: Any) -> dict[str, LazySource]:
    out: dict[str, LazySource] = {}
    for name, table in tables.items():
        path = tmp_path / f"{name}.parquet"
        pq.write_table(table, path, **write)
        out[name] = LazySource(path)
    return out


# ---------------------------------------------------------------------------
# AT-8: admitted sources run out-of-core and equal the oracle (14.9 grid)
# ---------------------------------------------------------------------------

_ADMITTED: dict[str, pa.Array] = {
    "string": pa.array(["a1", "b2", None, "a1", "c3"], pa.string()),
    "large_string": pa.array(["a1", "b2", None, "a1", "c3"], pa.large_string()),
    "int64_null_free": pa.array([1, 3, 2, 1, 5], pa.int64()),
}


@pytest.mark.parametrize("opts", _OPTION_SETS)
@pytest.mark.parametrize("batch_rows", [None, 2, 1])
@pytest.mark.parametrize("lazy", [False, True], ids=["resident", "lazy-footer-stats"])
@pytest.mark.parametrize("kind", list(_ADMITTED))
def test_admitted_sources_stay_out_of_core_and_equal_the_oracle(
    tmp_path: Path, kind: str, lazy: bool, batch_rows: int | None, opts: dict[str, Any]
) -> None:
    plan, tables, graph = _typed_job(_ADMITTED[kind])
    sources: dict[str, Any] = _lazy(tmp_path, tables) if lazy else tables
    assert _admission(plan, graph, sources).accepted, f"{kind}: the gate must admit"
    with _option_context(opts):
        oracle = PandasExecutionAdapter().run(
            plan, tables, registry=_REG, relationship_graph=graph, namespace_registry=_NS
        )
        ooc = run_fk_out_of_core(
            plan,
            sources,
            config={},
            registry=_REG,
            relationship_graph=graph,
            batch_rows=batch_rows,
        )
    for name in oracle.outputs:
        _assert_value_equal(oracle.outputs[name], ooc.outputs[name], f"{kind}/{batch_rows}:{name}")


def test_the_oracle_witness_really_differs_without_the_gate() -> None:
    """The 14.1 defect on the kernel itself: int64 with a null keys differently on the two routes."""
    plan, tables, graph = _typed_job(pa.array(INT_WITH_NULL, pa.int64()))
    oracle = PandasExecutionAdapter().run(
        plan, tables, registry=_REG, relationship_graph=graph, namespace_registry=_NS
    )
    assert not _admission(plan, graph, tables).accepted
    with pytest.raises(ExecutionError) as caught:
        run_fk_out_of_core(plan, tables, config={}, registry=_REG, relationship_graph=graph)
    assert caught.value.code == CODE
    assert oracle.outputs["parent"].column("pay").null_count == 1


# ---------------------------------------------------------------------------
# Config-level jobs for run_pipeline: parent(id, pay) -> child(parent_id, cpay)
# ---------------------------------------------------------------------------


def _code_col(name: str) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "code_set",
        "namespace": "cs",
        "provider_config": {"code_set": "icd10"},
    }


def _job_tables(values: list[Any], pay_type: pa.DataType | None = None) -> dict[str, pa.Table]:
    pay_type = pay_type or pa.int64()
    n = len(values)
    return {
        "parent": pa.table(
            {"id": pa.array([f"p{i}" for i in range(n)]), "pay": pa.array(values, pay_type)}
        ),
        "child": pa.table(
            {
                "parent_id": pa.array([f"p{i}" for i in range(n)]),
                "cpay": pa.array(list(reversed(values)), pay_type),
            }
        ),
    }


def _job_config(
    tmp_path: Path,
    tables: dict[str, pa.Table],
    *,
    stats: bool = True,
    row_group_size: int | None = None,
    declared: bool = False,
) -> dict[str, Any]:
    """Write the tables as Parquet and return the FK config over them."""
    paths = {}
    for name, table in tables.items():
        path = tmp_path / f"{name}.parquet"
        pq.write_table(table, path, write_statistics=stats, row_group_size=row_group_size)
        paths[name] = str(path)
    pay = _code_col("pay")
    if declared:
        pay |= {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {n: {"type": "file", "path": p, "format": "parquet"} for n, p in paths.items()},
        "targets": {
            n: {"type": "file", "path": str(tmp_path / f"{n}.out.parquet"), "format": "parquet"}
            for n in tables
        },
        "tables": [
            {
                "name": "parent",
                "columns": [{"name": "id", "strategy": "hash", "namespace": "ns"}, pay],
            },
            {
                "name": "child",
                "columns": [
                    {"name": "parent_id", "strategy": "hash", "namespace": "ns"},
                    _code_col("cpay"),
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["parent_id"]}],
                "orphan_policy": "preserve",
                "namespace": "ns",
            }
        ],
    }


def _values(outputs: dict[str, pa.Table]) -> dict[str, dict[str, list[Any]]]:
    return {name: table.to_pydict() for name, table in outputs.items()}


def _route(result: Any) -> str:
    return str(result.quality_metrics["execution"]["execution_mode"])


def _routing_facts(cfg: dict[str, Any], sources: dict[str, Any], **extra: Any) -> Any:
    inputs = capture_physical_plan_inputs(
        cfg,
        sources,
        engine_version=_V,
        out_of_core_threshold_rows=2,
        use_byte_estimate_routing=False,
        **extra,
    )
    return inputs, inputs.out_of_core_facts


def _full_frame(cfg: dict[str, Any], tables: dict[str, pa.Table]) -> dict[str, Any]:
    result = run_pipeline(cfg, tables, engine_version=_V, execution_mode="full_frame")
    return _values(result.outputs)


# ---------------------------------------------------------------------------
# AT-7: the 14.1 witness end to end, on resident and lazy sources
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("source_kind", ["resident", "lazy"])
def test_int_with_null_code_column_leaves_out_of_core_and_matches_full_frame(
    tmp_path: Path, source_kind: str
) -> None:
    tables = _job_tables(INT_WITH_NULL)
    cfg = _job_config(tmp_path, tables)
    sources: dict[str, Any] = (
        tables
        if source_kind == "resident"
        else {n: LazySource(Path(d["path"])) for n, d in cfg["sources"].items()}
    )
    expected = _full_frame(cfg, tables)
    with override_routing(byte_estimate=False):
        _inputs, facts = _routing_facts(cfg, sources)
        auto = run_pipeline(cfg, sources, engine_version=_V, out_of_core_threshold_rows=2)
    assert (facts.compatible, facts.reject_code) == (False, CODE)
    assert _route(auto) != "out_of_core"
    assert _values(auto.outputs) == expected


def test_physical_plan_in_auto_does_not_pick_out_of_core_for_the_witness(tmp_path: Path) -> None:
    tables = _job_tables(INT_WITH_NULL)
    cfg = _job_config(tmp_path, tables)
    with override_routing(byte_estimate=False):
        inputs, _facts = _routing_facts(cfg, tables)
    drivers = {t.driver.value for t in compile_physical_plan(inputs).tables}
    assert "out_of_core" not in drivers


# ---------------------------------------------------------------------------
# AT-9: routing, the physical shadow, the stream route and the preflight agree
# ---------------------------------------------------------------------------

_AT9_CASES = [
    pytest.param(INT_WITH_NULL, pa.int64(), False, id="int-with-null"),
    pytest.param(INT_NULL_FREE, pa.int64(), True, id="int-null-free"),
    pytest.param(["a", "b", None, "a"], pa.string(), True, id="string"),
]


@pytest.mark.parametrize(("values", "pay_type", "admitted"), _AT9_CASES)
def test_routing_shadow_stream_and_preflight_agree(
    tmp_path: Path, values: list[Any], pay_type: pa.DataType, admitted: bool
) -> None:
    tables = _job_tables(values, pay_type)
    cfg = _job_config(tmp_path, tables)
    lazy = {n: LazySource(Path(d["path"])) for n, d in cfg["sources"].items()}
    with override_routing(byte_estimate=False):
        inputs, facts = _routing_facts(cfg, lazy)
    # routing
    assert facts.compatible is admitted
    assert facts.reject_code == (None if admitted else CODE)
    # physical shadow in auto
    drivers = {t.driver.value for t in compile_physical_plan(inputs).tables}
    assert ("out_of_core" in drivers) is admitted
    # preflight, with the loaded sources
    preflight_kwargs: dict[str, Any] = {
        "registry": inputs.registry,
        "relationship_graph": inputs.graph,
        "key_provider": None,
        "vault_writer": None,
        "config": None,
        "batch_rows": None,
        "out_of_core_reorder_threshold_rows": None,
    }
    if admitted:
        ooc_preflight.run_preflight(inputs.plan, lazy, **preflight_kwargs)
    else:
        with pytest.raises(ExecutionError) as caught:
            ooc_preflight.run_preflight(inputs.plan, lazy, **preflight_kwargs)
        assert caught.value.code == CODE
    # the stream route's forced check
    sink, target = rs.engine_sink(tmp_path)
    if admitted:
        result = rs.run_stream(cfg, lazy, sink)
        assert _route(result) == "out_of_core"
        want = _full_frame(cfg, tables)
        for name in tables:
            got = pq.read_table(target / f"{name}.parquet").to_pydict()
            assert got == want[name], name
    else:
        with pytest.raises(ExecutionError) as caught:
            rs.run_stream(cfg, lazy, sink)
        # The old text named the routing reject code; now only the registered summary shows.
        assert caught.value.code == "streaming_unavailable"
        assert caught.value.message == reasons.get("runtime", "streaming_unavailable").summary
        assert not target.exists()


def test_forced_loader_text_job_runs_and_matches_full_frame(tmp_path: Path) -> None:
    tables = _job_tables(["a", "b", None, "a"], pa.string())
    cfg = _job_config(tmp_path, tables)
    forced = run_pipeline(
        cfg,
        {},
        engine_version=_V,
        execution_mode="out_of_core",
        source_loader=lambda name: tables[name],
        source_loader_schemas={n: t.schema for n, t in tables.items()},
    )
    assert _route(forced) == "out_of_core"
    assert _values(forced.outputs) == _full_frame(cfg, tables)


def test_forced_loader_int_with_null_is_refused_at_preflight_before_any_write(
    tmp_path: Path,
) -> None:
    tables = _job_tables([94310417, None, 2, 94310417])
    cfg = _job_config(tmp_path, tables)
    sink = ParquetTransactionalSink(tmp_path / "out")
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(
            cfg,
            {},
            engine_version=_V,
            execution_mode="out_of_core",
            sink=sink,
            source_loader=lambda name: tables[name],
            source_loader_schemas={n: t.schema for n, t in tables.items()},
        )
    assert caught.value.code == CODE
    assert caught.value.message == reasons.get("runtime", CODE).summary
    assert "94310417" not in caught.value.message
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").glob("*.parquet"))


# ---------------------------------------------------------------------------
# AT-9b: a footer with no null count is scanned only when the run is forced
# ---------------------------------------------------------------------------


def _no_stats_job(tmp_path: Path, values: list[Any]) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    tables = _job_tables(values)
    # The child keeps the parent's order, so each file holds its only null in its last row group.
    tables["child"] = pa.table(
        {"parent_id": tables["child"].column("parent_id"), "cpay": pa.array(values, pa.int64())}
    )
    return _job_config(tmp_path, tables, stats=False, row_group_size=2), tables


def _lazy_of(cfg: dict[str, Any]) -> dict[str, LazySource]:
    return {n: LazySource(Path(d["path"])) for n, d in cfg["sources"].items()}


_NULL_FREE_6 = [1, 2, 3, 4, 5, 6]
_NULL_LAST_GROUP = [1, 2, 3, 4, 5, None]


@pytest.mark.parametrize("values", [_NULL_FREE_6, _NULL_LAST_GROUP], ids=["a-null-free", "b-late"])
def test_auto_declines_a_column_whose_footer_has_no_null_count(
    tmp_path: Path, values: list[Any]
) -> None:
    cfg, _tables = _no_stats_job(tmp_path, values)
    with override_routing(byte_estimate=False):
        _inputs, facts = _routing_facts(cfg, _lazy_of(cfg))
    assert (facts.compatible, facts.reject_code) == (False, CODE)


def test_forced_run_scans_the_footer_and_runs_a_null_free_column(tmp_path: Path) -> None:
    cfg, tables = _no_stats_job(tmp_path, _NULL_FREE_6)
    forced = run_pipeline(cfg, _lazy_of(cfg), engine_version=_V, execution_mode="out_of_core")
    assert _route(forced) == "out_of_core"
    assert _values(forced.outputs) == _full_frame(cfg, tables)


def test_forced_run_scans_to_the_last_row_group_and_refuses_before_any_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two-row scan batches, so a scan that stops after its first batch would miss the late null.
    monkeypatch.setattr(_null_int_guard, "_SCAN_BATCH_ROWS", 2)
    cfg, _tables = _no_stats_job(tmp_path, _NULL_LAST_GROUP)
    sink = ParquetTransactionalSink(tmp_path / "out")
    with pytest.raises(ConfigError) as caught:
        run_pipeline(
            cfg,
            _lazy_of(cfg),
            engine_version=_V,
            execution_mode="out_of_core",
            sink=sink,
        )
    assert reason_from_exception(caught.value).code == "out_of_core_ineligible"
    assert CODE in str(caught.value)
    assert not (tmp_path / "out").exists()


def test_stream_precheck_scans_so_a_valid_job_streams_out_of_core(tmp_path: Path) -> None:
    cfg, tables = _no_stats_job(tmp_path, _NULL_FREE_6)
    sink, target = rs.engine_sink(tmp_path)
    result = rs.run_stream(cfg, _lazy_of(cfg), sink)
    assert _route(result) == "out_of_core"
    want = _full_frame(cfg, tables)
    for name in tables:
        assert pq.read_table(target / f"{name}.parquet").to_pydict() == want[name], name


# ---------------------------------------------------------------------------
# AT-9c: an auto job whose source facts are unknown completes on a fallback route
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("child_via", ["loader", "descriptor-loader"])
def test_auto_with_unknown_source_facts_declines_and_the_job_completes(
    tmp_path: Path, child_via: str
) -> None:
    tables = _job_tables([1, None, 2, 1, 3, 2])
    # The resident parent holds text, so only the child, which the routing facts never see,
    # can make the gate decline.
    tables["parent"] = pa.table(
        {"id": tables["parent"].column("id"), "pay": pa.array(list("abcdef"), pa.string())}
    )
    cfg = _job_config(tmp_path, tables)
    loader = (
        (lambda name: pq.read_table(cfg["sources"][name]["path"]))
        if child_via == "descriptor-loader"
        else (lambda name: tables[name])
    )
    expected = _full_frame(cfg, tables)
    with override_routing(byte_estimate=False):
        inputs = capture_physical_plan_inputs(
            cfg,
            {"parent": tables["parent"]},
            engine_version=_V,
            out_of_core_threshold_rows=2,
            use_byte_estimate_routing=False,
            source_loader=loader,
            source_loader_schemas={n: t.schema for n, t in tables.items()},
        )
        result = run_pipeline(
            cfg,
            {"parent": tables["parent"]},
            engine_version=_V,
            out_of_core_threshold_rows=2,
            source_loader=loader,
            source_loader_schemas={n: t.schema for n, t in tables.items()},
        )
    assert inputs.out_of_core_facts.reject_code == CODE
    assert _route(result) != "out_of_core"
    assert _values(result.outputs) == expected


# ---------------------------------------------------------------------------
# AT-11: declarations
# ---------------------------------------------------------------------------


def test_declared_text_code_column_is_admitted_and_equals_full_frame(tmp_path: Path) -> None:
    tables = _job_tables(["a", "b", None, "a"], pa.string())
    cfg = validate(_job_config(tmp_path, tables, declared=True))
    forced = run_pipeline(cfg, tables, engine_version=_V, execution_mode="out_of_core")
    assert _route(forced) == "out_of_core"
    assert _values(forced.outputs) == _full_frame(cfg, tables)


def test_declared_integer_code_set_column_fails_compile_as_on_base(tmp_path: Path) -> None:
    from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract
    from decoy_engine.plan._errors import PlanCompileError

    src = tmp_path / "t.csv"
    src.write_text("code\n1\n", encoding="utf-8")
    raw = config(
        [
            column(
                "code",
                "code_set",
                namespace="cs",
                provider_config={"code_set": "icd10"},
                logical_type="integer",
                parse_format={"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
            )
        ],
        source_path=str(src),
    )
    with pytest.raises(PlanCompileError) as caught:
        compile_declared_casting_contract(validate(raw))
    assert caught.value.code == "declared_type_strategy_incompatible"


@pytest.mark.parametrize("fmt", ["cobol/comp-3/v1", "cobol/zoned-ebcdic-trailing/v1"])
def test_no_binary_input_contract_compiles_for_a_string_code_set_column(
    tmp_path: Path, fmt: str
) -> None:
    """The plan's M18 question (14.5): a binary-input string contract does not exist, so the
    gate has no declaration branch to keep. A binary format has a decimal logical type, and
    code_set accepts `string` only."""
    from decoy_engine.plan._checks_declared_casting import compile_declared_casting_contract

    src = tmp_path / "t.parquet"
    pq.write_table(pa.table({"code": pa.array([b"\x01\x2c"], pa.binary())}), src)
    raw = config(
        [
            column(
                "code",
                "code_set",
                namespace="cs",
                provider_config={"code_set": "icd10"},
                logical_type="string",
                parse_format={"id": fmt, "precision": 5, "scale": 2, "signed": True},
            )
        ],
        source_path=str(src),
    )
    raw["sources"]["people"]["format"] = "parquet"
    with pytest.raises(Exception, match=r"."):
        compile_declared_casting_contract(validate(raw))


# ---------------------------------------------------------------------------
# AT-12 (routed refusals): no cell value in a forced routing error
# ---------------------------------------------------------------------------


def test_forced_routing_refusal_carries_no_cell_value(tmp_path: Path) -> None:
    tables = _job_tables([94310417, None, 2, 94310417])
    cfg = _job_config(tmp_path, tables)
    with pytest.raises(ConfigError) as caught:
        run_pipeline(cfg, tables, engine_version=_V, execution_mode="out_of_core")
    assert reason_from_exception(caught.value).code == "out_of_core_ineligible"
    assert CODE in str(caught.value)
    assert "94310417" not in str(caught.value)


# ---------------------------------------------------------------------------
# AT-14: the kernel backstop aborts a run with nothing committed
# ---------------------------------------------------------------------------


def test_a_stale_footer_aborts_in_the_kernel_and_commits_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    values = [1, 2, 3, 4, 5, 6, 7, None]
    plan, tables, graph = _typed_job(pa.array(values, pa.int64()))
    sources = _lazy(tmp_path, tables, row_group_size=2)
    # The footer counts a null, so the real proof refuses; stand in for a stale footer that
    # says zero, which is the only way the gate and preflight let this column through.
    monkeypatch.setattr(
        ooc_preflight,
        "null_free_int_columns",
        lambda work, srcs, graph_, *, scan: frozenset({("parent", "pay"), ("child", "cpay")}),
    )
    real = _mask_group_c._code_set_array
    batches: list[int] = []

    def spy(values_: Any, **kwargs: Any) -> Any:
        batches.append(len(values_))
        return real(values_, **kwargs)

    monkeypatch.setattr(_mask_group_c, "_code_set_array", spy)
    target = tmp_path / "published"
    with pytest.raises(ExecutionError) as caught:
        run_fk_out_of_core(
            plan,
            sources,
            config={},
            registry=_REG,
            relationship_graph=graph,
            batch_rows=2,
            sink=ParquetTransactionalSink(target),
        )
    assert caught.value.code == CODE
    assert len(batches) >= 2, "the kernel must have run a clean batch before the abort"
    assert not target.exists() or not list(target.glob("*.parquet"))


# ---------------------------------------------------------------------------
# AT-15: an FK child column the join resolves is never read by the code_set kernel
# ---------------------------------------------------------------------------


def test_fk_child_code_column_with_a_null_keeps_running_forced() -> None:
    # A passthrough key keeps the FK output int64, so the run reaches the code_set column.
    key = _seed("passthrough")
    parent = pa.table({"pk": pa.array([1, 2, 3], pa.int64()), "pay": pa.array(["a", "b", "c"])})
    child = pa.table({"fk": pa.array([1, None, 2, 1], pa.int64())})
    plan = _plan(
        (
            ("parent", TableSeed(per_column=(("pk", key), ("pay", _CODE_SEED)), per_group=())),
            ("child", TableSeed(per_column=(("fk", _CODE_SEED),), per_group=())),
        )
    )
    graph = RelationshipGraph(
        edges=(
            RelationshipEdge(
                parent_table="parent",
                parent_columns=("pk",),
                child_table="child",
                child_columns=("fk",),
                namespace="kns",
                orphan_policy=OrphanPolicy.PRESERVE,
            ),
        ),
        ordering=(),
    )
    sources = {"parent": parent, "child": child}
    assert _admission(plan, graph, sources).accepted
    oracle = PandasExecutionAdapter().run(
        plan, sources, registry=_REG, relationship_graph=graph, namespace_registry=_NS
    )
    ooc = run_fk_out_of_core(plan, sources, config={}, registry=_REG, relationship_graph=graph)
    for name in oracle.outputs:
        _assert_value_equal(oracle.outputs[name], ooc.outputs[name], f"fk-child:{name}")


# ---------------------------------------------------------------------------
# A shape decline names the cause before a source decline, at every entry point
# ---------------------------------------------------------------------------

_SHAPE = "out_of_core_code_set_shape_unsupported"


@pytest.mark.parametrize("override", [("chapter_preserve", True), ("mode", "gen")])
def test_a_shape_decline_wins_over_the_source_decline(override: tuple[str, Any]) -> None:
    seed = _seed(
        "code_set",
        namespace="cs",
        provider_config=(("code_set", "icd10"), override),
    )
    plan, tables, graph = _typed_job(pa.array([1.5, 2.5], pa.float64()))
    plan = _plan(
        tuple(
            (
                name,
                TableSeed(
                    per_column=tuple(
                        (c, seed if c in {"pay", "cpay"} else s_) for c, s_ in ts.per_column
                    ),
                    per_group=(),
                ),
            )
            for name, ts in plan.seed_envelope.per_table
        )
    )
    types = _source_arrow_types(tables)
    gate = check_out_of_core_compatibility(plan, _work(plan, graph), graph, source_types=types)
    assert {r.code for r in gate.rejections} == {_SHAPE}
    with pytest.raises(ExecutionError) as caught:
        run_fk_out_of_core(plan, tables, config={}, registry=_REG, relationship_graph=graph)
    assert caught.value.code == _SHAPE
