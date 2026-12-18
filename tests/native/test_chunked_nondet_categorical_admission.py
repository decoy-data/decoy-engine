"""C1b-ii acceptance: categorical `when:`, FK, source-type legs and deferred routes.

Every categorical masking rule is value-keyed since MASK-VALUE-KEYED S2, so the config veto, the
four stage-A consumers and the `when:` rejection of the position-keyed lane no longer have a config
that reaches them. Their cases were removed with S2. What stays is the keyed behavior this file
also pinned: the source-type legs, `when:`, FK and out-of-core routes.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution._chunked import check_chunked_compatibility
from decoy_engine.execution._chunked_profile import first_chunk_profile
from decoy_engine.execution.native import _chunked_entry, _dispatch
from decoy_engine.execution.native._categorical_prepared import (
    PreparedCategorical,
    categorical_reason,
    prepare_categorical,
    prepare_chunked_categoricals,
)
from decoy_engine.plan import compile_plan
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.providers_v2 import get_default_registry
from tests._declared_schema import chunked_entry_kwargs
from tests.native._b8_support import (
    run_one,
)
from tests.native._chunked_categorical_support import (
    FORCE,
    cat_col,
    make_config,
    passthrough,
    source,
    with_force,
)
from tests.native._chunked_entry_support import (
    COMPANION_PRESENT,
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    column_values,
    force_oracle,
    force_whole_oracle,
    forced_reason,
    hash_col,
    key_provider,
    split,
)


@pytest.fixture(autouse=True)
def _whole_oracle(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests pin the whole-table oracle route's admission and parity. The mixed route has
    its own tests in `test_mixed_chunked.py`."""
    force_whole_oracle(monkeypatch)


_REG = get_default_registry()


def _nd(weighted: bool = False, **kw: Any) -> dict[str, Any]:
    return cat_col(mode=None, weighted=weighted, **kw)


def _check(columns: list[dict[str, Any]]) -> None:
    check_chunked_compatibility(make_config(columns), table=TABLE, registry=_REG)


def _code(columns: list[dict[str, Any]]) -> str | None:
    try:
        _check(columns)
    except PlanCompileError as exc:
        return exc.code
    return None


# ---------------------------------------------------------------------------
# 4/5/6a. The config veto (stage A): admissible passes, everything else fails closed.
# ---------------------------------------------------------------------------


def test_the_deterministic_variant_with_bad_weights_still_does_not_get_the_distinct_code() -> None:
    bad = cat_col()
    bad["provider_config"]["weights"] = [1.0, -1.0, 1.0, 1.0]
    assert _code([bad]) is None


# ---------------------------------------------------------------------------
# 5. Stage-A agreement across the four config consumers.
# ---------------------------------------------------------------------------


def _first_chunk() -> pa.Table:
    return source(["a", "b", "c", "a"])


def _seed_for(config: dict[str, Any]) -> Any:
    profile = first_chunk_profile(_first_chunk(), table=TABLE, engine_version=ENGINE_VERSION)
    plan = compile_plan(
        config, profile, decoy_engine_version=ENGINE_VERSION, no_profile=True, sources=NO_SOURCES
    )
    table_seed = next(ts for (name, ts) in plan.seed_envelope.per_table if name == TABLE)
    return profile, dict(table_seed.per_column)


# ---------------------------------------------------------------------------
# 5. Stage-B agreement: preparation and the real-type leg selection.
# ---------------------------------------------------------------------------

_SOURCE_TYPES: list[tuple[str, pa.DataType, bool]] = [
    ("string", pa.string(), True),
    ("large_string", pa.large_string(), False),
    ("int64", pa.int64(), False),
    ("float64", pa.float64(), False),
    ("dictionary", pa.dictionary(pa.int32(), pa.string()), False),
]


def _typed_source(typ: pa.DataType) -> pa.Table:
    if pa.types.is_integer(typ) or pa.types.is_floating(typ):
        col = pa.array([1, 2, 1, 3]).cast(typ)
    else:
        col = pa.array(["a", "b", "a", "c"], pa.string()).cast(typ)
    return pa.table({"c": col, "p": pa.array([1, 2, 3, 4], pa.int64())})


def _run_typed(typ: pa.DataType, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, list[Any], int]:
    """Run the seeded categorical over a `typ` source; return (run, evidence, oracle calls)."""
    oracle_calls: list[int] = []
    real = _chunked_entry._oracle_route

    def counting(*a: Any, **k: Any) -> Any:
        oracle_calls.append(1)
        return real(*a, **k)

    monkeypatch.setattr(_chunked_entry, "_oracle_route", counting)
    ev: list[Any] = []
    run = run_one(
        make_config([_nd(), passthrough("p")]), [_typed_source(typ)], route_evidence_sink=ev
    )
    return run, ev, len(oracle_calls)


@NEEDS_COMPANION  # asserts the string source runs the native leg; companion-absent it downgrades to oracle (index_extension_unavailable), covered by test_companion_absent_run_matches_a_forced_oracle_run
@pytest.mark.parametrize(("case", "typ", "is_string"), _SOURCE_TYPES, ids=lambda c: str(c)[:14])
def test_the_two_stage_b_consumers_agree_on_the_source_type(
    case: str, typ: pa.DataType, is_string: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config([_nd(), passthrough("p")])
    table = _typed_source(typ)
    profile = first_chunk_profile(table, table=TABLE, engine_version=ENGINE_VERSION)
    plan = compile_plan(
        config, profile, decoy_engine_version=ENGINE_VERSION, no_profile=True, sources=NO_SOURCES
    )
    seeds = dict(next(ts for (n, ts) in plan.seed_envelope.per_table if n == TABLE).per_column)
    prepared = "c" in prepare_chunked_categoricals(seeds, table.schema)
    _run, ev, oracle_calls = _run_typed(typ, monkeypatch)
    assert prepared is is_string
    # Leg selection: the same source-type refinement picks the native kernel or the oracle.
    assert ev[0].native_admitted is is_string
    assert (oracle_calls == 0) is is_string


@pytest.mark.parametrize(
    ("case", "typ", "is_string"),
    [t for t in _SOURCE_TYPES if not t[2]],
    ids=lambda c: str(c)[:14],
)
def test_a_non_string_source_runs_the_chunked_oracle_leg_and_does_not_crash(
    case: str, typ: pa.DataType, is_string: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    run, ev, oracle_calls = _run_typed(typ, monkeypatch)
    assert oracle_calls == 1, "the non-string source must take the chunked-oracle leg"
    assert ev[0].native_admitted is False
    assert f"categorical_source_type_not_string:c:{typ}" in (ev[0].reroute_reason or "")
    assert ev[0].compiled_kernel_executed is False
    executed = {
        col["executed_backend"]
        for r in run.sink
        for col in r.quality_metrics["chunked_route"]["columns"]
        if col["column"] == "c"
    }
    # The oracle leg is a whole-frame draw. An int64 or string source is keyed through the compiled
    # index kernel when the companion is installed (the work site that drew), the pandas oracle
    # otherwise. A float or a dictionary has no native admission (the plan keeps native lanes to
    # their admitted source types), so it draws on the Python path and reports the pandas oracle,
    # for the reason the route gives: `categorical_source_type_not_string`.
    if pa.types.is_floating(typ) or pa.types.is_dictionary(typ):
        assert "categorical_source_type_not_string" in (ev[0].reroute_reason or "")
        assert executed == {"pandas_oracle"}
    else:
        assert executed == {"rust_pool_select" if COMPANION_PRESENT else "pandas_oracle"}
    assert {o.schema.field("c").type for o in run.out} == {pa.string()}
    # Reproducible: a second identical run draws the same categories.
    again, _ev, _calls = _run_typed(typ, monkeypatch)
    assert column_values(again.out, "c") == column_values(run.out, "c")


@pytest.mark.parametrize(
    "typ",
    [t[1] for t in _SOURCE_TYPES if not t[2]],
    ids=lambda c: str(c)[:14],
)
def test_a_non_string_source_oracle_leg_equals_the_forced_oracle_run(typ: pa.DataType) -> None:
    config = make_config([_nd(), passthrough("p")])
    table = _typed_source(typ)
    chunks = split(table, 3)
    routed = run_one(config, chunks)
    forced = run_one(
        make_config([_nd(), passthrough("p"), force_oracle(FORCE)]),
        [with_force(c) for c in chunks],
    )
    assert column_values(routed.out, "c") == column_values(forced.out, "c")


@pytest.mark.parametrize("typ", [pa.int64(), pa.large_string()], ids=["int64", "large_string"])
def test_the_deterministic_non_string_oracle_fallback_is_unchanged(typ: pa.DataType) -> None:
    ev: list[Any] = []
    run = run_one(
        make_config([cat_col(), passthrough("p")]), [_typed_source(typ)], route_evidence_sink=ev
    )
    assert run.ev[0].native_admitted is False
    assert f"categorical_source_type_not_string:c:{typ}" in (run.ev[0].reroute_reason or "")


# ---------------------------------------------------------------------------
# 5. The unified binding admits it; the shared admission gates stay closed.
# ---------------------------------------------------------------------------


def test_prepare_categorical_still_declines_non_deterministic() -> None:
    prepared, reason = prepare_categorical(
        "c", deterministic=False, namespace="ns", provider_config={"categories": ["A", "B"]}
    )
    assert prepared is None and reason is not None
    assert categorical_reason(reason, "c") == "categorical_not_deterministic:c"


# ---------------------------------------------------------------------------
# 4. `when:` rejected on the chunked route; FK-affected stays on the oracle.
# ---------------------------------------------------------------------------


# C8-iii-d-2: a closed-grammar `when:` is no longer vetoed at config time (it runs natively, or
# the per-chunk guard rejects a non-string target/reference at runtime); only a predicate OUTSIDE
# the closed grammar, whose references cannot be checked, is still refused at config time. The
# arithmetic `p + 1 > 2` is outside the grammar.
_OUTSIDE_GRAMMAR = "p + 1 > 2"


def test_a_seeded_categorical_with_a_closed_grammar_when_is_not_vetoed_at_config() -> None:
    # The config veto no longer fires; a numeric reference declines later, via the per-chunk guard
    # (covered in tests/native/test_c8_iii_d2_native_positional_when.py).
    assert _code([_nd(when="p > 1"), passthrough("p")]) is None


def test_a_deterministic_categorical_with_when_is_unaffected() -> None:
    assert _code([cat_col(when="p > 1"), passthrough("p")]) is None


def _fk_config() -> dict[str, Any]:
    parent = {"name": "parent", "columns": [{**hash_col("id", "ns_k"), "dtype": "string"}]}
    child = [{**hash_col("k", "ns_k"), "dtype": "string"}, _nd(), passthrough("p")]
    return make_config(
        child,
        extra_tables=[parent],
        relationships=[
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": TABLE, "columns": ["k"]}],
                "orphan_policy": "remap",
            }
        ],
    )


def _fk_source(n: int) -> pa.Table:
    return pa.table(
        {
            "k": pa.array([f"key{i}" for i in range(n)], pa.string()),
            "c": pa.array([f"v{i % 4}" for i in range(n)], pa.string()),
            "p": pa.array(list(range(n)), pa.int64()),
        }
    )


def test_an_fk_affected_seeded_categorical_stays_off_native_and_is_reproducible() -> None:
    config = _fk_config()
    table = _fk_source(40)
    small = run_one(config, split(table, 7))
    large = run_one(config, split(table, 40))
    again = run_one(config, split(table, 7))
    for run in (small, large, again):
        assert run.ev[0].native_admitted is False
        assert run.ev[0].reroute_reason == "fk_relationship_not_native_route"
        assert run.ev[0].compiled_kernel_executed is False
    got = column_values(small.out, "c")
    assert got == column_values(large.out, "c") == column_values(again.out, "c")
    assert len(set(got)) > 1


# ---------------------------------------------------------------------------
# 9. Deferred routes stay closed (the C1b-iii / C1b-iv boundary).
# ---------------------------------------------------------------------------


def test_the_out_of_core_veto_still_rejects_with_the_exact_code() -> None:

    from tests.unit.execution import test_c1b_i_route_regression as base

    plan, graph = base._fk_job(base._cat_seed())
    from decoy_engine.execution._runner import build_work_list, order_work
    from decoy_engine.execution.out_of_core._compat import check_out_of_core_compatibility

    work = order_work(build_work_list(plan, _REG), graph)
    compat = check_out_of_core_compatibility(plan, work, graph)
    assert not compat.accepted
    codes = {r.code for r in compat.rejections}
    assert "out_of_core_categorical_nondeterministic_unsupported" in codes
    assert any("C1b-iv" in r.message for r in compat.rejections)


# ---------------------------------------------------------------------------
# 10. Forced-oracle proof (C2 lesson): the oracle leg is the oracle, with its exact reason.
# ---------------------------------------------------------------------------


@NEEDS_COMPANION
def test_the_forced_oracle_leg_runs_the_seeded_column_on_the_oracle_with_the_exact_reason() -> None:
    chunks = [with_force(c) for c in split(source(["a", "b", "c", "a", "b"]), 2)]
    forced = run_one(make_config([_nd(), passthrough("p"), force_oracle(FORCE)]), chunks)
    assert forced.ev[0].native_admitted is False
    assert forced_reason(FORCE) in (forced.ev[0].reroute_reason or "")
    assert forced.ev[0].compiled_kernel_executed is False
    native = run_one(
        make_config([_nd(), passthrough("p")]), split(source(["a", "b", "c", "a", "b"]), 2)
    )
    assert native.ev[0].native_admitted is True
    assert column_values(native.out, "c") == column_values(forced.out, "c")


# ---------------------------------------------------------------------------
# Companion-absent: planned rust, executed on the oracle, byte-identical.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("weighted", [False, True], ids=["uniform", "weighted"])
def test_companion_absent_run_matches_a_forced_oracle_run(
    weighted: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution.native._crypto_ext import CryptoExtensionUnavailableError

    def _raise() -> Any:
        raise CryptoExtensionUnavailableError("index kernel unavailable for the test")

    monkeypatch.setattr(_dispatch, "load_compiled_index_kernel", _raise)
    chunks = split(source(["a", None, "b", None, None, None, "c", "d"]), 3)
    absent = run_one(make_config([_nd(weighted), passthrough("p")]), chunks)
    forced = run_one(
        make_config([_nd(weighted), passthrough("p"), force_oracle(FORCE)]),
        [with_force(c) for c in chunks],
    )
    assert absent.ev[0].native_admitted is False
    assert "index_extension_unavailable" in (absent.ev[0].reroute_reason or "")
    assert absent.ev[0].compiled_kernel_executed is False
    assert column_values(absent.out, "c") == column_values(forced.out, "c")
    assert {o.schema.field("c").type for o in absent.out} == {pa.string()}


def test_prepared_artifact_for_the_seeded_variant_carries_categories_and_cdf() -> None:
    from types import SimpleNamespace

    seed = SimpleNamespace(
        strategy="categorical",
        deterministic=False,
        namespace="ns",
        provider_config=(("categories", ("a", "b")),),
    )
    schema = pa.schema([("c", pa.string())])
    assert prepare_chunked_categoricals({"c": seed}, schema) == {
        "c": PreparedCategorical(("a", "b"), None, positional=True)
    }


# ---------------------------------------------------------------------------
# Units: the entry adapters only ever admit the seeded categorical strategy.
# ---------------------------------------------------------------------------


def _entry(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "x",
        "strategy": "categorical",
        "namespace": "ns",
        "provider_config": {"categories": ["a", "b"]},
    }
    return {**base, **kw}


def test_a_blank_when_does_not_trigger_the_when_rejection() -> None:
    from decoy_engine.execution._chunked_categorical import reject_nondeterministic_when

    reject_nondeterministic_when({"columns": [_entry(when="   ")]}, table=TABLE)
    reject_nondeterministic_when({"columns": [_entry(when="")]}, table=TABLE)


# MASK-VALUE-KEYED S2: a `when:`-gated categorical keeps the source value on the rows the gate
# leaves, so its source Arrow type must match the label kind. A parquet `large_string` source is
# refused (it used to run chunked under DUP-DEFECTS A15 AT-E3-2); a `string` source still runs.
@pytest.mark.parametrize("entry", ["run_mask_chunked", "run_mask_pipeline_chunked"])
def test_e3_large_string_when_is_refused_value_free_and_the_string_source_runs(
    entry: str, tmp_path: Any
) -> None:
    from decoy_engine import run_mask_chunked as _mc
    from decoy_engine import run_mask_pipeline_chunked as _mpc
    from decoy_engine.execution._errors import ExecutionError
    from tests.native.test_chunked_entry_values_schema import _full_frame

    run = _mc if entry == "run_mask_chunked" else _mpc
    when = {"when": "keep == 'A'"}
    cfg = make_config([{**_nd(), **when}, passthrough("keep")])

    def _src(typ: pa.DataType) -> pa.Table:
        return pa.table(
            {
                "c": pa.array(["a", "b", "a", "c", "b", "a"], pa.string()).cast(typ),
                "keep": pa.array(["A", "B", "A", "B", "A", "B"], pa.string()).cast(typ),
            }
        )

    def go(typ: pa.DataType) -> list[pa.Table]:
        table = _src(typ)
        return list(
            run(
                cfg,
                split(table, 2),
                table=TABLE,
                engine_version=ENGINE_VERSION,
                key_provider=key_provider(),
                **chunked_entry_kwargs(run, cfg, TABLE),
            )
        )

    with pytest.raises(ExecutionError) as caught:
        go(pa.large_string())
    assert caught.value.code == "gated_string_output_on_numeric_unsupported"
    message = str(caught.value)
    assert "large_string" in message
    for value in ("'a'", "'b'", "'c'", "'A'", "'B'"):
        assert value not in message.replace("'categorical'", "")
    got = go(pa.string())
    whole = _full_frame(cfg, pa.concat_tables(split(_src(pa.string()), 2)), tmp_path)
    merged = pa.concat_tables(got)
    assert {o.schema.field("c").type for o in got} == {pa.string()}
    assert whole.schema.field("c").type == whole.schema.field("keep").type == pa.string()
    for name in ("c", "keep"):
        assert merged.column(name).to_pylist() == whole.column(name).to_pylist()
