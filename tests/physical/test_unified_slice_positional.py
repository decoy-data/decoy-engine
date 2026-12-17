"""C5b-iii acceptance, re-recorded for MASK-VALUE-KEYED S2: the categorical and the REUSE Faker
on the unified full-frame route. Both draw by source value now; the position-keyed lanes this
file first pinned (plan section 5 of `2026-10-06-c5b-iii-unified-positional.md`) are unreachable
and go in the S7 structure review, so their position cases, binding predicates and idle evidence
were removed here.

Plan: `docs/plans/2026-10-06-c5b-iii-unified-positional.md` rev 2, section 5. Three rules
run through the file:

- Explicit lane-off oracle. Every reference run passes `unified_slice_enabled=False` and
  asserts the unified lane did not activate; the shadow helper's own oracle runs with the
  lane default (on), so it cannot be the reference for these columns.
- Non-vacuity. The lane run poisons `PandasExecutionAdapter.run`, so a silent decline to
  the oracle cannot pass.
- Distinct keys. Every fixture keys with a secret provider, so `mask_key != job_seed` and a
  swapped key changes the output.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.contracts.value_keyed import default_namespace
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._unified_slice import QUALITY_METRICS_KEY, UnifiedSliceInvariantError
from decoy_engine.execution.native._chunked_evidence import ARROW_PYTHON
from decoy_engine.execution.native._companion_status import native_companion_status
from decoy_engine.execution.native._plan import native_route_eligibility
from decoy_engine.execution.physical._compiler import compile_physical_plan
from decoy_engine.execution.physical._shadow_context import ShadowContext
from decoy_engine.execution.physical._shadow_operators import OperatorCallEvidence
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.instrumentation.timing import StrategyTimingRecord
from tests.native._c5c_i_support import SIGNED, UNSIGNED, type_id, typed_array
from tests.native._chunked_faker_support import POOL_SIZE
from tests.physical.test_unified_slice_faker import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    Case,
    _key_provider,
    lane_run,
)
from tests.physical.test_unified_slice_parity import _assert_full_parity

CATEGORIES = ["alpha", "beta", "gamma", "delta"]
WEIGHTS = [0.55, 0.25, 0.15, 0.05]
CATEGORICAL_OP = "native_categorical"
FAKER_OP = "native_faker_select"
_ALT_SECRET = bytes(reversed(range(32)))


def cat_col(
    name: str = "c",
    *,
    weighted: bool = False,
    namespace: str | None = "ns_cat",
    categories: list[Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """The value-keyed categorical: no `deterministic` flag (a categorical is always keyed)."""
    cfg: dict[str, Any] = {"categories": list(CATEGORIES if categories is None else categories)}
    if weighted:
        cfg["weights"] = list(WEIGHTS)
    col: dict[str, Any] = {"name": name, "strategy": "categorical", "provider_config": cfg}
    if namespace is not None:
        col["namespace"] = namespace
    col.update(extra)
    return col


def keyed_faker(
    name: str = "c",
    *,
    namespace: str | None = "ns_faker",
    provider: str = "person_first_name",
    pool_size: int | None = POOL_SIZE,
    **extra: Any,
) -> dict[str, Any]:
    """The value-keyed REUSE Faker (the default of a masking faker), explicit `pool_size`."""
    col: dict[str, Any] = {"name": name, "strategy": "faker", "provider": provider}
    if pool_size is not None:
        col["pool_size"] = pool_size
    if namespace is not None:
        col["namespace"] = namespace
    col.update(extra)
    return col


# (id, column builder, operator id)
VARIANTS: list[tuple[str, Callable[[], dict[str, Any]], str]] = [
    ("cat_uniform", lambda: cat_col(), CATEGORICAL_OP),
    ("cat_weighted", lambda: cat_col(weighted=True), CATEGORICAL_OP),
    ("cat_no_ns", lambda: cat_col(namespace=None), CATEGORICAL_OP),
    ("faker_ns", lambda: keyed_faker(), FAKER_OP),
    ("faker_no_ns", lambda: keyed_faker(namespace=None), FAKER_OP),
    # A blank namespace is refused at plan compile (test_profile_bound_namespace.py), so it is not
    # an admitted shape here.
]
VARIANT_PARAMS = [pytest.param(build, op, id=vid) for vid, build, op in VARIANTS]


def str_source(
    n: int, *, mod: int = 5, null_at: Callable[[int], bool] | None = None, name: str = "c"
) -> pa.Table:
    values = [None if null_at is not None and null_at(i) else f"src_{i % mod}" for i in range(n)]
    return pa.table({name: pa.array(values, type=pa.string())})


@contextmanager
def lane_batch_rows(rows: int) -> Iterator[None]:
    """The unified lane builds its coordinator context with the default batch size; this
    narrows it so a small table spans several batches."""
    original = ShadowContext.from_key_provider.__func__  # type: ignore[attr-defined]

    def narrowed(cls: type[ShadowContext], **kwargs: Any) -> ShadowContext:
        kwargs["batch_size_rows"] = rows
        return original(cls, **kwargs)  # type: ignore[no-any-return]

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(ShadowContext, "from_key_provider", classmethod(narrowed))
        yield


def parity(case: Case, *, batch: int | None = None, **kwargs: Any) -> dict[str, Any]:
    """Lane-on (oracle poisoned, optional narrowed batch) equals an explicit lane-off run."""
    off = case.run(lane=False, **kwargs)
    assert QUALITY_METRICS_KEY not in off.quality_metrics
    if batch is None:
        on = lane_run(case, **kwargs)
    else:
        with lane_batch_rows(batch):
            on = lane_run(case, **kwargs)
    return _assert_full_parity(off, on)


def node_evidence(leaf: dict[str, Any], operator: str) -> dict[str, Any]:
    found = [e for e in leaf["nodes"].values() if e["operator"] == operator]
    assert len(found) == 1, leaf["nodes"]
    return found[0]


# ---------------------------------------------------------------------------
# 1. Unified parity against an explicit lane-off oracle.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
@pytest.mark.parametrize("build, operator", VARIANT_PARAMS)
def test_1_multi_batch_ragged_final_batch_with_boundary_nulls(
    tmp_path: Path, build: Callable[[], dict[str, Any]], operator: str
) -> None:
    batch = 7
    # Nulls just before, at and across each batch boundary: a later non-null row must keep
    # its physical ordinal, because a null consumes one.
    source = str_source(40, null_at=lambda i: i % batch in (batch - 1, 0))
    leaf = parity(Case(tmp_path, source, [build()]), batch=batch)
    evidence = node_evidence(leaf, operator)
    assert evidence["executed"] is True
    assert evidence["compiled_kernel_executed"] is True
    assert evidence["calls"] == 6  # 5 full batches + a ragged final one


@NEEDS_COMPANION
@pytest.mark.parametrize("build, operator", VARIANT_PARAMS)
def test_1_default_batch_single_pass(
    tmp_path: Path, build: Callable[[], dict[str, Any]], operator: str
) -> None:
    source = str_source(300, mod=11, null_at=lambda i: i % 9 == 0)
    leaf = parity(Case(tmp_path, source, [build()]))
    assert node_evidence(leaf, operator)["calls"] == 1


_SHAPES: dict[str, Callable[[], pa.Table]] = {
    "all_null": lambda: pa.table({"c": pa.array([None] * 12, type=pa.string())}),
    "single_row": lambda: str_source(1),
    "zero_rows": lambda: pa.table({"c": pa.array([], type=pa.string())}),
}


@NEEDS_COMPANION
@pytest.mark.parametrize("shape", sorted(_SHAPES))
@pytest.mark.parametrize("build, operator", VARIANT_PARAMS)
def test_1_degenerate_shapes(
    tmp_path: Path, build: Callable[[], dict[str, Any]], operator: str, shape: str
) -> None:
    leaf = parity(Case(tmp_path, _SHAPES[shape](), [build()]), batch=4)
    assert node_evidence(leaf, operator)["executed"] is True


@NEEDS_COMPANION
@pytest.mark.parametrize("build, operator", VARIANT_PARAMS)
def test_1_a_second_column_beside_the_variant(
    tmp_path: Path, build: Callable[[], dict[str, Any]], operator: str
) -> None:
    source = pa.table(
        {
            "c": pa.array([f"src_{i % 6}" for i in range(33)], type=pa.string()),
            "p": pa.array([f"keep_{i}" for i in range(33)], type=pa.string()),
        }
    )
    parity(Case(tmp_path, source, [build(), {"name": "p", "strategy": "passthrough"}]), batch=10)


# ---------------------------------------------------------------------------
# 2. Batch offset correctness.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
@pytest.mark.parametrize("build, operator", VARIANT_PARAMS)
@pytest.mark.parametrize("batch", [1, 2, 7, 13, 29])
def test_2_one_source_value_draws_one_output_whatever_the_batch(
    tmp_path: Path, build: Callable[[], dict[str, Any]], operator: str, batch: int
) -> None:
    # Every row holds the same source value: a value-keyed draw gives one output for all of them,
    # however the rows are batched (the position-keyed draw it replaced varied with the row).
    source = pa.table({"c": pa.array(["same"] * 29, type=pa.string())})
    case = Case(tmp_path, source, [build()])
    parity(case, batch=batch)
    with lane_batch_rows(batch):
        split = lane_run(case).outputs["t"].column("c").to_pylist()
    whole = lane_run(case).outputs["t"].column("c").to_pylist()
    assert split == whole
    assert len(set(whole)) == 1


# ---------------------------------------------------------------------------
# 3. Keys: distinct mask_key and job_seed.
# ---------------------------------------------------------------------------


def _ctx_for(case: Case) -> ShadowContext:
    inputs = capture_physical_plan_inputs(case.config, {"t": case.source}, engine_version="k")
    return ShadowContext.from_key_provider(plan=inputs.plan, key_provider=_key_provider())


def test_3_the_fixture_keys_are_distinct(tmp_path: Path) -> None:
    ctx = _ctx_for(Case(tmp_path, str_source(5), [keyed_faker()]))
    assert ctx.mask_key != ctx.job_seed


@NEEDS_COMPANION
def test_3_keyed_faker_keys_on_mask_key_not_job_seed(tmp_path: Path) -> None:
    source = str_source(90, mod=9, null_at=lambda i: i % 10 == 3)
    case = Case(tmp_path, source, [keyed_faker()])
    base = lane_run(case).outputs["t"].column("c").to_pylist()
    # The secret feeds mask_key: the draw moves with it.
    assert lane_run(case, secret=_ALT_SECRET).outputs["t"].column("c").to_pylist() != base
    # The job seed does not feed a value-keyed draw.
    (tmp_path / "s2").mkdir()
    other = Case(tmp_path / "s2", source, [keyed_faker()], seed=777)
    assert lane_run(other).outputs["t"].column("c").to_pylist() == base


@NEEDS_COMPANION
def test_3_keyed_categorical_keys_on_mask_key_not_job_seed(tmp_path: Path) -> None:
    source = str_source(120, mod=7, null_at=lambda i: i % 13 == 4)
    case = Case(tmp_path, source, [cat_col()])
    base = lane_run(case).outputs["t"].column("c").to_pylist()
    # The secret feeds mask_key: the draw moves with it.
    assert lane_run(case, secret=_ALT_SECRET).outputs["t"].column("c").to_pylist() != base
    # The job seed does not feed a categorical draw.
    (tmp_path / "s2").mkdir()
    other = Case(tmp_path / "s2", source, [cat_col()], seed=777)
    assert lane_run(other).outputs["t"].column("c").to_pylist() == base


# ---------------------------------------------------------------------------
# 5. Zero-row evidence.
# ---------------------------------------------------------------------------


def _unit_node(strategy: str, operator: str, params: Any = None) -> Any:
    return SimpleNamespace(
        node_id="n",
        strategy=strategy,
        columns=("c",),
        table="t",
        execution=SimpleNamespace(operator_id=operator, params=params),
    )


def _assemble_one(
    strategy: str, operator: str, evidence: OperatorCallEvidence, params: Any = None
) -> dict[str, Any]:
    from decoy_engine.execution._unified_slice_evidence import assemble_node_evidence

    record = StrategyTimingRecord(
        strategy_type=strategy, column="c", elapsed_ms=1.0, peak_memory_delta_kb=0
    )
    node = _unit_node(strategy, operator, params)
    return assemble_node_evidence([node], {"n": evidence}, [record])["n"]


def _recorded(operator: str, *, compiled: bool, rows: int | None) -> OperatorCallEvidence:
    # `rows_seen` stays at its default when `rows` is None (a hand-built record).
    evidence = OperatorCallEvidence(
        planned_operator=operator,
        actual_operator=operator,
        executed=True,
        compiled_kernel_executed=compiled,
        batches_run=1,
    )
    if rows is not None:
        evidence.rows_seen = rows
    return evidence


def _faker_params(*, positional: bool) -> Any:
    from decoy_engine.execution.native._operator_params import FakerParams

    return FakerParams("ns_faker", positional=positional)


def test_5_a_zero_row_faker_node_without_kernel_evidence_is_accepted() -> None:
    evidence = _recorded(FAKER_OP, compiled=False, rows=0)
    out = _assemble_one("faker", FAKER_OP, evidence, _faker_params(positional=True))
    assert out["compiled_kernel_executed"] is False
    assert out["executed_backend"] == ARROW_PYTHON


@pytest.mark.parametrize("rows", [1, 5, None], ids=["one_row", "five_rows", "unrecorded"])
def test_5_a_non_empty_faker_node_without_kernel_evidence_still_raises(rows: int | None) -> None:
    evidence = _recorded(FAKER_OP, compiled=False, rows=rows)
    with pytest.raises(UnifiedSliceInvariantError):
        _assemble_one("faker", FAKER_OP, evidence, _faker_params(positional=True))


@pytest.mark.parametrize("params", [None, "deterministic"], ids=["unbound", "deterministic"])
def test_5_a_zero_row_exemption_is_only_for_the_positional_faker(params: str | None) -> None:
    bound = _faker_params(positional=False) if params else None
    evidence = _recorded(FAKER_OP, compiled=False, rows=0)
    with pytest.raises(UnifiedSliceInvariantError):
        _assemble_one("faker", FAKER_OP, evidence, bound)


@NEEDS_COMPANION
def test_5_rows_seen_sums_across_the_batches_of_one_node(tmp_path: Path) -> None:
    from decoy_engine.execution.native._index_ext import load_compiled_index_kernel
    from decoy_engine.execution.physical._shadow_operators import run_operator

    case = Case(tmp_path, str_source(7), [cat_col()])
    (node,) = [n for t in compile_physical_plan(_inputs(case)).tables for n in t.nodes]
    binding = node.execution
    assert binding is not None
    ctx = _ctx_for(case)
    kernel = load_compiled_index_kernel()
    evidence = OperatorCallEvidence(planned_operator=binding.operator_id)
    whole = str_source(7).column("c").combine_chunks()
    parts: list[Any] = []
    for start, stop in ((0, 3), (3, 7)):
        out, _ = run_operator(
            whole.slice(start, stop - start),
            binding=binding,
            ctx=ctx,
            evidence=evidence,
            index_kernel=kernel,
            row_offset=start,
        )
        parts.extend(out.to_pylist())
    assert (evidence.rows_seen, evidence.batches_run) == (7, 2)
    one_pass = OperatorCallEvidence(planned_operator=binding.operator_id)
    out, _ = run_operator(
        whole, binding=binding, ctx=ctx, evidence=one_pass, index_kernel=kernel, row_offset=0
    )
    assert parts == out.to_pylist()


# Evidence of the deterministic operators on a zero-row table, recorded on engine main
# 3e8d259e before this change. The value is the node entry minus its operator name.
_DETERMINISTIC_ZERO_ROW: dict[str, tuple[Callable[[], dict[str, Any]], dict[str, Any]]] = {
    "det_faker": (
        lambda: keyed_faker(),
        {
            "table": "t",
            "columns": ["c"],
            "strategy": "faker",
            "executed": True,
            "compiled_kernel_executed": True,
            "planned_backend": "rust_pool_select",
            "executed_backend": "rust_pool_select",
            "calls": 1,
        },
    ),
    "det_categorical": (
        lambda: cat_col(),
        {
            "table": "t",
            "columns": ["c"],
            "strategy": "categorical",
            "executed": True,
            "compiled_kernel_executed": True,
            "planned_backend": "rust_companion",
            "executed_backend": "rust_companion",
            "calls": 1,
        },
    ),
    "hash": (
        lambda: {"name": "c", "strategy": "hash", "namespace": "ns_h"},
        {
            "table": "t",
            "columns": ["c"],
            "strategy": "hash",
            "executed": True,
            "compiled_kernel_executed": True,
            "planned_backend": "rust_companion",
            "executed_backend": "rust_companion",
            "calls": 1,
        },
    ),
}


@NEEDS_COMPANION
@pytest.mark.parametrize("name", sorted(_DETERMINISTIC_ZERO_ROW))
def test_5_deterministic_zero_row_evidence_is_unchanged(tmp_path: Path, name: str) -> None:
    build, expected = _DETERMINISTIC_ZERO_ROW[name]
    source = pa.table({"c": pa.array([], type=pa.string())})
    on = lane_run(Case(tmp_path, source, [build()]))
    (entry,) = on.quality_metrics[QUALITY_METRICS_KEY]["nodes"].values()
    assert {k: v for k, v in entry.items() if k != "operator"} == expected


# ---------------------------------------------------------------------------
# 6. Declines unchanged, with the same output as the lane-off run.
# ---------------------------------------------------------------------------


def _when(config: dict[str, Any]) -> None:
    config["tables"][0]["columns"][0]["when"] = "c == 'src_1'"


def _typed(typ: pa.DataType) -> pa.Table:
    if pa.types.is_integer(typ):
        return pa.table({"c": pa.array(list(range(30)), type=typ)})
    return pa.table({"c": pa.array([f"s{i % 5}" for i in range(30)], type=typ)})


def _timestamps() -> pa.Table:
    return pa.table({"c": pa.array(list(range(30)), type=pa.timestamp("us"))})


_DECLINES: dict[str, tuple[pa.Table, list[dict[str, Any]], Callable[..., None] | None]] = {
    "faker_provider_outside_allowlist": (
        str_source(30),
        [keyed_faker(provider="person_dob")],
        None,
    ),
    "faker_unique": (str_source(30), [keyed_faker(cardinality_mode="unique")], None),
    # `faker_when` / `cat_when` moved out of the decline set in C8-iii-d-2: a string-reference
    # `when:` now runs natively (see tests/physical/test_c8_iii_d2_unified_positional_when.py).
    "faker_vault": (str_source(30), [keyed_faker(vault=True)], None),
    "faker_timestamp_source": (_timestamps(), [keyed_faker()], None),
    "cat_from_profile": (
        str_source(30),
        [
            {
                "name": "c",
                "strategy": "categorical",
                "namespace": "n",
                "provider_config": {"from_profile": True},
            }
        ],
        None,
    ),
    "cat_numeric_categories": (str_source(30), [cat_col(categories=[1, 2, 3])], None),
    "cat_vault": (str_source(30), [cat_col(vault=True)], None),
    "cat_int_source": (_typed(pa.int64()), [cat_col()], None),
    "det_faker_provider_outside_allowlist": (
        str_source(30),
        [keyed_faker(provider="person_dob")],
        None,
    ),
    "det_categorical_numeric_categories": (
        str_source(30),
        [cat_col(categories=[1, 2, 3])],
        None,
    ),
}


@NEEDS_COMPANION
@pytest.mark.parametrize(
    "column",
    [keyed_faker(), cat_col()],
    ids=["faker_large_string_source", "cat_large_string_source"],
)
def test_6_large_string_source_runs_the_lane_and_equals_the_oracle(
    tmp_path: Path, column: dict[str, Any]
) -> None:
    # LARGE-STRING-CAST S3a: the targeted column is narrowed to string before admission.
    leaf = parity(Case(tmp_path, _typed(pa.large_string()), [column]))
    assert leaf["nodes"]


@pytest.mark.parametrize("name", sorted(_DECLINES))
def test_6_declines_to_the_oracle_unchanged(tmp_path: Path, name: str) -> None:
    source, columns, mutate = _DECLINES[name]
    case = Case(tmp_path, source, columns, mutate=mutate)
    try:
        off = case.run(lane=False)
    except Exception as exc:  # a config the oracle rejects must be rejected identically
        with pytest.raises(type(exc)) as info:
            case.run(lane=True)
        assert str(info.value) == str(exc)
        return
    on = case.run(lane=True)
    assert QUALITY_METRICS_KEY not in on.quality_metrics
    assert on.outputs["t"].equals(off.outputs["t"], check_metadata=True)
    assert tuple(on.warnings) == tuple(off.warnings)


def _fk_config(
    tmp_path: Path, parent_columns: list[dict[str, Any]], child_columns: list[dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    parent = pa.table(
        {
            "id": pa.array(["p1", "p2", "p3"], type=pa.string()),
            "c": pa.array(["alice", "bob", "carol"], type=pa.string()),
        }
    )
    child = pa.table(
        {
            "pid": pa.array(["p1", "p2", "p1"], type=pa.string()),
            "c": pa.array(["dave", "erin", "frank"], type=pa.string()),
        }
    )
    pq.write_table(parent, tmp_path / "parent.parquet")
    pq.write_table(child, tmp_path / "child.parquet")
    names = ("parent", "child")
    raw = {
        "version": 2,
        "global_settings": {"seed": 5},
        "sources": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.parquet")}
            for n in names
        },
        "targets": {
            n: {"type": "file", "format": "parquet", "path": str(tmp_path / f"{n}.out.parquet")}
            for n in names
        },
        "tables": [
            {
                "name": "parent",
                "columns": [{"name": "id", "strategy": "passthrough"}, *parent_columns],
            },
            {
                "name": "child",
                "columns": [{"name": "pid", "strategy": "passthrough"}, *child_columns],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["pid"]}],
                "orphan_policy": "preserve",
                "namespace": "fk_ns",
            }
        ],
    }
    return PipelineConfig.model_validate(raw).model_dump(), {"parent": parent, "child": child}


@pytest.mark.parametrize("variant", ["faker", "categorical"])
def test_6_an_fk_participating_table_declines(tmp_path: Path, variant: str) -> None:
    make = keyed_faker if variant == "faker" else cat_col
    config, sources = _fk_config(tmp_path, [make("c")], [make("c")])
    off = run_pipeline(
        config,
        sources,
        engine_version=ENGINE_VERSION,
        key_provider=_key_provider(),
        unified_slice_enabled=False,
    )
    on = run_pipeline(
        config,
        sources,
        engine_version=ENGINE_VERSION,
        key_provider=_key_provider(),
        unified_slice_enabled=True,
    )
    assert QUALITY_METRICS_KEY not in on.quality_metrics
    for table in ("parent", "child"):
        assert on.outputs[table].equals(off.outputs[table], check_metadata=True)


# Corpus for the verdict snapshot: the same columns, asked three questions that the unified
# binding must not change: the config-only eligibility query, the chunked compatibility veto
# and the chunked route's native admission.
_VERDICT_CORPUS: dict[str, Callable[[], list[dict[str, Any]]]] = {
    "cat": lambda: [cat_col()],
    "cat_weighted": lambda: [cat_col(weighted=True)],
    "cat_no_namespace": lambda: [cat_col(namespace=None)],
    "cat_numeric": lambda: [cat_col(categories=[1, 2])],
    "faker": lambda: [keyed_faker()],
    "faker_no_ns": lambda: [keyed_faker(namespace=None)],
    "faker_no_pool": lambda: [keyed_faker(pool_size=None)],
    "faker_provider_outside": lambda: [keyed_faker(provider="person_dob")],
}

# (eligible, eligibility rejections, chunked veto code, chunked native admitted, chunked reroute
# reason). Re-recorded for MASK-VALUE-KEYED S2: a categorical and a masking faker are always
# value-keyed, so the position-keyed rows (no flag, no namespace, `deterministic: false`) now
# take the keyed rows' verdicts.
_VERDICTS: dict[str, tuple[bool, tuple[str, ...], str | None, bool, str | None]] = {
    "cat": (True, (), None, True, None),
    "cat_weighted": (True, (), None, True, None),
    "cat_no_namespace": (True, (), None, True, None),
    "cat_numeric": (
        False,
        ("categorical_categories_not_all_string:c",),
        None,
        False,
        "fallback_policy_not_native:c:python_only",
    ),
    "faker": (False, ("no_native_kernel:c:faker",), None, True, None),
    "faker_no_ns": (False, ("no_native_kernel:c:faker",), None, True, None),
    "faker_no_pool": (False, ("no_native_kernel:c:faker",), None, True, None),
    "faker_provider_outside": (
        False,
        ("no_native_kernel:c:faker",),
        None,
        False,
        "faker_provider_not_native:c:person_dob",
    ),
}


def _verdict(tmp_path: Path, columns: list[dict[str, Any]]) -> tuple[Any, ...]:
    from decoy_engine.execution._chunked import check_chunked_compatibility
    from decoy_engine.execution._chunked_profile import first_chunk_profile
    from decoy_engine.execution.native._dispatch import plan_native_route
    from decoy_engine.plan._errors import PlanCompileError
    from decoy_engine.providers_v2 import get_default_registry

    source = str_source(6)
    path = tmp_path / "x.parquet"
    pq.write_table(source, path)
    raw = {
        "version": 2,
        "global_settings": {"seed": 5},
        "sources": {"t": {"type": "file", "format": "parquet", "path": str(path)}},
        "targets": {
            "t": {"type": "file", "format": "parquet", "path": str(tmp_path / "o.parquet")}
        },
        "tables": [{"name": "t", "columns": columns}],
    }
    config = PipelineConfig.model_validate(raw).model_dump()
    eligibility = native_route_eligibility(config, table="t")
    registry = get_default_registry()
    try:
        check_chunked_compatibility(config, table="t", registry=registry)
        veto = None
    except PlanCompileError as exc:
        veto = exc.code
    try:
        preflight = plan_native_route(
            config,
            first_chunk_profile(source, table="t", engine_version="v"),
            table="t",
            engine_version="v",
            first_schema=source.schema,
            registry=registry,
            siblings=NO_SOURCES,
        )
    except PlanCompileError as exc:
        # The plan compiler refuses a config that omits a required setting before any route is
        # chosen, so the route evidence is the refusal.
        return (eligibility.accepted, tuple(eligibility.rejections), veto, False, exc.code)
    return (
        eligibility.accepted,
        tuple(eligibility.rejections),
        veto,
        preflight.evidence.native_admitted,
        preflight.evidence.reroute_reason,
    )


@pytest.mark.parametrize("name", sorted(_VERDICT_CORPUS))
def test_6_route_verdicts_for_the_keyed_rules(tmp_path: Path, name: str) -> None:
    got = _verdict(tmp_path, _VERDICT_CORPUS[name]())
    want = _VERDICTS[name]
    assert got[:3] == want[:3]
    if native_companion_status().ok or not want[3]:
        assert got[3:] == want[3:]
    else:
        # Without the compiled companion an admitted column reroutes for that reason alone.
        assert got[3] is False
        assert "unavailable" in (got[4] or "")


# ---------------------------------------------------------------------------
# 7. Default-on lane.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
@pytest.mark.parametrize("build, operator", VARIANT_PARAMS)
def test_8_default_flags_take_the_unified_lane(
    tmp_path: Path, build: Callable[[], dict[str, Any]], operator: str
) -> None:
    source = str_source(120, mod=8, null_at=lambda i: i % 7 == 2)
    case = Case(tmp_path, source, [build()])
    forced = case.run(lane=False)
    # No `unified_slice_enabled` argument: the shipped default.
    default = run_pipeline(
        case.config,
        {"t": case.source},
        engine_version=ENGINE_VERSION,
        key_provider=_key_provider(),
    )
    leaf = default.quality_metrics[QUALITY_METRICS_KEY]
    assert node_evidence(leaf, operator)["compiled_kernel_executed"] is True
    assert default.outputs["t"].equals(forced.outputs["t"], check_metadata=True)


# ---------------------------------------------------------------------------
# 8. Binding of the value-keyed variants.
# ---------------------------------------------------------------------------


def _inputs(case: Case) -> Any:
    return capture_physical_plan_inputs(
        case.config, {"t": case.source}, engine_version=ENGINE_VERSION
    )


def test_8_the_fk_exclusion_holds_for_a_faker_on_the_multi_table_binding_path(
    tmp_path: Path,
) -> None:
    """The shadow compiler binds every table of a multi-table job, without production's
    single-table admission in front of it. A faker in an FK participating table stays unbound."""
    config, sources = _fk_config(tmp_path, [keyed_faker("c")], [keyed_faker("c")])
    plan = compile_physical_plan(
        capture_physical_plan_inputs(config, sources, engine_version=ENGINE_VERSION)
    )
    nodes = [n for t in plan.tables for n in t.nodes if n.strategy == "faker"]
    assert len(nodes) == 2
    assert all(n.execution is None for n in nodes)


def test_8_a_categorical_in_an_fk_table_binds_keyed_on_the_value(tmp_path: Path) -> None:
    """A categorical draws by source value, so the table around it does not change the draw: it
    binds in an FK participating table (the position-keyed lane could not, a row ordinal being
    table-dependent). Production still declines the table, see `test_6_an_fk_participating...`."""
    config, sources = _fk_config(tmp_path, [cat_col("c")], [cat_col("c")])
    plan = compile_physical_plan(
        capture_physical_plan_inputs(config, sources, engine_version=ENGINE_VERSION)
    )
    nodes = [n for t in plan.tables for n in t.nodes if n.strategy == "categorical"]
    assert len(nodes) == 2
    for node in nodes:
        assert node.execution is not None
        assert node.execution.key_binding is not None
        assert node.execution.key_binding.key_source == "mask_key"


@pytest.mark.parametrize("variant", ["faker", "categorical"])
def test_8_a_string_reference_when_binds_on_the_binding_path(tmp_path: Path, variant: str) -> None:
    # C8-iii-d-2: `when:` no longer blocks binding; `_when` uses the string self-reference
    # `c == 'src_1'`, which `when_native_rejection` admits, so the node binds and carries it.
    make = keyed_faker if variant == "faker" else cat_col
    case = Case(tmp_path, str_source(10), [make()], mutate=_when)
    plan = compile_physical_plan(_inputs(case))
    strategy = "faker" if variant == "faker" else "categorical"
    nodes = [n for t in plan.tables for n in t.nodes if n.strategy == strategy]
    assert nodes and all(n.execution is not None for n in nodes)
    assert all(n.execution.when_expression == "c == 'src_1'" for n in nodes)


@pytest.mark.parametrize("variant", ["faker", "categorical"])
def test_8_an_admitted_node_binds_with_the_keyed_parameters(tmp_path: Path, variant: str) -> None:
    from decoy_engine.execution.native._operator_params import CategoricalParams, FakerParams

    column = keyed_faker(namespace=None) if variant == "faker" else cat_col(namespace=None)
    plan = compile_physical_plan(_inputs(Case(tmp_path, str_source(10), [column])))
    (node,) = [n for t in plan.tables for n in t.nodes]
    binding = node.execution
    assert binding is not None
    assert binding.key_binding is not None
    assert binding.key_binding.key_source == "mask_key"
    assert binding.determinism_family == "source_keyed_hmac"
    assert binding.needs_index_kernel is True
    if variant == "faker":
        scope = default_namespace(
            "t", {"name": "c", "provider": "person_first_name", "pool_size": POOL_SIZE}
        )
        assert isinstance(binding.params, FakerParams)
        assert binding.params.positional is False
        assert binding.params.namespace == scope
        assert binding.key_binding.namespace == scope
        assert binding.pool_binding is not None
    else:
        assert isinstance(binding.params, CategoricalParams)
        assert binding.params.prepared.positional is False
        assert binding.params.namespace == "mask.categorical"
        assert binding.key_binding.namespace == "mask.categorical"


# ---------------------------------------------------------------------------
# 9. Numeric sources under the keyed Faker (moved from the retired
#    test_c5c_i_unified_positional.py, which pinned the removed position lane).
# ---------------------------------------------------------------------------


def _one_col(array: pa.Array, *, meta: dict[bytes, bytes] | None = None) -> pa.Table:
    table = pa.table({"c": array})
    return table.replace_schema_metadata(meta) if meta is not None else table


@NEEDS_COMPANION
@pytest.mark.parametrize("typ", [*SIGNED, *UNSIGNED, pa.bool_()], ids=type_id)
def test_9_keyed_faker_over_bool_int_uint_admits(tmp_path: Path, typ: pa.DataType) -> None:
    # The keyed variant draws from the source value, so the unified route admits bool, int and
    # uint (the round-trip gate having proved the pandas conversion is value-identical).
    case = Case(tmp_path, _one_col(typed_array(typ, nulls=False)), [keyed_faker()])
    leaf = parity(case, batch=5)
    assert node_evidence(leaf, FAKER_OP)["compiled_kernel_executed"] is True


@NEEDS_COMPANION
@pytest.mark.parametrize(
    "pandas_dtype, typ", [("Int64", pa.int64()), ("UInt64", pa.uint64())], ids=["Int64", "UInt64"]
)
def test_9_keyed_faker_over_nullable_integer_admits(
    tmp_path: Path, pandas_dtype: str, typ: pa.DataType
) -> None:
    # A pandas nullable Int64/UInt64 round-trips exactly, so the unified route admits it even
    # though the conservative chunked allowlist declines the same column.
    series = pd.Series(pd.array([1, None, 3, 4, None, 6, 7, 8, 9], dtype=pandas_dtype))
    meta = dict(
        pa.Table.from_pandas(pd.DataFrame({"c": series}), preserve_index=False).schema.metadata
    )
    case = Case(tmp_path, _one_col(pa.array(series, type=typ), meta=meta), [keyed_faker()])
    parity(case, batch=4)


@NEEDS_COMPANION
@pytest.mark.parametrize("shape", ["all_null", "empty"])
def test_9_keyed_degenerate_output_pins_to_string(tmp_path: Path, shape: str) -> None:
    array = pa.nulls(9, pa.int64()) if shape == "all_null" else pa.array([], pa.int64())
    case = Case(tmp_path, _one_col(array), [keyed_faker()])
    off = case.run(lane=False)
    on = case.run(lane=True)
    assert on.outputs["t"].column("c").type == pa.string()
    assert on.outputs["t"].equals(off.outputs["t"], check_metadata=True)


@pytest.mark.parametrize("typ", [pa.float64(), pa.float32()], ids=type_id)
def test_9_keyed_faker_over_float_declines_with_the_oracle_output(
    tmp_path: Path, typ: pa.DataType
) -> None:
    # Float is not a keyed target family (`_canonicalize_source` hard-errors on float).
    case = Case(tmp_path, _one_col(typed_array(typ, nulls=False)), [keyed_faker()])
    try:
        off = case.run(lane=False)
    except Exception as exc:  # a config the oracle rejects must be rejected identically
        with pytest.raises(type(exc)) as info:
            case.run(lane=True)
        assert str(info.value) == str(exc)
        return
    on = case.run(lane=True)
    assert QUALITY_METRICS_KEY not in on.quality_metrics
    assert on.outputs["t"].equals(off.outputs["t"], check_metadata=True)
