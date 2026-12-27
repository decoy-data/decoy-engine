"""Phase 5 Track B acceptance: native deterministic categorical.

Byte-identity (value AND Arrow FIELD TYPE) vs the pandas oracle is the merge
gate, proven at two boundaries: the shadow coordinator's assembled output
(`run_shadow_and_oracle` + `assert_shadow_matches_oracle`, which hard-compares
`schema.field(...).type`), and the production unified-slice `ExecutionResult`
(flag-off vs flag-on). The seam is proven both ways: the FULL-FRAME route
EXECUTES native categorical (positive route/kernel evidence), and the CHUNKED
route admits it only when it is native-admissible (slice C1), declining the rest. Since
MASK-VALUE-KEYED S2 a categorical rule is always value-keyed: a written `deterministic: false`
reads as true and an omitted namespace takes `mask.categorical`, so the seeded position-keyed
variant no longer exists on any route.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.determinism import strategy_root
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._chunked_profile import first_chunk_profile
from decoy_engine.execution._unified_slice import QUALITY_METRICS_KEY
from decoy_engine.execution.native._categorical_prepared import PreparedCategorical
from decoy_engine.execution.native._companion_status import native_companion_status
from decoy_engine.execution.native._dispatch import plan_native_route
from decoy_engine.execution.native._operator_config_rejections import (
    is_deterministic_categorical,
)
from decoy_engine.execution.native._operator_params import CategoricalParams
from decoy_engine.execution.native._plan import native_route_eligibility
from decoy_engine.execution.physical._compiler import compile_physical_plan
from decoy_engine.execution.physical._plan import ExecutionBinding, KeyBinding
from decoy_engine.execution.physical._shadow_diff_codes import ShadowDifference
from decoy_engine.execution.physical._shadow_operators import OperatorCallEvidence, run_operator
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.keyprovider import SecretKeyProvider
from decoy_engine.providers_v2 import get_default_registry
from tests.physical._shadow_helpers import (
    ENGINE_VERSION,
    assert_every_node_bound,
    assert_route_evidence_matches_plan,
    assert_shadow_matches_oracle,
    build_config,
    run_shadow_and_oracle,
    write_read_only_fixture,
)

_MASK_KEY = bytes(range(32))


def _kp() -> SecretKeyProvider:
    return SecretKeyProvider(secret=_MASK_KEY, key_version="v1")


def _cat_column(pc: dict[str, Any], *, deterministic: bool = True, namespace: str = "ns") -> dict:
    col: dict[str, Any] = {
        "name": "c",
        "strategy": "categorical",
        "namespace": namespace,
        "provider_config": pc,
    }
    if deterministic:
        col["deterministic"] = True
    return col


# ── Byte-identity: coordinator vs oracle (value + Arrow field type) ──

_UNI = ["red", "green", "blue"]

_CASES = [
    ("uniform_populated", ["a", "b", "c", "d", "e"], {"categories": _UNI}),
    ("uniform_null_dup_unicode", ["a", None, "a", "café", "日本"], {"categories": ["α", "β", "γ"]}),  # noqa: RUF001
    ("uniform_single", ["x", "y", "z"], {"categories": ["only"]}),
    ("uniform_all_null", [None, None, None], {"categories": _UNI}),
    ("uniform_empty", [], {"categories": _UNI}),
    (
        "weighted_populated",
        ["a", "b", "c", "d", "e"],
        {"categories": _UNI, "weights": [1.0, 2.0, 3.0]},
    ),
    ("weighted_equal", ["p", "q", "r", "s"], {"categories": ["X", "Y"], "weights": [1.0, 1.0]}),
    (
        "weighted_zero_band",
        [f"v{i}" for i in range(40)],
        {"categories": _UNI, "weights": [1.0, 0.0, 1.0]},
    ),
    (
        "weighted_skewed",
        [f"v{i}" for i in range(40)],
        {"categories": ["A", "B"], "weights": [0.99, 0.01]},
    ),
    (
        "weighted_null_dup_unicode",
        ["a", None, "a", "café", "日本"],
        {"categories": ["α", "β", "γ"], "weights": [1.0, 2.0, 3.0]},  # noqa: RUF001
    ),
    ("weighted_single", ["x", "y", "z"], {"categories": ["only"], "weights": [1.0]}),
    ("weighted_null", ["a", None, "c", None], {"categories": _UNI, "weights": [3.0, 1.0, 1.0]}),
    ("weighted_all_null", [None, None], {"categories": ["X", "Y"], "weights": [1.0, 2.0]}),
    ("weighted_empty", [], {"categories": ["X", "Y"], "weights": [1.0, 2.0]}),
]


# These tests drive the native shadow/coordinator path directly (run_shadow_and_oracle),
# which REQUIRES the compiled companion; skip when it is absent. Production
# companion-absent behavior -- categorical declines to the pandas oracle -- is covered by
# the run_pipeline tests below (`test_unified_slice_execution_result_byte_identical`), which
# run and pass without the companion.
_NEEDS_COMPANION = pytest.mark.skipif(
    not native_companion_status().ok,
    reason="compiled decoy-engine-native companion unavailable; the native shadow path requires it",
)


@_NEEDS_COMPANION
@pytest.mark.parametrize("case", _CASES, ids=[c[0] for c in _CASES])
def test_coordinator_matches_oracle_byte_identical(tmp_path: Path, case) -> None:
    _label, values, pc = case
    source = pa.table({"c": pa.array(values, type=pa.string())})
    write_read_only_fixture(tmp_path, source, "cat")
    config = build_config(tmp_path, "t", tmp_path / "cat.parquet", [_cat_column(pc)])
    run = run_shadow_and_oracle(config, "t", source, key_provider=_kp())
    assert_every_node_bound(run.plan)
    assert_shadow_matches_oracle(run)  # value + null + order + row-count + SCHEMA (field type)
    assert_route_evidence_matches_plan(run)


# ── Seam proof: full-frame EXECUTES native categorical ──────────────


@_NEEDS_COMPANION
def test_full_frame_executes_native_categorical(tmp_path: Path) -> None:
    source = pa.table({"c": pa.array(["a", "b", None, "d"], type=pa.string())})
    write_read_only_fixture(tmp_path, source, "cat")
    config = build_config(
        tmp_path, "t", tmp_path / "cat.parquet", [_cat_column({"categories": _UNI})]
    )
    run = run_shadow_and_oracle(config, "t", source, key_provider=_kp())
    (evidence,) = run.shadow.route_evidence.values()
    assert evidence.actual_operator == "native_categorical"
    assert evidence.executed is True
    # Positive index-kernel-call evidence, never inferred from success alone.
    assert evidence.compiled_kernel_executed is True


# ── Seam proof: the chunked route admits native-admissible categorical only ──


def _chunked_preflight(tmp_path: Path, column: dict[str, Any], values: list[Any]):
    source = pa.table({"c": pa.array(values)})
    write_read_only_fixture(tmp_path, source, "cat")
    config = build_config(tmp_path, "t", tmp_path / "cat.parquet", [column])
    profile = first_chunk_profile(source, table="t", engine_version=ENGINE_VERSION)
    return plan_native_route(
        config,
        profile,
        table="t",
        engine_version=ENGINE_VERSION,
        first_schema=source.schema,
        registry=get_default_registry(),
        siblings=NO_SOURCES,
    )


# Non-deterministic string categorical is native-admissible since C1b-ii (seeded +
# position-keyed on the chunked fast path), same as the deterministic case.
@_NEEDS_COMPANION
@pytest.mark.parametrize("deterministic", [True, False], ids=["deterministic", "non_deterministic"])
def test_chunked_route_admits_native_admissible_categorical(
    tmp_path: Path, deterministic: bool
) -> None:
    preflight = _chunked_preflight(
        tmp_path, _cat_column({"categories": _UNI}, deterministic=deterministic), ["x", "y", "z"]
    )
    assert preflight.evidence.native_admitted is True
    assert preflight.evidence.reroute_reason is None
    assert preflight.index_kernel is not None


@pytest.mark.parametrize(
    "column",
    [
        _cat_column({"categories": [1, 2, 3]}),
    ],
    ids=["numeric_categories"],
)
def test_chunked_route_declines_non_admissible_categorical(
    tmp_path: Path, column: dict[str, Any]
) -> None:
    preflight = _chunked_preflight(tmp_path, column, ["x", "y", "z"])
    assert preflight.evidence.native_admitted is False
    reason = preflight.evidence.reroute_reason or ""
    assert "fallback_policy_not_native:c" in reason
    assert "categorical_not_native_chunked_route" not in reason


# ── Determinism gate: eligibility query declines, binding admits the positional variant ──


def _compile_plan_for(config: dict, source: pa.Table):
    inputs = capture_physical_plan_inputs(config, {"t": source}, engine_version=ENGINE_VERSION)
    return compile_physical_plan(inputs)


def test_a_written_false_categorical_is_accepted_on_the_native_route_config_query(
    tmp_path: Path,
) -> None:
    """Boundary 1: the config-only native-route eligibility query reads a categorical as keyed
    whatever flag it writes (MASK-VALUE-KEYED S2)."""
    config = build_config(
        tmp_path,
        "t",
        tmp_path / "x.parquet",
        [_cat_column({"categories": _UNI}, deterministic=False)],
    )
    result = native_route_eligibility(config, table="t")
    assert result.accepted, result.rejections


def test_a_written_false_categorical_binds_keyed_on_full_frame_binding(
    tmp_path: Path,
) -> None:
    """Boundary 2: the compiled full-frame binding admits the categorical as the value-keyed
    native operator whatever flag it writes: keyed on `mask_key`, loading the index kernel."""
    source = pa.table({"c": pa.array(["a", "b", "c"], type=pa.string())})
    write_read_only_fixture(tmp_path, source, "x")
    config = build_config(
        tmp_path,
        "t",
        tmp_path / "x.parquet",
        [_cat_column({"categories": _UNI}, deterministic=False)],
    )
    plan = _compile_plan_for(config, source)
    cat_nodes = [n for tbl in plan.tables for n in tbl.nodes if n.strategy == "categorical"]
    assert cat_nodes, "expected a categorical node in the compiled plan"
    for node in cat_nodes:
        binding = node.execution
        assert binding is not None
        assert binding.operator_id == "native_categorical"
        assert isinstance(binding.params, CategoricalParams)
        assert binding.params.prepared.positional is False
        assert binding.categorical_deterministic is True
        assert binding.key_binding == KeyBinding(key_source="mask_key", namespace="ns")
        assert binding.needs_index_kernel is True


def test_missing_namespace_categorical_takes_the_default_scope(tmp_path: Path) -> None:
    """A categorical that names no namespace runs on `mask.categorical` (S2), so the config-only
    query accepts it and the binding carries that scope."""
    source = pa.table({"c": pa.array(["a", "b", "c"], type=pa.string())})
    write_read_only_fixture(tmp_path, source, "x")
    config = build_config(
        tmp_path,
        "t",
        tmp_path / "x.parquet",
        [
            {
                "name": "c",
                "strategy": "categorical",
                "deterministic": True,
                "provider_config": {"categories": _UNI},
            }
        ],
    )
    result = native_route_eligibility(config, table="t")
    assert result.accepted, result.rejections
    plan = _compile_plan_for(config, source)
    (node,) = [n for tbl in plan.tables for n in tbl.nodes if n.strategy == "categorical"]
    assert node.execution is not None
    assert node.execution.key_binding == KeyBinding(
        key_source="mask_key", namespace="mask.categorical"
    )


# ── Runtime dispatch of the position-keyed variant ──────────────────


class _OracleCtx:
    """The strategy context the pandas handler reads for a seeded categorical."""

    job_seed = (0x42).to_bytes(8, "big")
    mask_key = _MASK_KEY
    row_offset = 0


class _ScopedOracleCtx(_OracleCtx):
    """What the dispatcher hands the handler: the `categorical` root of the same mask key."""

    mask_key = strategy_root(_MASK_KEY, "categorical")


@_NEEDS_COMPANION
@pytest.mark.parametrize("offset", [0, 5], ids=["from_zero", "from_five"])
def test_run_operator_draws_a_positional_categorical_by_global_position(offset: int) -> None:
    import pandas as pd

    from decoy_engine.execution._strategies._categorical import CategoricalStrategyHandler
    from decoy_engine.execution.native._index_ext import load_compiled_index_kernel
    from decoy_engine.plan._types import ColumnSeed

    categories = tuple(_UNI)
    binding = ExecutionBinding(
        operator_id="native_categorical",
        operator_reason="test",
        resolved_config=(),
        input_schema=pa.schema([pa.field("c", pa.string())]),
        output_schema=pa.schema([pa.field("c", pa.string())]),
        determinism_family=None,
        determinism_version=1,
        key_binding=KeyBinding(key_source="mask_key", namespace="ns"),
        diagnostic_obligations=(),
        required_prepasses=(),
        batch_estimate=None,
        params=CategoricalParams(PreparedCategorical(categories, None, positional=True), "ns"),
    )
    ctx = SimpleNamespace(mask_key=_MASK_KEY, native_threads=None)
    evidence = OperatorCallEvidence(planned_operator="native_categorical")
    values = ["x"] * 12
    out, _ = run_operator(
        pa.array(values, type=pa.string()),
        binding=binding,
        ctx=ctx,  # type: ignore[arg-type]
        evidence=evidence,
        index_kernel=load_compiled_index_kernel(),
        row_offset=offset,
    )
    seed = ColumnSeed(
        namespace="ns",
        strategy="categorical",
        provider="categorical",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=False,
        provider_config=(("categories", categories),),
        coherent_with=(),
    )
    # The oracle numbers rows from its frame start, so the batch is the tail of a longer frame.
    frame, _ = CategoricalStrategyHandler().run(
        pd.DataFrame({"c": ["x"] * (offset + len(values))}),
        "c",
        seed,
        _ScopedOracleCtx(),  # type: ignore[arg-type]
    )
    assert out.to_pylist() == list(frame["c"])[offset:]
    assert len(set(out.to_pylist())) > 1
    assert (evidence.compiled_kernel_executed, evidence.rows_seen) == (True, 12)


# ── is_deterministic_categorical == ColumnSeed.deterministic ────────
# SYNC guard: the predicate mirrors the seed-envelope determinism computation
# (`plan/_seed_envelope.py`). If a new determinism-affecting key is added there,
# add it to both the predicate and this matrix, or the two silently diverge.


@pytest.mark.parametrize(
    "col_extra, expected",
    [
        ({"deterministic": True}, True),
        ({"deterministic": False}, True),
        ({}, True),
        ({"allow_collisions": True}, True),
        ({"deterministic": True, "allow_collisions": True}, True),
    ],
)
def test_predicate_agrees_with_columnseed_deterministic(
    tmp_path: Path, col_extra: dict, expected: bool
) -> None:
    source = pa.table({"c": pa.array(["a", "b", "c"], type=pa.string())})
    write_read_only_fixture(tmp_path, source, "x")
    col: dict[str, Any] = {
        "name": "c",
        "strategy": "categorical",
        "namespace": "ns",
        "provider_config": {"categories": _UNI},
        **col_extra,
    }
    config = build_config(tmp_path, "t", tmp_path / "x.parquet", [col])
    inputs = capture_physical_plan_inputs(config, {"t": source}, engine_version=ENGINE_VERSION)
    per_table = dict(inputs.plan.seed_envelope.per_table)
    seed = dict(per_table["t"].per_column)["c"]
    assert seed.deterministic == expected
    # The config-only predicate reads the raw column config the query sees. The
    # compiler's config normalization is what feeds the seed envelope, so read
    # the predicate off the same raw column the eligibility query is handed.
    assert is_deterministic_categorical(col) == seed.deterministic


# ── Unified-slice ExecutionResult boundary (flag-off vs flag-on) ────


def _run_both(tmp_path: Path, source: pa.Table, columns: list[dict]):
    path = write_read_only_fixture(tmp_path, source, "fixture")
    config = build_config(tmp_path, "t", path, columns)
    off = run_pipeline(
        config,
        {"t": pq.read_table(path)},
        engine_version=ENGINE_VERSION,
        key_provider=_kp(),
        tuning=RunTuning(unified_slice=False),
    )
    on = run_pipeline(
        config,
        {"t": pq.read_table(path)},
        engine_version=ENGINE_VERSION,
        key_provider=_kp(),
        tuning=RunTuning(unified_slice=True),
    )
    return off, on


# The full rich matrix (`_CASES`) runs end-to-end at the ExecutionResult boundary,
# not just a subset: value + Arrow field type must match the oracle for every
# duplicate/unicode/single/equal/zero-band/skewed/degenerate case here too.
@pytest.mark.parametrize("label, values, pc", _CASES, ids=[c[0] for c in _CASES])
def test_unified_slice_execution_result_byte_identical(
    tmp_path: Path, label: str, values: list, pc: dict
) -> None:
    source = pa.table({"c": pa.array(values, type=pa.string())})
    off, on = _run_both(tmp_path, source, [_cat_column(pc)])
    ot, nt = off.outputs["t"], on.outputs["t"]
    # Value AND field type at the final boundary, plus pandas schema metadata.
    assert ot.schema.field("c").type == nt.schema.field("c").type
    assert ot.column("c").to_pylist() == nt.column("c").to_pylist()
    assert ot.schema.equals(nt.schema, check_metadata=True)
    if native_companion_status().ok:
        # The lane actually ACTIVATED for categorical (not a decline that would
        # pass parity against itself); the node ran native categorical.
        assert QUALITY_METRICS_KEY in on.quality_metrics
        node_ev = on.quality_metrics[QUALITY_METRICS_KEY]["nodes"]
        assert node_ev, "expected D7 node evidence"
        for ev in node_ev.values():
            assert ev["operator"] == "native_categorical"
            assert ev["executed"] is True


@pytest.mark.skipif(
    not native_companion_status().ok, reason="compiled decoy-engine-native companion unavailable"
)
def test_unified_slice_parquet_round_trip(tmp_path: Path) -> None:
    source = pa.table({"c": pa.array(["a", "b", "c", "d", "e", None], type=pa.string())})
    off, on = _run_both(
        tmp_path, source, [_cat_column({"categories": _UNI, "weights": [1.0, 2.0, 3.0]})]
    )
    off_path, on_path = tmp_path / "off.parquet", tmp_path / "on.parquet"
    pq.write_table(off.outputs["t"], off_path)
    pq.write_table(on.outputs["t"], on_path)
    off_back, on_back = pq.read_table(off_path), pq.read_table(on_path)
    assert off_back.schema.equals(on_back.schema, check_metadata=True)
    assert off_back.column("c").to_pylist() == on_back.column("c").to_pylist()


def test_non_string_source_declines_to_oracle(tmp_path: Path) -> None:
    """A non-string categorical SOURCE is outside the native operator's admitted
    resident type, so both arms take the legacy route and agree (no activation)."""
    source = pa.table({"c": pa.array([1, 2, 3], type=pa.int64())})
    off, on = _run_both(tmp_path, source, [_cat_column({"categories": _UNI})])
    ot, nt = off.outputs["t"], on.outputs["t"]
    assert ot.column("c").to_pylist() == nt.column("c").to_pylist()
    assert ot.schema.field("c").type == nt.schema.field("c").type
    assert QUALITY_METRICS_KEY not in on.quality_metrics


@_NEEDS_COMPANION
def test_shadow_difference_is_never_raised_for_admitted_categorical(tmp_path: Path) -> None:
    """A guard that the admitted native categorical path produces a result, not
    a coded `ShadowDifference` (which would signal an admission-predicate gap).
    An admitted native categorical only exists with the companion present; without
    it the production route declines to the oracle (see the run_pipeline tests)."""
    source = pa.table({"c": pa.array(["a", "b", "c"], type=pa.string())})
    write_read_only_fixture(tmp_path, source, "cat")
    config = build_config(
        tmp_path, "t", tmp_path / "cat.parquet", [_cat_column({"categories": _UNI})]
    )
    try:
        run = run_shadow_and_oracle(config, "t", source, key_provider=_kp())
    except ShadowDifference as exc:  # pragma: no cover - regression guard
        pytest.fail(f"admitted categorical raised a ShadowDifference: {exc.code}")
    assert run.shadow.outputs["t"].column("c").to_pylist()
