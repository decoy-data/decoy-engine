"""S-slate acceptance: native deterministic bucket_perturb.

Byte-identity (value AND Arrow FIELD TYPE) vs the pandas oracle is the merge
gate, proven at two boundaries: the shadow coordinator's assembled output
(`run_shadow_and_oracle` + `assert_shadow_matches_oracle`, which hard-compares
`schema.field(...).type`) and the production unified-slice `ExecutionResult`
(flag-off vs flag-on). The seam is proven both ways: the FULL-FRAME route
EXECUTES native bucket_perturb (positive route/kernel evidence), and the CHUNKED
route DECLINES it to the oracle (v1 scope). Admission declines are asserted
positively (no-date_format, non-string, missing-namespace, unsupported-bucket).

The native-shadow-path tests require the compiled companion (the `derive_index_
batch` kernel) and skip without it, exactly like the categorical suite; the
production companion-absent behavior (bucket_perturb declines to the pandas
oracle) is covered by the `run_pipeline` tests, which run without the companion.

Empty-input note: bucket_perturb passes its source object series through for
null/parse-fail rows, so its EMPTY oracle output is Arrow `null`, not the
`float64` every fresh-column tokenizing operator produces. The coordinator's
`_assemble_column` emits that `null` (its own `_NULL_ON_EMPTY_STRATEGIES`
branch), and the unified-slice finalizer preserves it (a zero-row overlay uses
`to_pandas()`, carrying the masked dtype, instead of `to_pylist()` which pandas
would infer as `float64`). Empty is therefore in the full type-asserting matrix
at BOTH boundaries -- flag-off (legacy pandas) and flag-on agree `null == null`.

Timezone note: a `date_format` with a `%z`/`%Z` directive DECLINES to the oracle
(`bucket_perturb_timezone_directive`) -- the oracle drops tz via `.date()` before
strftime while the kernel keeps tz-aware Timestamps, a divergence outside the
proven envelope.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.determinism import derive
from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import _unified_slice_admission as admission
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._chunked_profile import first_chunk_profile
from decoy_engine.execution._strategies._bucket_perturb import BucketPerturbStrategyHandler
from decoy_engine.execution._unified_slice import QUALITY_METRICS_KEY
from decoy_engine.execution.native._bucket_perturb_ext import native_bucket_perturb
from decoy_engine.execution.native._companion_status import native_companion_status
from decoy_engine.execution.native._date_shift_ext import partition_of_source
from decoy_engine.execution.native._dispatch import plan_native_route
from decoy_engine.execution.native._index_ext import load_compiled_index_kernel
from decoy_engine.execution.native._operator_params import BucketPerturbParams
from decoy_engine.execution.native._plan import native_route_eligibility
from decoy_engine.execution.physical._compiler import compile_physical_plan
from decoy_engine.execution.physical._plan import ExecutionBinding, KeyBinding, PhysicalTable
from decoy_engine.execution.physical._shadow_context import ShadowContext
from decoy_engine.execution.physical._shadow_coordinator import ShadowCoordinator
from decoy_engine.execution.physical._shadow_operators import OperatorCallEvidence, run_operator
from decoy_engine.execution.physical._shadow_snapshot import capture_shadow_snapshot
from decoy_engine.execution.physical._snapshot import capture_physical_plan_inputs
from decoy_engine.generation.pool._canonicalize import _canonicalize_source
from decoy_engine.keyprovider import SecretKeyProvider
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.transforms.bucket_perturb import apply_bucket_perturb
from decoy_engine.transforms.date_preserve import DateRangeError
from tests._date_domain import domain_for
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
_BUCKETS = ("week", "month", "quarter")
_FMT = "%Y-%m-%d"


def _kp() -> SecretKeyProvider:
    return SecretKeyProvider(secret=_MASK_KEY, key_version="v1")


def _bp_column(
    pc: dict[str, Any] | None = None,
    *,
    bucket: str = "month",
    date_format: str | None = _FMT,
    namespace: str | None = "ns",
) -> dict:
    provider_config: dict[str, Any] = dict(pc) if pc is not None else {}
    provider_config.setdefault("bucket", bucket)
    if date_format is not None:
        provider_config.setdefault("date_format", date_format)
    col: dict[str, Any] = {
        "name": "c",
        "strategy": "bucket_perturb",
        "provider_config": provider_config,
    }
    if namespace is not None:
        col["namespace"] = namespace
    return col


# These tests drive the native shadow/coordinator path directly, which REQUIRES
# the compiled companion; skip when absent (the CI substrate(pandas) leg). The
# production companion-absent decline is covered by the run_pipeline tests below.
_NEEDS_COMPANION = pytest.mark.skipif(
    not native_companion_status().ok,
    reason="compiled decoy-engine-native companion unavailable; the native shadow path requires it",
)


# ── Byte-identity: coordinator vs oracle (value + Arrow field type) ──

# Leap + boundary edges: Feb 2024 = 29 days, Feb 2023 = 28; Q1 2024 = 91 vs
# Q1 2023 = 90; month/quarter first + last days; a duplicate + unicode + a
# non-ASCII parse-fail; nulls interleaved.
_RICH = [
    "2024-02-29",
    "2023-02-28",
    "2024-01-01",
    "2024-12-31",
    "2024-03-31",
    "2023-03-31",
    "2024-01-31",
    "2024-06-30",
    "2024-09-30",
    "2024-02-29",  # duplicate
    None,
    "2020-02-29",
    "2000-02-29",
    "1999-11-15",
]

_SHAPES: list[tuple[str, list]] = [
    ("rich_leap_boundary", _RICH),
    ("populated", ["2024-05-15", "2023-08-20", "2021-01-10", "2024-11-30"]),
    ("nulls_only", [None, None, None]),
    ("mixed", ["2024-02-15", None, "2023-11-30"]),
    ("dup_nulls", ["2024-01-01", "2024-01-01", None, None]),
    ("single", ["2024-07-04"]),
    ("empty", []),
    ("all_null", [None, None]),
]


@_NEEDS_COMPANION
@pytest.mark.parametrize("bucket", _BUCKETS)
@pytest.mark.parametrize("label, values", _SHAPES, ids=[s[0] for s in _SHAPES])
def test_coordinator_matches_oracle_byte_identical(
    tmp_path: Path, bucket: str, label: str, values: list
) -> None:
    source = pa.table({"c": pa.array(values, type=pa.string())})
    write_read_only_fixture(tmp_path, source, "bp")
    config = build_config(tmp_path, "t", tmp_path / "bp.parquet", [_bp_column(bucket=bucket)])
    run = run_shadow_and_oracle(config, "t", source, key_provider=_kp())
    assert_every_node_bound(run.plan)
    assert_shadow_matches_oracle(run)  # value + null + order + row-count + SCHEMA (field type)
    assert_route_evidence_matches_plan(run)


def _partition(array: pa.Array, bucket: str, fmt: str) -> Any:
    """The batch partition the way production builds it: the column's domain over the cells."""
    domain = domain_for("bucket_perturb", {"bucket": bucket, "date_format": fmt})
    return partition_of_source(domain, array, table="t", column="c")


# ── Direct kernel differential vs the pandas oracle transform ────────
# Covers group-by-size scatter correctness (a month column spanning 28/29/30/31,
# a quarter spanning 90/91/92), parse strictness, and strftime across formats.

_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%Y%m%d", "%m/%d/%y", "%Y-%m-%dT%H:%M:%S", "%d-%b-%Y", "%j-%Y"]

# Spans every month length + a leap Feb, so month grouping exercises {28,29,30,31}
# and quarter grouping exercises {90,91,92} in one column.
_ALL_MONTH_LENGTHS = [
    "2024-02-29",  # 29
    "2023-02-28",  # 28
    "2024-04-30",  # 30
    "2024-01-31",  # 31
    "2024-11-30",  # 30
    "2024-08-31",  # 31
    "2023-04-30",  # 30
    "2024-05-31",  # 31
]


@_NEEDS_COMPANION
@pytest.mark.parametrize("bucket", _BUCKETS)
@pytest.mark.parametrize("fmt", _FORMATS)
def test_native_kernel_matches_oracle_transform(bucket: str, fmt: str) -> None:
    kernel = load_compiled_index_kernel()
    # Reformat the leap/length corpus into `fmt`, add null + parse-fail + dup.
    base = [pd.Timestamp(d).strftime(fmt) for d in _ALL_MONTH_LENGTHS]
    values = [*base, base[0], None, "not-a-date", "", "café"]
    array = pa.array(values, type=pa.string())
    native, native_errors = native_bucket_perturb(
        partition=_partition(array, bucket, fmt),
        mask_key=_MASK_KEY,
        namespace="diff_ns",
        index_kernel=kernel,
    )
    oracle_errors: list[int] = []
    oracle = apply_bucket_perturb(
        partition=_partition(array, bucket, fmt),
        job_seed=_MASK_KEY,
        namespace="diff_ns",
        format_errors=oracle_errors,
    )
    assert native.to_pylist() == list(oracle)
    assert list(native_errors) == oracle_errors  # the same cells are reported on both backends


@_NEEDS_COMPANION
def test_native_kernel_parse_strictness_matches_oracle() -> None:
    """A pandas parse-strictness corpus: an oracle-valid date must never become
    a native parse-fail (or vice versa) -- both call the SAME
    pd.to_datetime(errors='coerce')."""
    kernel = load_compiled_index_kernel()
    corpus = [
        "2024-1-1",
        "2024-01-1",
        " 2024-01-01",
        "2024-01-01 ",
        "2024/01/01",
        "2024-00-10",
        "2024-01-00",
        "2024-02-30",
        "2024-01-01x",
        "not",
        "",
        "   ",
        None,
        "2024-01-01",
    ]
    for bucket in _BUCKETS:
        native, native_errors = native_bucket_perturb(
            partition=_partition(pa.array(corpus, type=pa.string()), bucket, "%Y-%m-%d"),
            mask_key=_MASK_KEY,
            namespace="strict_ns",
            index_kernel=kernel,
        )
        oracle_errors: list[int] = []
        oracle = apply_bucket_perturb(
            partition=_partition(pa.array(corpus, type=pa.string()), bucket, "%Y-%m-%d"),
            job_seed=_MASK_KEY,
            namespace="strict_ns",
            format_errors=oracle_errors,
        )
        assert native.to_pylist() == list(oracle), bucket
        assert list(native_errors) == oracle_errors, bucket


@_NEEDS_COMPANION
@pytest.mark.parametrize("bucket", _BUCKETS)
def test_far_dates_are_refused_like_the_oracle(bucket: str) -> None:
    """The far dates that used to sit in the strictness corpus: since #882 the domain refuses
    the whole batch, and the native route and the oracle refuse it the same way."""
    kernel = load_compiled_index_kernel()
    corpus = ["2024-01-01", "0001-01-01", "9999-12-31", None]
    with pytest.raises(DateRangeError, match=r"2 date\(s\)"):
        native_bucket_perturb(
            partition=_partition(pa.array(corpus, type=pa.string()), bucket, "%Y-%m-%d"),
            mask_key=_MASK_KEY,
            namespace="strict_ns",
            index_kernel=kernel,
        )
    # The oracle handler gets the raw cells and builds its own partition.
    seed = ColumnSeed(
        namespace="strict_ns",
        strategy="bucket_perturb",
        provider=None,
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        provider_config=tuple(sorted({"bucket": bucket, "date_format": "%Y-%m-%d"}.items())),
    )
    ctx = SimpleNamespace(
        mask_key=_MASK_KEY,
        row_errors=[],
        current_table="t",
        native_date_shape=lambda column: None,
    )
    with pytest.raises(DateRangeError, match=r"2 date\(s\)"):
        BucketPerturbStrategyHandler().run(
            pd.DataFrame({"c": pd.Series(corpus, dtype=object)}), "c", seed, ctx
        )


# ── derive_index_batch(pool_size=size) == oracle offset differential ──


@_NEEDS_COMPANION
@pytest.mark.parametrize("size", [7, 28, 29, 30, 31, 90, 91, 92])
def test_derive_index_batch_equals_oracle_offset(size: int) -> None:
    """The keyed offset the kernel draws for `pool_size=size` is byte-identical
    to the oracle's per-row `int.from_bytes(derive(...)[:8], "big") % size`
    (incl. the shared canonicalizer)."""
    kernel = load_compiled_index_kernel()
    values = [f"2024-value-{i}" for i in range(50)] + ["café", "日付", "dup", "dup"]
    ns = "off_ns"
    idx = kernel.derive_index_batch(
        pa.array(values, type=pa.string()), mask_key=_MASK_KEY, namespace=ns, pool_size=size
    )
    expected = [
        int.from_bytes(derive(_MASK_KEY, ns, _canonicalize_source(v))[:8], "big") % size
        for v in values
    ]
    assert idx.to_pylist() == expected


# ── KAT: fixed config+seed corpus per bucket, guarding drift ─────────

_KAT_CORPUS = [
    "2024-01-15",
    "2024-02-29",
    "2023-02-28",
    "2024-07-01",
    "2024-12-31",
    "2020-11-30",
    "1999-03-14",
]
_KAT_EXPECTED = {
    "week": [
        "2024-01-21",
        "2024-02-26",
        "2023-02-28",
        "2024-07-04",
        "2024-12-30",
        "2020-12-04",
        "1999-03-09",
    ],
    "month": [
        "2024-01-12",
        "2024-02-08",
        "2023-02-16",
        "2024-07-18",
        "2024-12-26",
        "2020-11-20",
        "1999-03-01",
    ],
    "quarter": [
        "2024-02-04",
        "2024-02-12",
        "2023-03-25",
        "2024-07-20",
        "2024-10-08",
        "2020-11-19",
        "1999-03-02",
    ],
}


@_NEEDS_COMPANION
@pytest.mark.parametrize("bucket", _BUCKETS)
def test_kat_vector(bucket: str) -> None:
    kernel = load_compiled_index_kernel()
    native, _ = native_bucket_perturb(
        partition=_partition(pa.array(_KAT_CORPUS, type=pa.string()), bucket, "%Y-%m-%d"),
        mask_key=_MASK_KEY,
        namespace="kat_ns",
        index_kernel=kernel,
    )
    assert native.to_pylist() == _KAT_EXPECTED[bucket]


# ── Seam proof: full-frame EXECUTES native bucket_perturb ────────────


@_NEEDS_COMPANION
def test_full_frame_executes_native_bucket_perturb(tmp_path: Path) -> None:
    source = pa.table(
        {"c": pa.array(["2024-02-15", "2023-11-30", None, "2022-08-08"], type=pa.string())}
    )
    write_read_only_fixture(tmp_path, source, "bp")
    config = build_config(tmp_path, "t", tmp_path / "bp.parquet", [_bp_column()])
    run = run_shadow_and_oracle(config, "t", source, key_provider=_kp())
    (evidence,) = run.shadow.route_evidence.values()
    assert evidence.actual_operator == "native_bucket_perturb"
    assert evidence.executed is True
    # Positive index-kernel-call evidence, never inferred from success alone.
    assert evidence.compiled_kernel_executed is True


# ── Seam proof: the chunked route admits native-admissible bucket_perturb only ──


def _chunked_preflight(tmp_path: Path, source: pa.Table):
    write_read_only_fixture(tmp_path, source, "bp")
    config = build_config(tmp_path, "t", tmp_path / "bp.parquet", [_bp_column()])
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


@_NEEDS_COMPANION
def test_chunked_route_admits_native_admissible_bucket_perturb(tmp_path: Path) -> None:
    source = pa.table({"c": pa.array(["2024-01-01", "2024-02-02", "2024-03-03"], type=pa.string())})
    preflight = _chunked_preflight(tmp_path, source)
    assert preflight.evidence.native_admitted is True
    assert preflight.evidence.reroute_reason is None
    assert preflight.index_kernel is not None


def test_chunked_route_declines_a_large_string_bucket_perturb_source(tmp_path: Path) -> None:
    source = pa.table({"c": pa.array(["2024-01-01", "2024-02-02"], type=pa.large_string())})
    preflight = _chunked_preflight(tmp_path, source)
    assert preflight.evidence.native_admitted is False
    reason = preflight.evidence.reroute_reason or ""
    assert "bucket_perturb_source_type_not_string:c:large_string" in reason
    assert "bucket_perturb_not_native_chunked_route" not in reason


# ── Admission declines (positive assertions) ─────────────────────────


def test_no_date_format_declines_on_native_route(tmp_path: Path) -> None:
    """A bucket_perturb column WITHOUT date_format (autodetect) is an
    order-dependent parity hazard and declines to the oracle."""
    config = build_config(tmp_path, "t", tmp_path / "x.parquet", [_bp_column(date_format=None)])
    result = native_route_eligibility(config, table="t")
    assert not result.accepted
    assert any(r == "bucket_perturb_requires_date_format:c" for r in result.rejections), (
        result.rejections
    )


def test_empty_date_format_declines_on_native_route(tmp_path: Path) -> None:
    config = build_config(
        tmp_path, "t", tmp_path / "x.parquet", [_bp_column({"date_format": ""}, date_format=None)]
    )
    result = native_route_eligibility(config, table="t")
    assert not result.accepted
    assert any(r == "bucket_perturb_requires_date_format:c" for r in result.rejections), (
        result.rejections
    )


def test_missing_namespace_declines_on_native_route(tmp_path: Path) -> None:
    config = build_config(tmp_path, "t", tmp_path / "x.parquet", [_bp_column(namespace=None)])
    result = native_route_eligibility(config, table="t")
    assert not result.accepted
    assert any(r == "bucket_perturb_requires_namespace:c" for r in result.rejections), (
        result.rejections
    )


def test_unsupported_bucket_declines_on_native_route(tmp_path: Path) -> None:
    config = build_config(tmp_path, "t", tmp_path / "x.parquet", [_bp_column(bucket="fortnight")])
    result = native_route_eligibility(config, table="t")
    assert not result.accepted
    assert any(r == "bucket_perturb_unsupported_bucket:c" for r in result.rejections), (
        result.rejections
    )


# ── Timezone directive declines (dennis BLOCKER 1) ──────────────────


@pytest.mark.parametrize(
    "fmt", ["%Y-%m-%d%z", "%Y-%m-%d %Z", "%Y-%m-%dT%H:%M:%S%z", "%z", "%Z%Y-%m-%d"]
)
def test_timezone_directive_declines_on_native_route(tmp_path: Path, fmt: str) -> None:
    """A `%z`/`%Z` date_format declines: the oracle drops tz via `.date()` before
    strftime while the native kernel keeps tz-aware Timestamps (a byte divergence,
    and mixed offsets make pd.to_datetime raise)."""
    config = build_config(tmp_path, "t", tmp_path / "x.parquet", [_bp_column(date_format=fmt)])
    result = native_route_eligibility(config, table="t")
    assert not result.accepted
    assert any(r == "bucket_perturb_timezone_directive:c" for r in result.rejections), (
        result.rejections
    )


def test_literal_double_percent_z_is_not_timezone_declined(tmp_path: Path) -> None:
    """`%%z` is an escaped literal percent + 'z', NOT a tz directive, so it is not
    tz-declined (the directive scanner skips the escaped `%%`)."""
    config = build_config(
        tmp_path, "t", tmp_path / "x.parquet", [_bp_column(date_format="%Y-%m-%d%%z")]
    )
    result = native_route_eligibility(config, table="t")
    assert not any(r.startswith("bucket_perturb_timezone_directive") for r in result.rejections)


@pytest.mark.parametrize("fmt", ["%Y-%m-%d%z", "%Y-%m-%d %Z"])
def test_timezone_format_parity_declines_to_oracle(tmp_path: Path, fmt: str) -> None:
    """At the production boundary a tz format DECLINES: both arms take the legacy
    oracle and agree byte-for-byte (value + type), no native activation."""
    suffix = "+0000" if fmt.endswith("%z") else " UTC"
    cells = [f"2024-02-29{suffix}", f"2023-06-15{suffix}", None, f"2022-01-01{suffix}"]
    source = pa.table({"c": pa.array(cells, type=pa.string())})
    off, on = _run_both(tmp_path, source, [_bp_column(date_format=fmt)])
    ot, nt = off.outputs["t"], on.outputs["t"]
    assert ot.column("c").to_pylist() == nt.column("c").to_pylist()
    assert ot.schema.field("c").type == nt.schema.field("c").type
    assert QUALITY_METRICS_KEY not in on.quality_metrics


def _compile_plan_for(config: dict, source: pa.Table):
    inputs = capture_physical_plan_inputs(config, {"t": source}, engine_version=ENGINE_VERSION)
    return compile_physical_plan(inputs)


def test_no_date_format_is_refused_at_compile(tmp_path: Path) -> None:
    """COLUMN-SHAPE E2, plan 2026-11-21-column-shape-rule section 3.2 (`bucket_perturb` on text:
    `date_format` required, else `column_shape_required`): a no-date_format node no longer
    reaches binding, because plan compile refuses it before any physical plan exists."""
    from decoy_engine.plan import PlanCompileError

    source = pa.table({"c": pa.array(["2024-01-01"], type=pa.string())})
    write_read_only_fixture(tmp_path, source, "x")
    config = build_config(tmp_path, "t", tmp_path / "x.parquet", [_bp_column(date_format=None)])
    with pytest.raises(PlanCompileError) as caught:
        _compile_plan_for(config, source)
    assert caught.value.code == "column_shape_required"


# ── Runtime fail-closed guards at dispatch ───────────────────────────


_FULL_PARAMS = BucketPerturbParams(
    "month",
    "%Y-%m-%d",
    "ns",
    domain_for("bucket_perturb", {"bucket": "month", "date_format": "%Y-%m-%d"}),
)


def _binding(**overrides: Any) -> ExecutionBinding:
    base: dict[str, Any] = dict(
        operator_id="native_bucket_perturb",
        operator_reason="test",
        resolved_config=(),
        input_schema=pa.schema([pa.field("c", pa.string())]),
        output_schema=pa.schema([pa.field("c", pa.string())]),
        determinism_family="source_keyed_hmac",
        determinism_version=1,
        key_binding=KeyBinding(key_source="mask_key", namespace="ns"),
        diagnostic_obligations=(),
        required_prepasses=(),
        batch_estimate=None,
        params=_FULL_PARAMS,
    )
    base.update(overrides)
    return ExecutionBinding(**base)


def test_run_operator_asserts_key_binding_present() -> None:
    binding = _binding(key_binding=None)
    ctx = SimpleNamespace(mask_key=_MASK_KEY, native_threads=None)
    evidence = OperatorCallEvidence(planned_operator="native_bucket_perturb")
    with pytest.raises(AssertionError, match="no KeyBinding"):
        run_operator(
            pa.array(["2024-01-01"], type=pa.string()),
            binding=binding,
            ctx=ctx,  # type: ignore[arg-type]
            evidence=evidence,
            index_kernel=None,
        )


def test_run_operator_asserts_resolved_config_present() -> None:
    binding = _binding(params=dataclasses.replace(_FULL_PARAMS, date_format=None))
    ctx = SimpleNamespace(mask_key=_MASK_KEY, native_threads=None)
    evidence = OperatorCallEvidence(planned_operator="native_bucket_perturb")
    with pytest.raises(AssertionError, match="no resolved bucket/date_format"):
        run_operator(
            pa.array(["2024-01-01"], type=pa.string()),
            binding=binding,
            ctx=ctx,  # type: ignore[arg-type]
            evidence=evidence,
            index_kernel=object(),  # type: ignore[arg-type]
        )


# ── Unified-slice ExecutionResult boundary (flag-off vs flag-on) ─────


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


# The FULL shape matrix (empty included) gets value AND field-type parity at the
# production boundary. Empty is NOT carved out: bucket_perturb's empty type is
# null on both arms (dennis BLOCKER 2 fix), so it belongs in the type assertion.
@pytest.mark.parametrize("bucket", _BUCKETS)
@pytest.mark.parametrize("label, values", _SHAPES, ids=[s[0] for s in _SHAPES])
def test_unified_slice_execution_result_byte_identical(
    tmp_path: Path, bucket: str, label: str, values: list
) -> None:
    source = pa.table({"c": pa.array(values, type=pa.string())})
    off, on = _run_both(tmp_path, source, [_bp_column(bucket=bucket)])
    ot, nt = off.outputs["t"], on.outputs["t"]
    assert ot.schema.field("c").type == nt.schema.field("c").type
    assert ot.column("c").to_pylist() == nt.column("c").to_pylist()
    assert ot.schema.equals(nt.schema, check_metadata=True)
    if native_companion_status().ok:
        # The lane actually ACTIVATED for bucket_perturb (not a decline that would
        # pass parity against itself); the node ran native bucket_perturb.
        assert QUALITY_METRICS_KEY in on.quality_metrics
        node_ev = on.quality_metrics[QUALITY_METRICS_KEY]["nodes"]
        assert node_ev, "expected D7 node evidence"
        for ev in node_ev.values():
            assert ev["operator"] == "native_bucket_perturb"
            assert ev["executed"] is True


def test_unified_slice_empty_column_is_null_on_both_arms(tmp_path: Path) -> None:
    """dennis BLOCKER 2 regression pin: an empty bucket_perturb column is Arrow
    `null` on BOTH the legacy (flag-off) and native (flag-on) arms -- never the
    tokenizing `float64` default. Asserts the concrete type, so a future
    regression to float64-on-both could not silently pass a mere off==on check."""
    source = pa.table({"c": pa.array([], type=pa.string())})
    off, on = _run_both(tmp_path, source, [_bp_column()])
    ot, nt = off.outputs["t"], on.outputs["t"]
    assert ot.column("c").to_pylist() == nt.column("c").to_pylist() == []
    assert ot.schema.field("c").type == pa.null()
    assert nt.schema.field("c").type == pa.null()
    assert ot.schema.equals(nt.schema, check_metadata=True)


def test_unified_slice_parquet_round_trip(tmp_path: Path) -> None:
    source = pa.table(
        {
            "c": pa.array(
                ["2024-02-29", "2023-02-28", None, "2022-06-06", "2024-12-31"], type=pa.string()
            )
        }
    )
    off, on = _run_both(tmp_path, source, [_bp_column(bucket="quarter")])
    off_path, on_path = tmp_path / "off.parquet", tmp_path / "on.parquet"
    pq.write_table(off.outputs["t"], off_path)
    pq.write_table(on.outputs["t"], on_path)
    off_back, on_back = pq.read_table(off_path), pq.read_table(on_path)
    assert off_back.schema.equals(on_back.schema, check_metadata=True)
    assert off_back.column("c").to_pylist() == on_back.column("c").to_pylist()


def test_integer_source_is_refused_at_compile(tmp_path: Path) -> None:
    """A non-string bucket_perturb SOURCE is outside the native operator's admitted resident
    type. COLUMN-SHAPE E2, plan 2026-11-21-column-shape-rule section 3.2 (`bucket_perturb` on an
    integer column: refused `column_shape_mismatch`): plan compile refuses it before either arm
    runs, so neither writes the source numbers out as if they were masked."""
    from decoy_engine.plan import PlanCompileError

    source = pa.table({"c": pa.array([20240101, 20231231, 20240229], type=pa.int64())})
    with pytest.raises(PlanCompileError) as caught:
        _run_both(tmp_path, source, [_bp_column()])
    assert caught.value.code == "column_shape_mismatch"


@pytest.mark.parametrize("bucket", _BUCKETS)
@pytest.mark.parametrize(
    "values",
    [["x", "yy", "zzz"], ["2024-02-15", None, "bad", "2023-11-30"], ["nope", "xxx"], ["日付"]],
    ids=["parse_fails_only", "mixed", "all_parse_fail", "unicode"],
)
def test_unparseable_cells_fail_on_both_arms(tmp_path: Path, bucket: str, values: list) -> None:
    """A cell that does not parse is a format_error row error. With no quarantine configured
    the run fails on the legacy arm and on the unified-slice arm alike; neither writes the
    source text to the output."""
    from decoy_engine.errors import RowErrorsFailedError

    source = pa.table({"c": pa.array(values, type=pa.string())})
    write_read_only_fixture(tmp_path, source, "fx")
    config = build_config(tmp_path, "t", tmp_path / "fx.parquet", [_bp_column(bucket=bucket)])
    for enabled in (False, True):
        with pytest.raises(RowErrorsFailedError) as caught:
            run_pipeline(
                config,
                {"t": pq.read_table(tmp_path / "fx.parquet")},
                engine_version=ENGINE_VERSION,
                key_provider=_kp(),
                tuning=RunTuning(unified_slice=enabled),
            )
        assert {r.trigger for r in caught.value.records} == {"format_error"}
        assert {r.reason for r in caught.value.records} == {
            "value is not a parseable date under bucket_perturb"
        }


# -- Unified admission takes a bucket_perturb node and carries its row errors ----------


@_NEEDS_COMPANION
def test_unified_admission_takes_a_bucket_perturb_node_and_its_row_errors_match(
    tmp_path: Path,
) -> None:
    values = ["2024-01-01", "2023-05-05", "2022-02-02", "not-a-date", None, "also bad"]
    source = pa.table({"c": pa.array(values, type=pa.string())})
    path = write_read_only_fixture(tmp_path, source, "bp")
    config = build_config(tmp_path, "t", path, [_bp_column()])
    inputs = capture_physical_plan_inputs(config, {"t": source}, engine_version=ENGINE_VERSION)
    plan = compile_physical_plan(inputs)
    (node,) = plan.tables[0].nodes
    assert node.execution.diagnostic_obligations == ("reduce_row_error:format_error",)
    admitted = admission.resident_contract_admission(
        plan,
        table="t",
        source=source,
        plan=inputs.plan,
        registry=inputs.registry,
        graph=inputs.graph,
    )
    assert isinstance(admitted, PhysicalTable)

    ctx = ShadowContext.from_key_provider(plan=inputs.plan, key_provider=_kp(), batch_size_rows=2)
    shadow = ShadowCoordinator(ctx=ctx, registry=inputs.registry).run(
        plan, capture_shadow_snapshot({"t": source})
    )
    assert [r.row_index for r in shadow.row_errors] == [3, 5]
    with pytest.raises(RowErrorsFailedError) as oracle_exc:
        run_pipeline(
            config,
            {"t": pq.read_table(path)},
            engine_version=ENGINE_VERSION,
            key_provider=_kp(),
            tuning=RunTuning(unified_slice=False),
        )
    assert tuple(oracle_exc.value.records) == shadow.row_errors
