"""BUCKET-TOPCODE-NATIVE A5a and A5b: `top_code` and `bucketize` run natively on the chunked routes.

Every native leg reads a fixed-schema producer (a plain iterable carries no schema guarantee, so the
admission would decline it). The reference is a whole oracle forced on its own: the same config plus
one Python-only column, with the mixed split switched off, over the same chunk boundaries.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.errors import RowErrorsFailedError
from decoy_engine.execution import _unified_slice_admission as admission
from decoy_engine.execution._chunked_input import (
    _FixedSchemaChunks,
    fixed_schema_chunks_from_resident,
)
from decoy_engine.execution._operator_registry import (
    ARROW_PYTHON,
    NATIVE_OPERATORS,
    NUMERIC_BUCKET_STRATEGIES,
    OPERATORS,
    PANDAS_ORACLE,
)
from decoy_engine.execution.native._chunked_entry import aggregate_chunked_route_evidence
from decoy_engine.execution.native._operator_config_rejections import bucketize_config_rejection
from decoy_engine.execution.native._route_decline_codes import RouteDeclineCode
from decoy_engine.plan._errors import PlanCompileError
from tests._declared_schema import UNDECLARED_ON_PURPOSE_SETTINGS
from tests.native._b8_support import (
    FORCE,
    identical,
    run_mask_chunked_below_gate,
    run_native_or_oracle_chunked_below_gate,
    with_force,
)
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    FORCE_ORACLE_VALUE,
    NEEDS_COMPANION,
    TABLE,
    force_oracle,
    force_whole_oracle,
    key_provider,
    make_config,
    poisoned_chunked_oracle,
)

GS = dict(UNDECLARED_ON_PURPOSE_SETTINGS)


def top(name: str, cap: int = 89, over: str = "90+", **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "top_code",
        "provider_config": {"cap": cap, "over_label": over, **extra},
    }


def bucketize(name: str, width: int = 10) -> dict[str, Any]:
    return {"name": name, "strategy": "bucketize", "provider_config": {"width": width}}


@dataclass
class Leg:
    out: list[pa.Table]
    sink: list[Any]
    ev: list[Any]
    error: RowErrorsFailedError | None


def run_chunks(
    columns: list[dict[str, Any]], chunks: Iterable[pa.Table], schema: pa.Schema, *, forced: bool
) -> Leg:
    """One run over a fixed-schema producer of exactly `chunks`. `forced` is the reference leg."""
    parts = [with_force(c) for c in chunks] if forced else list(chunks)
    if forced:
        columns = [*columns, force_oracle(FORCE)]
        schema = parts[0].schema
    config = make_config(columns, global_settings=GS)
    leg = Leg([], [], [], None)
    with pytest.MonkeyPatch.context() as mp:
        if forced:
            force_whole_oracle(mp)
        try:
            for chunk in run_mask_chunked_below_gate(
                config,
                _FixedSchemaChunks(schema, lambda: iter(parts)),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
                chunk_result_sink=leg.sink,
                route_evidence_sink=leg.ev,
            ):
                leg.out.append(chunk)
        except RowErrorsFailedError as exc:
            leg.error = exc
    return leg


def run_leg(
    columns: list[dict[str, Any]], source: pa.Table, size: int, *, forced: bool = False
) -> Leg:
    chunks = list(fixed_schema_chunks_from_resident(source, size))
    return run_chunks(columns, chunks, source.schema, forced=forced)


def backends(leg: Leg) -> dict[str, str]:
    return {
        c["column"]: c["executed_backend"]
        for c in aggregate_chunked_route_evidence(leg.sink)["columns"]
    }


def assert_equal_legs(native: Leg, ref: Leg) -> None:
    assert ref.ev[0].native_admitted is False
    assert len(native.out) == len(ref.out), (len(native.out), len(ref.out))
    for i, (got, want) in enumerate(zip(native.out, ref.out, strict=True)):
        assert identical(got, want.drop_columns([FORCE])), i
    assert len(native.sink) == len(ref.sink)
    for got, want in zip(native.sink, ref.sink, strict=True):
        assert got.warnings == want.warnings
        assert got.row_errors == want.row_errors


def run_pair(columns: list[dict[str, Any]], source: pa.Table, size: int) -> tuple[Leg, Leg]:
    return run_leg(columns, source, size), run_leg(columns, source, size, forced=True)


# ---------------------------------------------------------------------------
# AT-A5-1: one route cell per admitted family
# ---------------------------------------------------------------------------

_SIGNED = [5, 120, None, -100, 89, 90, 50, 7]
_UNSIGNED = [5, 120, None, 0, 89, 90, 50, 7]
_FAMILIES: dict[str, tuple[pa.DataType, list[Any]]] = {
    "int8": (pa.int8(), _SIGNED),
    "int16": (pa.int16(), _SIGNED),
    "int32": (pa.int32(), _SIGNED),
    "int64": (pa.int64(), _SIGNED),
    "uint8": (pa.uint8(), _UNSIGNED),
    "uint16": (pa.uint16(), _UNSIGNED),
    "uint32": (pa.uint32(), _UNSIGNED),
    "float64": (pa.float64(), [5.0, 120.5, None, float("nan"), -3.25, 89.0, 90.0, 50.5]),
}
_VARIANTS: dict[str, dict[str, Any]] = {
    "cap": top("v"),
    "cap_floor": top("v", floor=10, under_label="<10"),
    "hipaa_age": {"name": "v", "strategy": "top_code", "provider_config": {"preset": "hipaa_age"}},
}


@pytest.mark.parametrize("size", [1, 3, 1000])
@pytest.mark.parametrize("variant", list(_VARIANTS))
@pytest.mark.parametrize("family", list(_FAMILIES))
def test_at_a5_1_top_code_family_matches_the_oracle(family: str, variant: str, size: int) -> None:
    typ, values = _FAMILIES[family]
    source = pa.table({"v": pa.array(values, typ)})
    columns = [_VARIANTS[variant]]
    with poisoned_chunked_oracle():
        native = run_leg(columns, source, size)
    ref = run_leg(columns, source, size, forced=True)
    assert native.ev[0].native_admitted, native.ev[0]
    assert backends(native) == {"v": ARROW_PYTHON}
    assert_equal_legs(native, ref)


@pytest.mark.parametrize("size", [1, 4])
def test_at_a5_1_a_table_with_one_declined_column_splits_and_matches(size: int) -> None:
    """`a` plain `int64` runs native, `b` plain `float32` runs on the oracle."""
    source = pa.table(
        {
            "a": pa.array([5, 120, None, 40, 95, 3], pa.int64()),
            "b": pa.array([5.5, 120.0, None, 3.0, 99.5, 1.0], pa.float32()),
        }
    )
    native, ref = run_pair([top("a"), top("b")], source, size)
    assert native.ev[0].native_admitted, native.ev[0]
    assert backends(native) == {"a": ARROW_PYTHON, "b": PANDAS_ORACLE}
    assert_equal_legs(native, ref)


# ---------------------------------------------------------------------------
# AT-A2-4: the exact integer text through the public chunked entry
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("size", [3, 1])
def test_at_a2_4_wide_integer_beside_a_null_stays_exact(size: int) -> None:
    source = pa.table({"v": pa.array([None, -9007199254740993, 5], pa.int64())})
    with poisoned_chunked_oracle():
        native = run_leg([top("v")], source, size)
    ref = run_leg([top("v")], source, size, forced=True)
    assert [x for t in native.out for x in t.column("v").to_pylist()] == [
        None,
        "-9007199254740993",
        "5",
    ]
    assert backends(native) == {"v": ARROW_PYTHON}
    assert_equal_legs(native, ref)


def test_at_a2_4_value_past_the_exact_bound_over_the_cap_counts_as_over() -> None:
    columns = [top("v", cap=2**53 - 1, over="OVER")]
    source = pa.table({"v": pa.array([None, 2**53 + 1, 5], pa.int64())})
    with poisoned_chunked_oracle():
        native = run_leg(columns, source, 3)
    ref = run_leg(columns, source, 3, forced=True)
    assert native.out[0].column("v").to_pylist() == [None, "OVER", "5"]
    (warning,) = native.sink[0].warnings
    assert warning.detail["over_count"] == 1
    assert_equal_legs(native, ref)


# ---------------------------------------------------------------------------
# AT-A5-2 and AT-A5-3: registry row and seed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("strategy", ["top_code", "bucketize"])
def test_at_a5_2_the_row_names_no_kernel_and_routes_no_diagnostics(strategy: str) -> None:
    assert set(NUMERIC_BUCKET_STRATEGIES) == {"top_code", "bucketize"}
    spec = NATIVE_OPERATORS[strategy]
    assert strategy not in OPERATORS, "the unified slice's table never holds it before A6"
    assert spec.required_kernel is None
    assert spec.planned_backend == ARROW_PYTHON
    assert not spec.routed_diagnostics
    assert spec.operator_id not in admission.ALLOWED_OPERATOR_IDS


def test_at_a5_3_the_same_seed_gives_the_same_bytes_on_every_run() -> None:
    source = pa.table({"v": pa.array([5, 120, None, 0], pa.int64())})
    first = run_leg([top("v")], source, 3)
    second = run_leg([top("v")], source, 3)
    for a, b in zip(first.out, second.out, strict=True):
        assert identical(a, b)
    assert_equal_legs(first, run_leg([top("v")], source, 3, forced=True))


# ---------------------------------------------------------------------------
# AT-A5-7: each yield has the oracle's type for that chunk
# ---------------------------------------------------------------------------

_POPULATED = pa.table({"v": pa.array([5, 120, None], pa.int64())})
_FLOAT_POPULATED = pa.table({"v": pa.array([5.5, 120.0, None], pa.float64())})
_EMPTY = pa.table({"v": pa.array([], pa.int64())})
_NULLS = pa.table({"v": pa.array([None, None], pa.int64())})
_NANS = pa.table({"v": pa.array([float("nan")] * 2, pa.float64())})
_SEQUENCES = {
    "empty_before": (_EMPTY, _POPULATED),
    "empty_after": (_POPULATED, _EMPTY),
    "all_null_before": (_NULLS, _POPULATED),
    "all_null_after": (_POPULATED, _NULLS),
    "all_nan_before": (_NANS, _FLOAT_POPULATED),
    "all_nan_after": (_FLOAT_POPULATED, _NANS),
}


@pytest.mark.parametrize("case", list(_SEQUENCES))
def test_at_a5_7_each_yield_has_the_oracles_type(case: str) -> None:
    chunks = _SEQUENCES[case]
    native = run_chunks([top("v")], chunks, chunks[0].schema, forced=False)
    ref = run_chunks([top("v")], chunks, chunks[0].schema, forced=True)
    assert native.ev[0].native_admitted, native.ev[0]
    assert [t.schema.field("v").type for t in native.out] == [
        t.schema.field("v").type for t in ref.out
    ]
    assert_equal_legs(native, ref)


# ---------------------------------------------------------------------------
# AT-A5-9: text yields stay `string` on the legacy entry
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
@pytest.mark.parametrize("strategy", ["text_redact", "text_mask"])
def test_at_a5_9_text_yields_stay_string(strategy: str) -> None:
    col: dict[str, Any] = {"name": "t", "strategy": strategy}
    if strategy == "text_mask":
        col["provider_config"] = {"detectors": ["email"]}
    chunks = [
        pa.table({"t": pa.array(["a@b.com", None, "x"], pa.string())}),
        pa.table({"t": pa.array([None], pa.string())}),
        pa.table({"t": pa.array([], pa.string())}),
    ]
    out = list(
        run_native_or_oracle_chunked_below_gate(
            make_config([col], global_settings=GS),
            chunks,
            table=TABLE,
            engine_version=ENGINE_VERSION,
            key_provider=key_provider(),
        )
    )
    assert [t.schema.field("t").type for t in out] == [pa.string()] * 3


# ---------------------------------------------------------------------------
# AT-A5-10: a Python half that raises keeps its warnings
# ---------------------------------------------------------------------------


def test_at_a5_10_python_half_warnings_survive_a_failing_chunk() -> None:
    """`a` runs native; `b` (float32 top_code) and `c` (float32 bucketize) run on the Python half,
    and `c` raises a row error in chunk two. The sink gets `b`'s warning and `c`'s row error."""
    source = pa.table(
        {
            "a": pa.array([5, 5], pa.int64()),
            "b": pa.array([1.0, 100.0], pa.float32()),
            "c": pa.array([1.0, float(2**53)], pa.float32()),
        }
    )
    native, ref = run_pair([top("a"), top("b"), bucketize("c")], source, 1)
    assert native.error is not None and ref.error is not None
    assert len(native.sink) == len(ref.sink) == 2
    failing = native.sink[-1]
    assert [w.column for w in failing.warnings] == ["b"]
    assert [r.column for r in failing.row_errors] == ["c"]
    assert failing.warnings == ref.sink[-1].warnings
    assert failing.row_errors == ref.sink[-1].row_errors
    assert native.error.records == ref.error.records
    assert failing.outputs[TABLE].num_rows == 0
    assert backends(native) == {"a": ARROW_PYTHON, "b": PANDAS_ORACLE, "c": PANDAS_ORACLE}


# ---------------------------------------------------------------------------
# AT-A5-5: an FK key and a `when:` column stay on the handler
# ---------------------------------------------------------------------------


def test_at_a5_5_a_when_column_is_refused_at_plan_compile() -> None:
    """`top_code` with `when:` never reaches a route: the plan compiler refuses it."""
    column = {**top("v"), "when": "p == 'x'"}
    source = pa.table({"v": pa.array([5, 120, None], pa.int64()), "p": pa.array(["x", "y", "x"])})
    config = make_config([column, {"name": "p", "strategy": "passthrough"}], global_settings=GS)
    with pytest.raises(PlanCompileError) as info:
        list(
            run_mask_chunked_below_gate(
                config,
                fixed_schema_chunks_from_resident(source, 2),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
            )
        )
    assert info.value.code == "top_code_with_when_unsupported"


def test_at_a5_5_an_fk_child_key_is_refused_at_plan_compile() -> None:
    relationships = [
        {
            "parent": {"table": "parent", "columns": ["id"]},
            "children": [{"table": TABLE, "columns": ["v"]}],
            "orphan_policy": "remap",
        }
    ]
    parent = {
        "name": "parent",
        "columns": [{"name": "id", "strategy": "passthrough"}],
    }
    config = make_config(
        [top("v")], extra_tables=[parent], relationships=relationships, global_settings=GS
    )
    source = pa.table({"v": pa.array([5, 120, None], pa.int64())})
    with pytest.raises(PlanCompileError) as info:
        list(
            run_mask_chunked_below_gate(
                config,
                fixed_schema_chunks_from_resident(source, 2),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
            )
        )
    assert info.value.code == "chunked_fk_parent_strategy_not_self_mask_safe"


# ---------------------------------------------------------------------------
# AT-A5-6: a declined source type, through the public entry, in both column orders
# ---------------------------------------------------------------------------

_BUILDERS: dict[str, Callable[[str], dict[str, Any]]] = {
    "top_code": top,
    "bucketize": bucketize,
}


@pytest.mark.parametrize("strategy", sorted(NUMERIC_BUCKET_STRATEGIES))
@pytest.mark.parametrize("float32_first", [False, True], ids=["int64_first", "float32_first"])
def test_at_a5_6_float32_declines_by_code_in_either_column_order(
    strategy: str, float32_first: bool
) -> None:
    build = _BUILDERS[strategy]
    columns = {
        "a": pa.array([5, 120, None, 40], pa.int64()),
        "b": pa.array([5.5, 120.0, None, 3.0], pa.float32()),
    }
    order = ["b", "a"] if float32_first else ["a", "b"]
    source = pa.table({name: columns[name] for name in order})
    native, ref = run_pair([build(name) for name in order], source, 2)
    # A native `bucketize` beside a declined one would hide the Python half's row errors, so the
    # split is refused and `a` runs on the oracle with `b` (item 11); `top_code` raises none.
    expected_a = PANDAS_ORACLE if strategy == "bucketize" else ARROW_PYTHON
    assert backends(native) == {"a": expected_a, "b": PANDAS_ORACLE}
    codes = {(r.column, r.code) for r in native.ev[0].decline_records}
    assert ("b", RouteDeclineCode.SOURCE_TYPE_NOT_NUMERIC) in codes
    assert_equal_legs(native, ref)


def test_at_a5_6_float32_beside_an_admitted_redact_column_declines_through_the_replan() -> None:
    source = pa.table(
        {
            "s": pa.array(["abc", "def", None, "ghi"], pa.string()),
            "b": pa.array([5.5, 120.0, None, 3.0], pa.float32()),
        }
    )
    columns = [{"name": "s", "strategy": "redact"}, top("b")]
    native, ref = run_pair(columns, source, 2)
    assert backends(native) == {"s": ARROW_PYTHON, "b": PANDAS_ORACLE}
    assert_equal_legs(native, ref)


# ---------------------------------------------------------------------------
# A failing chunk never publishes a source value to the sink
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
def test_a_failed_native_date_cell_leaves_no_source_value_in_the_sink() -> None:
    """`top_code` now admits natively, so the table is no longer mixed. The unparseable date keeps
    its source text in the masked chunk, so the failed cell is cleared before the chunk is sunk."""
    from tests.native._chunked_date_shift_support import ds_col

    sentinel = "PRIVATE-SENTINEL"
    source = pa.table({"age": pa.array([95], pa.int64()), "d": [sentinel]})
    leg = run_leg([top("age"), ds_col("d")], source, 1)
    assert leg.ev[0].native_admitted, leg.ev[0]
    assert leg.error is not None
    failing = leg.sink[-1]
    assert [r.column for r in failing.row_errors] == ["d"]
    assert [w.column for w in failing.warnings] == ["age"]
    output = failing.outputs[TABLE]
    assert output.column("d").to_pylist() == [None]
    assert sentinel not in str(output.to_pylist())


# ---------------------------------------------------------------------------
# A5b: `bucketize`
# ---------------------------------------------------------------------------

_B_INTS = [5, 120, 0, -100, 89, 90, 50, 7]
_B_UNSIGNED = [5, 120, 0, 3, 89, 90, 50, 7]
_B_FAMILIES: dict[str, tuple[pa.DataType, list[Any]]] = {
    "int8": (pa.int8(), [5, 100, 0, -100, 89, 90, 50, 7]),
    "int16": (pa.int16(), _B_INTS),
    "int32": (pa.int32(), _B_INTS),
    "int64": (pa.int64(), _B_INTS),
    "uint8": (pa.uint8(), [5, 200, 0, 3, 89, 90, 50, 7]),
    "uint16": (pa.uint16(), _B_UNSIGNED),
    "uint32": (pa.uint32(), _B_UNSIGNED),
    "float64": (pa.float64(), [5.0, 120.5, None, float("nan"), -3.25, 89.0, 90.0, 50.5]),
}


@pytest.mark.parametrize("size", [1, 3, 1000])
@pytest.mark.parametrize("width", [10, 7])
@pytest.mark.parametrize("family", list(_B_FAMILIES))
def test_at_a5_1_bucketize_family_matches_the_oracle(family: str, width: int, size: int) -> None:
    typ, values = _B_FAMILIES[family]
    source = pa.table({"v": pa.array(values, typ)})
    columns = [bucketize("v", width)]
    with poisoned_chunked_oracle():
        native = run_leg(columns, source, size)
    ref = run_leg(columns, source, size, forced=True)
    assert native.ev[0].native_admitted, native.ev[0]
    assert backends(native) == {"v": ARROW_PYTHON}
    assert_equal_legs(native, ref)


@pytest.mark.parametrize("size", [1, 4])
def test_at_a5_1_a_native_bucketize_beside_a_python_column_with_no_row_error_splits(
    size: int,
) -> None:
    """The Python column's capabilities list no row error, so the split is allowed."""
    source = pa.table(
        {
            "a": pa.array([5, 120, 0, 40, 95, 3], pa.int64()),
            "f": pa.array([FORCE_ORACLE_VALUE] * 6, pa.string()),
        }
    )
    native, ref = run_pair([bucketize("a"), force_oracle("f")], source, size)
    assert native.ev[0].native_admitted, native.ev[0]
    assert backends(native) == {"a": ARROW_PYTHON, "f": PANDAS_ORACLE}
    assert_equal_legs(native, ref)


def test_at_a5_1_a_masked_integer_source_declines_by_code_with_equal_output() -> None:
    source = pa.table({"v": pa.array([5, 120, 0, 40], pa.int64())}).to_pandas()
    source["v"] = source["v"].astype("Int64")
    table = pa.Table.from_pandas(source)
    native, ref = run_pair([bucketize("v")], table, 2)
    assert backends(native) == {"v": PANDAS_ORACLE}
    assert_equal_legs(native, ref)


# AT-A5-4: a mixed failure keeps every row error of the failing chunk.


def test_at_a5_4_mixed_bucketize_failure_returns_every_record_in_order() -> None:
    """`a` (`int64`) would run native and `b` (`float32`) declines. Both hold 2**53 in chunk two.
    The split is refused, so the whole oracle runs and returns both records."""
    big = 2**53
    source = pa.table(
        {
            "a": pa.array([5, big], pa.int64()),
            "b": pa.array([1.0, float(big)], pa.float32()),
        }
    )
    native, ref = run_pair([bucketize("a"), bucketize("b")], source, 1)
    assert native.error is not None and ref.error is not None
    assert len(native.out) == len(ref.out) == 1
    assert [r.column for r in ref.error.records] == ["a", "b"]
    assert native.error.records == ref.error.records
    assert native.ev[0].native_admitted is False
    assert len(native.sink) == len(ref.sink)
    assert native.sink[-1].row_errors == ref.sink[-1].row_errors
    assert native.sink[-1].outputs[TABLE].num_rows == ref.sink[-1].outputs[TABLE].num_rows


# AT-A5-6: the config part


def test_at_a5_6_declared_integer_bucketize_declines_by_code_and_the_oracle_runs() -> None:
    from tests._column_shapes import INT_DECL

    column = {**bucketize("v"), **INT_DECL}
    source = pa.table({"v": pa.array(["5", "120", "0", "40"], pa.string())})
    native, ref = run_pair([column], source, 2)
    assert native.ev[0].native_admitted is False
    assert backends(native) == {"v": PANDAS_ORACLE}
    codes = {(r.column, r.code) for r in native.ev[0].decline_records}
    assert ("v", RouteDeclineCode.BUCKETIZE_DECLARED_INTEGER_OUTPUT) in codes
    assert_equal_legs(native, ref)


def test_at_a5_6_integer_width_two_to_the_53_is_refused_at_plan_compile() -> None:
    config = make_config([bucketize("v", 2**53)], global_settings=GS)
    source = pa.table({"v": pa.array([5, 120], pa.int64())})
    with pytest.raises(PlanCompileError):
        list(
            run_mask_chunked_below_gate(
                config,
                fixed_schema_chunks_from_resident(source, 2),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
            )
        )
    rejection = bucketize_config_rejection("v", {"width": 2**53})
    assert rejection is not None
    assert rejection.reason == "bucketize_integer_width_out_of_range:v"


def test_at_a5_6_config_only_rejection_dispatches_by_strategy() -> None:
    from decoy_engine.execution.native._operator_config_rejections import config_only_rejection

    assert config_only_rejection("top_code", "v", {"cap": 89}) is None
    assert config_only_rejection("redact", "v", {"width": 2**53}) is None
    declined = config_only_rejection("bucketize", "v", {"width": 2**53})
    assert declined is not None
    assert declined.code == RouteDeclineCode.BUCKETIZE_INTEGER_WIDTH_OUT_OF_RANGE


# AT-A5-7 for `bucketize`


@pytest.mark.parametrize("case", list(_SEQUENCES))
def test_at_a5_7_bucketize_each_yield_has_the_oracles_type(case: str) -> None:
    chunks = _SEQUENCES[case]
    native = run_chunks([bucketize("v")], chunks, chunks[0].schema, forced=False)
    ref = run_chunks([bucketize("v")], chunks, chunks[0].schema, forced=True)
    assert native.ev[0].native_admitted, native.ev[0]
    assert [t.schema.field("v").type for t in native.out] == [
        t.schema.field("v").type for t in ref.out
    ]
    assert_equal_legs(native, ref)


# A native `bucketize` range exit: the same records and the same nulled sink as the oracle.


@pytest.mark.parametrize("size", [1, 3])
def test_a_native_bucketize_range_exit_matches_the_oracle(size: int) -> None:
    source = pa.table({"v": pa.array([5, 2**53, 7], pa.int64())})
    with poisoned_chunked_oracle():
        native = run_leg([bucketize("v")], source, size)
    ref = run_leg([bucketize("v")], source, size, forced=True)
    assert native.error is not None and ref.error is not None
    assert native.error.records[0].trigger == "format_error"
    assert native.error.records == ref.error.records
    assert backends(native) == {"v": ARROW_PYTHON}
    assert len(native.sink) == len(ref.sink)
    for got, want in zip(native.sink, ref.sink, strict=True):
        assert got.row_errors == want.row_errors
        assert got.warnings == want.warnings
        # The reference table's pandas metadata names the forcing column, so compare data and types.
        assert got.outputs[TABLE].equals(want.outputs[TABLE].drop_columns([FORCE]))
