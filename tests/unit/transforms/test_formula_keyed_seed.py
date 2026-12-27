"""A mask `formula` that draws seeds each value from the mask key (EXPR-ENGINE P1, then MASK-VALUE-KEYED S5).

The draw is keyed by the source value: `derive(key, namespace, faker_key_bytes(value))` seeds one
`random.Random`, so a value gets the same draws in every row, order, subset, chunk and table. Every
key is a literal and every expected vector is a literal computed once from that reference
derivation. The scope is the written namespace, or `mask.formula`.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import logging
import random
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from decoy_engine import reasons
from decoy_engine.determinism import derive, strategy_root
from decoy_engine.execution import ExecutionError, PandasExecutionAdapter
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._strategies._formula import FormulaStrategyHandler
from decoy_engine.execution.native._determinism_protocol import provider_for
from decoy_engine.expressions import MASK_DRAW_NAMES, formula_draws, parse_formula
from decoy_engine.generation.pool import faker_key_bytes
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.keyprovider import KeyedStrategyRequiresSecret, SecretKeyProvider
from decoy_engine.secret_providers import (
    secret_requirements_for_config,
    secret_requirements_for_plan,
)
from decoy_engine.secret_providers._requirements import column_is_keyed
from decoy_engine.transforms.formula import FormulaStrategy, value_seeds
from tests._refusal_text import assert_summary_text
from tests.unit.execution import _c5c_a_support as sup

KEY_A = bytes(range(32))
SECRET_A = b"expr-p1-secret-key-A-0123456789ab"
SECRET_B = b"expr-p1-secret-key-B-0123456789ab"
NOISE = "value + randint(0, 10**6)"
GAUSS = "round(gauss(0, 1), 6)"

NS = "mask.formula"  # the scope of a formula that writes no namespace

# Literal vectors, computed once from the reference derivation (see module docstring).
HANDLER_A = [
    904836,
    478930,
    345563,
    516810,
    802249,
    194480,
    758854,
    141133,
]  # NOISE over 0..7, key A
PIPE_A = [
    911819,
    188775,
    120787,
    828527,
    52138,
    639255,
    505890,
    616854,
]  # NOISE over 0..7, SECRET_A
CAT_A = ["a344224", "a344224", None, "b628017", "a344224"]  # AT-16 under key A


def _rng(key: bytes, value: Any, namespace: str = NS) -> random.Random:
    """The reference draw: `random.Random` seeded by `derive(key, namespace, key bytes of value)`."""
    digest = derive(key, namespace, faker_key_bytes(value))
    return random.Random(int.from_bytes(digest, "big"))


def _provider(secret: bytes) -> SecretKeyProvider:
    return SecretKeyProvider(secret, key_version="v1")


def _plan(
    formula: str,
    *,
    column: str = "c",
    when: str | None = None,
    table: str = "t",
    namespace: str | None = None,
) -> Any:
    seed = dataclasses.replace(
        sup.seed_of("formula", when=when, formula=formula), namespace=namespace
    )
    return sup.plan_of({column: seed, "g": sup.seed_of("passthrough")}, table=table)


def _pipe(
    cells: list[Any],
    formula: Any,
    secret: bytes | None = SECRET_A,
    *,
    table: str = "t",
    gate: list[int] | None = None,
    when: str | None = None,
    row_offset: int = 0,
    namespace: str | None = None,
) -> list[Any]:
    tbl = pa.table({"c": cells, "g": pa.array(gate or [0] * len(cells), type=pa.int64())})
    result = PandasExecutionAdapter().run(
        _plan(formula, when=when, table=table, namespace=namespace),
        {table: tbl},
        registry=sup.REG,
        relationship_graph=sup.GRAPH,
        namespace_registry=sup.NS,
        key_provider=_provider(secret) if secret is not None else None,
        row_offset=row_offset,
    )
    return sup.column(result, "c", table)


def _ctx(mask_key: bytes | None, *, table: str = "t", row_offset: int = 0) -> StrategyContext:
    return StrategyContext(
        registry=sup.REG,
        pool_cache=PoolCache(),
        relationship_graph=sup.GRAPH,
        namespace_registry=sup.NS,
        job_seed=sup.SEED,
        mask_key=mask_key or b"",
        current_table=table,
        row_offset=row_offset,
    )


def _handler(
    cells: list[Any], formula: str, key: bytes | None, *, row_offset: int = 0
) -> list[Any]:
    df = pd.DataFrame({"c": cells})
    out, _ = FormulaStrategyHandler().run(
        df, "c", sup.seed_of("formula", formula=formula), _ctx(key, row_offset=row_offset)
    )
    return out["c"].tolist()


# AT-1 ----------------------------------------------------------------------------------------
def test_different_keys_give_different_draws() -> None:
    a = _pipe(list(range(8)), NOISE, SECRET_A)
    b = _pipe(list(range(8)), NOISE, SECRET_B)
    assert sum(x != y for x, y in zip(a, b, strict=True)) >= 7


# AT-2 ----------------------------------------------------------------------------------------
def test_one_key_gives_the_same_draws_and_the_literal_vector() -> None:
    first = _pipe(list(range(8)), NOISE, SECRET_A)
    random.seed(12345)
    for _ in range(200):
        random.random()
    second = _pipe(list(range(8)), NOISE, SECRET_A)
    assert first == second == PIPE_A
    assert _handler(list(range(8)), NOISE, KEY_A) == HANDLER_A


def test_one_value_gets_one_draw_in_every_row() -> None:
    out = _pipe([5, 6, 5, 5, 6], NOISE)
    assert out[0] == out[2] == out[3]
    assert out[1] == out[4]
    assert out[0] != out[1]
    assert out[0] == 5 + _rng(sup_mask_key(), 5).randint(0, 10**6)


def sup_mask_key() -> bytes:
    """The key the pipeline hands `formula`: its root of SECRET_A's mask key."""
    return strategy_root(_provider(SECRET_A).mask_key(), "formula")


def test_the_draw_keys_on_the_value_not_the_row() -> None:
    cells = [3, 1, 4, 1, 5, 9, 2, 6]
    whole = _pipe(cells, NOISE)
    by_value = dict(zip(cells, whole, strict=True))
    assert _pipe(list(reversed(cells)), NOISE) == list(reversed(whole))
    assert _pipe(cells[2:6], NOISE) == whole[2:6]
    assert _pipe([9], NOISE) == [by_value[9]]
    assert _pipe(cells, NOISE, table="other") == whole


def test_a_text_value_and_the_same_digits_as_a_number_are_two_keys() -> None:
    formula = "randint(0, 10**9)"
    as_text, as_int = _pipe(["7"], formula)[0], _pipe([7], formula)[0]
    assert as_text != as_int
    assert _pipe([7.0], formula) == [as_int]  # an integral float keys as the integer


def test_the_written_namespace_is_the_scope() -> None:
    formula = "randint(0, 10**9)"
    default = _pipe([4], formula)
    written = _pipe([4], formula, namespace="shared_scope")
    assert written != default
    assert written == [_rng(sup_mask_key(), 4, "shared_scope").randint(0, 10**9)]
    assert default == [_rng(sup_mask_key(), 4).randint(0, 10**9)]


def test_value_seeds_is_one_seed_per_source_in_order() -> None:
    sources = [faker_key_bytes(v) for v in (0, "a", 2.5)]
    got = list(value_seeds(KEY_A, "ns", sources))
    assert got == [int.from_bytes(derive(KEY_A, "ns", b), "big") for b in sources]
    assert len(set(got)) == 3
    assert list(value_seeds(KEY_A, "ns", sources[:1])) == got[:1]
    assert list(value_seeds(KEY_A, "other", sources[:1])) != got[:1]


# AT-3 ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "formula",
    [
        "value + randint(0, 1000)",
        "value if value > 2 else randint(0, 9)",
        f"value + {GAUSS}",
        f"value if value > 2 else {GAUSS}",
    ],
)
def test_a_neighbouring_null_does_not_move_a_value(formula: str) -> None:
    full = _pipe([1, 2, 3, 4, 5], formula)
    holes = _pipe([1, None, 3, None, 5], formula)
    for r in (0, 2, 4):
        assert full[r] == holes[r]
    assert holes[1] is None
    assert holes[3] is None


def test_a_branch_that_skips_the_draw_does_not_shift_later_rows() -> None:
    branching = _pipe([2, 1, 4, 1, 6], "value + randint(0, 1000) if value % 2 == 0 else value")
    always = _pipe([2, 3, 4, 5, 6], "value + randint(0, 1000)")
    for r in (0, 2, 4):
        assert branching[r] == always[r]
    assert branching[1] == 1
    assert branching[3] == 1


# AT-4 ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("formula", [NOISE, GAUSS])
def test_split_equals_whole(formula: str) -> None:
    cells = list(range(10))
    whole = _handler(cells, formula, KEY_A)
    left = _handler(cells[:5], formula, KEY_A, row_offset=0)
    right = _handler(cells[5:], formula, KEY_A, row_offset=5)
    assert left + right == whole


# AT-5 ----------------------------------------------------------------------------------------
def _three_table_run(n: int, null_at: set[int], gate_rows: set[int], *, sequential: bool) -> Any:
    names = ("a", "b", "c3")
    tables: dict[str, pa.Table] = {}
    per_table: list[Any] = []
    shapes: dict[Any, Any] = {}
    for name in names:
        cells = [None if i in null_at else i for i in range(n)]
        gate = [1 if i in gate_rows else 0 for i in range(n)]
        tables[name] = pa.table({"c": cells, "g": pa.array(gate, type=pa.int64())})
        one = _plan(NOISE, when="g == 1", table=name)
        per_table.append(one.seed_envelope.per_table[0])
        shapes.update(one.column_shapes)
    merged = sup.plan_of({}, table="x")
    merged.seed_envelope = type(merged.seed_envelope)(job_seed=sup.SEED, per_table=tuple(per_table))
    merged.column_shapes = shapes
    adapter = PandasExecutionAdapter()
    kw: dict[str, Any] = {
        "registry": sup.REG,
        "relationship_graph": sup.GRAPH,
        "namespace_registry": sup.NS,
        "key_provider": _provider(SECRET_A),
    }
    if sequential:
        res = adapter.run_sequential(merged, lambda t: tables[t], config={}, **kw)
    else:
        res = adapter.run(merged, tables, **kw)
    return {name: sup.column(res, "c", name) for name in names}


@settings(
    max_examples=25,
    deadline=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    n=st.integers(min_value=1, max_value=12),
    nulls=st.sets(st.integers(min_value=0, max_value=11)),
    gate=st.sets(st.integers(min_value=0, max_value=11)),
)
def test_route_parity_full_frame_and_sequential(n: int, nulls: set[int], gate: set[int]) -> None:
    full = _three_table_run(n, nulls, gate, sequential=False)
    seq = _three_table_run(n, nulls, gate, sequential=True)
    assert full == seq


# AT-6 ----------------------------------------------------------------------------------------
def _cfg(formula: Any, *, nested: bool = False) -> dict[str, Any]:
    col: dict[str, Any] = {
        "name": "c",
        "strategy": "formula",
        "provider_config": {"formula": formula},
    }
    if nested:
        col = {
            "name": "c",
            "strategy": "nested",
            "provider_config": {
                "target": "$.v",
                "strategy": "formula",
                "strategy_config": {"formula": formula},
            },
        }
    return {"tables": [{"name": "t", "columns": [col]}]}


@pytest.mark.no_default_secret
def test_a_drawing_formula_without_a_secret_is_refused() -> None:
    assert secret_requirements_for_config(_cfg("value + randint(1, 2)")) != ()
    assert secret_requirements_for_config(_cfg("value + randint(1, 2)", nested=True)) != ()
    assert secret_requirements_for_config(_cfg("value.upper()")) == ()
    assert secret_requirements_for_config(_cfg("value.upper()", nested=True)) == ()
    assert secret_requirements_for_plan(_plan("value + randint(1, 2)")) != ()
    assert secret_requirements_for_plan(_plan("value.upper()")) == ()
    with pytest.raises(KeyedStrategyRequiresSecret) as caught:
        _pipe([1, 2], "value + randint(1, 2)", None)
    assert caught.value.code == reasons.runtime.KEYED_STRATEGY_REQUIRES_SECRET
    assert _pipe(["a", "b"], "value.upper()", None) == ["A", "B"]


# AT-7 ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", [None, b"12345678", bytes(31)])
def test_direct_apply_needs_a_32_byte_key(key: bytes | None) -> None:
    with pytest.raises(KeyedStrategyRequiresSecret):
        FormulaStrategy().apply(
            pd.Series([1, 2]),
            {"formula": "randint(1, 9)", "column": "c"},
            draw_key=key,
            namespace=NS,
        )
    plain = FormulaStrategy().apply(
        pd.Series(["a"]), {"formula": "value.upper()", "column": "c"}, draw_key=key
    )
    assert plain.tolist() == ["A"]


def test_handler_with_a_default_context_is_refused_and_writes_nothing() -> None:
    df = pd.DataFrame({"c": [1, 2]})
    with pytest.raises(KeyedStrategyRequiresSecret):
        FormulaStrategyHandler().run(
            df, "c", sup.seed_of("formula", formula="randint(1, 9)"), _ctx(None)
        )
    assert df["c"].tolist() == [1, 2]
    assert _handler(["a"], "value.upper()", None) == ["A"]


# AT-8 ----------------------------------------------------------------------------------------
_CALLS = {
    "randint": "randint(1, 2)",
    "choice": "choice([1, 2])",
    "random": "random()",
    "gauss": "gauss(0, 1)",
}
_INDIRECT = "min([[1, 2], [3, 4]], key=choice)[0]"


def test_draw_names_are_the_four_bindings() -> None:
    assert set(MASK_DRAW_NAMES) == set(_CALLS)


@pytest.mark.parametrize(
    ("formula", "draws"),
    [(f"value + {c}", True) for c in _CALLS.values()]
    + [(_INDIRECT, True), ("value.upper()", False), ("len(value)", False)],
)
def test_one_predicate_everywhere(formula: str, draws: bool) -> None:
    tree = parse_formula(formula)
    assert tree is not None
    assert formula_draws(tree) is draws
    keyed = column_is_keyed(
        "formula", deterministic=False, vault=False, provider_config={"formula": formula}
    )
    assert keyed is draws
    assert bool(secret_requirements_for_plan(_plan(formula))) is draws


# AT-9 ----------------------------------------------------------------------------------------
@pytest.mark.no_default_secret
@pytest.mark.parametrize("formula", ["value +", 5, None, "[randint][0](1, 2)"])
def test_unusable_formula_is_unkeyed_and_refused_by_p2(formula: Any) -> None:
    for nested in (False, True):
        assert secret_requirements_for_config(_cfg(formula, nested=nested)) == ()
    cfg = _cfg("value +", nested=True)
    cfg["tables"][0]["columns"][0]["provider_config"]["strategy_config"] = "not-a-dict"
    assert secret_requirements_for_config(cfg) == ()
    with pytest.raises(ExecutionError) as caught:
        _pipe([1], formula, None)
    expected = {reasons.runtime.MASK_FORMULA_INVALID, reasons.runtime.MASK_FORMULA_MISSING}
    assert caught.value.code in expected
    if isinstance(formula, str):
        assert caught.value.code == reasons.runtime.MASK_FORMULA_INVALID


# AT-10 ---------------------------------------------------------------------------------------
def test_nested_columns_share_the_formula_scope() -> None:
    nested = {
        "target": "$.v",
        "strategy": "formula",
        "strategy_config": {"formula": "value + randint(0, 10**6)"},
    }
    seed = dataclasses.replace(sup.seed_of("nested"), provider_config=tuple(nested.items()))
    plan = sup.plan_of({"n1": seed, "n2": seed})
    cells = [json.dumps({"v": 0})] * 3
    result = PandasExecutionAdapter().run(
        plan,
        {"t": pa.table({"n1": cells, "n2": cells})},
        registry=sup.REG,
        relationship_graph=sup.GRAPH,
        namespace_registry=sup.NS,
        key_provider=_provider(SECRET_A),
    )
    got = {n: [json.loads(v)["v"] for v in sup.column(result, n)] for n in ("n1", "n2")}
    # Neither the column nor the rule index enters the identity: one value, one draw.
    assert got["n1"] == got["n2"]
    assert len(set(got["n1"])) == 1
    assert got["n1"][0] == _rng(sup_mask_key(), 0).randint(0, 10**6)


# AT-11 ---------------------------------------------------------------------------------------
def test_the_table_is_not_part_of_the_identity() -> None:
    assert _pipe(list(range(6)), NOISE, table="a") == _pipe(list(range(6)), NOISE, table="b")


# AT-12 ---------------------------------------------------------------------------------------
def test_errors_stay_value_free(caplog: pytest.LogCaptureFixture) -> None:
    canary = "CANARY-7731"
    with caplog.at_level(logging.DEBUG), pytest.raises(ExecutionError) as caught:
        FormulaStrategy().apply(
            pd.Series(["1", canary]),
            {"formula": "int(value) + randint(0, 9)", "column": "c"},
            table="t",
            draw_key=KEY_A,
            namespace=NS,
        )
    assert caught.value.code == reasons.runtime.MASK_FORMULA_EVALUATION_FAILED
    assert_summary_text(caught.value)
    assert canary not in str(caught.value)
    assert canary not in caplog.text


# AT-13 ---------------------------------------------------------------------------------------
def test_a_gate_does_not_move_the_selected_rows() -> None:
    cells = [10, 11, 12, 13, 14]
    ungated = _pipe(cells, NOISE)
    gated = _pipe(cells, NOISE, gate=[0, 1, 0, 1, 0], when="g == 1")
    assert gated[1] == ungated[1]
    assert gated[3] == ungated[3]
    assert gated[0] == 10
    assert gated[2] == 12


# AT-16 ---------------------------------------------------------------------------------------
def test_a_categorical_draws_per_value_and_keeps_its_null() -> None:
    formula = "value + str(randint(0, 10**6))"
    rule = {"formula": formula, "column": "c"}
    kw: dict[str, Any] = {"table": "t", "draw_key": KEY_A, "namespace": NS}
    cells = ["a", "a", None, "b", "a"]
    cat = pd.Series(pd.Categorical(cells, categories=["a", "b", "unused"]))
    out = FormulaStrategy().apply(cat, rule, **kw).tolist()
    assert [None if pd.isna(v) else v for v in out] == CAT_A
    assert pd.isna(out[2])
    assert out[0] == out[1] == out[4]
    assert out[0] != out[3]
    as_object = FormulaStrategy().apply(pd.Series(cells, dtype=object), rule, **kw).tolist()
    assert [None if pd.isna(v) else v for v in as_object] == CAT_A


# AT-17 ---------------------------------------------------------------------------------------
def test_python_scalars_do_not_wrap() -> None:
    col = pd.Series([2**63 - 1], dtype="int64")
    out = FormulaStrategy().apply(
        col,
        {"formula": "str(value + randint(1, 1))", "column": "c"},
        draw_key=KEY_A,
        namespace=NS,
    )
    assert out.tolist() == ["9223372036854775808"]


# Follow-up cases ------------------------------------------------------------------------------
BIG = 2**53 + 1  # a float64 cannot hold it


def test_an_exact_integer_draw_survives_a_null_neighbour() -> None:
    formula = f"randint({BIG}, {BIG})"
    rule = {"formula": formula, "column": "c"}
    kw: dict[str, Any] = {"draw_key": KEY_A, "namespace": NS}
    alone = FormulaStrategy().apply(pd.Series(["x"], dtype=object), rule, **kw).tolist()
    beside_null = FormulaStrategy().apply(pd.Series(["x", None], dtype=object), rule, **kw).tolist()
    assert alone == [BIG]
    assert beside_null[0] == BIG
    assert pd.isna(beside_null[1])
    whole = _handler(["x", None, "y", None], formula, KEY_A)
    left = _handler(["x", None], formula, KEY_A, row_offset=0)
    right = _handler(["y", None], formula, KEY_A, row_offset=2)
    assert [whole[0], whole[2]] == [BIG, BIG] == [left[0], right[0]]


def test_an_exact_integer_draw_survives_a_float_neighbour() -> None:
    # A float in the same batch must not round the integer either.
    formula = f"randint({BIG}, {BIG}) if value else 0.5"
    kw: dict[str, Any] = {"draw_key": KEY_A, "namespace": NS}
    rule = {"formula": formula, "column": "c"}
    alone = FormulaStrategy().apply(pd.Series([True], dtype=object), rule, **kw).tolist()
    mixed = FormulaStrategy().apply(pd.Series([True, False], dtype=object), rule, **kw).tolist()
    assert alone == [BIG]
    assert mixed == [BIG, 0.5]
    assert type(mixed[0]) is int


def test_a_small_integer_draw_writes_the_same_text_beside_a_null() -> None:
    # `7` beside a null must not become `7.0` in the written output.
    rule = {"formula": "randint(7, 7)", "column": "c"}
    kw: dict[str, Any] = {"draw_key": KEY_A, "namespace": NS}

    def first_csv_row(cells: list[Any]) -> str:
        out = FormulaStrategy().apply(pd.Series(cells, dtype=object), rule, **kw)
        return str(out.to_csv(index=False, header=False).splitlines()[0])

    assert first_csv_row(["x"]) == first_csv_row(["x", None]) == "7"


def test_a_drawing_formula_that_returns_a_list_runs() -> None:
    # The null check looks at scalars only: a list result has no single truth value.
    rule = {"formula": "[randint(1, 6), randint(1, 6)]", "column": "c"}
    kw: dict[str, Any] = {"draw_key": KEY_A, "namespace": NS}
    out = FormulaStrategy().apply(pd.Series(["x", None], dtype=object), rule, **kw).tolist()
    assert isinstance(out[0], list) and len(out[0]) == 2
    assert pd.isna(out[1])


class _Provider:
    key_version = "v1"

    def __init__(self, key: bytes) -> None:
        self._key = key

    def mask_key(self) -> bytes:
        return self._key


# The mask root is reduced to 32 bytes with HMAC-SHA256 keyed by the root over a fixed label.
ROOT64_VECTOR = [66409, 663780, 514210, 905687, 36473]


@pytest.mark.no_default_secret
def test_a_custom_provider_with_a_64_byte_root_runs() -> None:
    cells = list(range(5))
    tbl = pa.table({"c": cells, "g": pa.array([0] * 5, type=pa.int64())})
    result = PandasExecutionAdapter().run(
        _plan(NOISE),
        {"t": tbl},
        registry=sup.REG,
        relationship_graph=sup.GRAPH,
        namespace_registry=sup.NS,
        key_provider=_Provider(b"K" * 64),
    )
    assert sup.column(result, "c", "t") == ROOT64_VECTOR
    # The long root becomes the 32-byte `formula` root, and the draw uses it as it is.
    root = strategy_root(b"K" * 64, "formula")
    assert len(root) == 32
    assert [i + _rng(root, i).randint(0, 10**6) for i in cells] == ROOT64_VECTOR


@pytest.mark.parametrize("width", [8, 31])
def test_the_reference_provider_refuses_a_short_key(width: int) -> None:
    p = provider_for("mask.formula")
    with pytest.raises(KeyedStrategyRequiresSecret):
        p.value_seed(bytes(width), NS, faker_key_bytes(0))
    with pytest.raises(KeyedStrategyRequiresSecret):
        p.partitioned_draw(bytes(width), NS, faker_key_bytes(0))


def test_32_byte_keys_are_not_reduced() -> None:
    p = provider_for("mask.formula")
    assert p.partitioned_draw(KEY_A, NS, faker_key_bytes(1_000_003)) == 0.949549597600024
    assert p.partitioned_draw(KEY_A, "ns-x", faker_key_bytes(1_000_003)) == 0.03228090319728838


@pytest.mark.parametrize("repeat", [1, 2])
def test_the_formula_is_parsed_once_cold_and_warm(
    monkeypatch: pytest.MonkeyPatch, repeat: int
) -> None:
    formula = "int(value) + 12345"
    parsed: list[str] = []
    real = ast.parse

    def spy(source: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(source, str) and source.strip() == formula:
            parsed.append(source)
        return real(source, *args, **kwargs)

    monkeypatch.setattr(ast, "parse", spy)
    for _ in range(repeat):
        parsed.clear()
        _pipe(["1", "2", "3"], formula, None)
        assert len(parsed) == 1
