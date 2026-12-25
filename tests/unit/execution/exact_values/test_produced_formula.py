"""A formula result keeps its exact integers beside a missing cell (EXACT-PRODUCED-INTS E7).

Each physical row is evaluated once from its original Python scalar. The results go through the
exact-value leaf before any Series exists, so a large integer next to a null is `Int64` (or
`UInt64`), never a float64 that rounds it. The per-value seed schedule of MASK-VALUE-KEYED S5 is
unchanged: one source value gets one draw in any row order, so a reordered or subset frame
reproduces the same draw for the same value. All values are synthetic.

The source integers are small (exact as floats), so the tests run whatever width the public
ingress gives them; only the formula result is large.
"""

from __future__ import annotations

import random
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.determinism import derive
from decoy_engine.execution import ExecutionError
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._strategies._formula import FormulaStrategyHandler
from decoy_engine.generation.pool import faker_key_bytes
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.transforms.formula import FormulaStrategy
from tests._refusal_text import assert_summary_text
from tests.unit.execution import _c5c_a_support as sup

BIG = 2**53 + 1
KEY = bytes(range(32))
NS = "mask.formula"
BIG_FORMULA = "int(value) + 9007199254740992"


def _apply(cells: Any, formula: str, **kw: Any) -> pd.Series:
    return FormulaStrategy().apply(cells, {"formula": formula, "column": "c"}, **kw)


def _ctx(*, row_offset: int = 0) -> StrategyContext:
    return StrategyContext(
        registry=sup.REG,
        pool_cache=PoolCache(),
        relationship_graph=sup.GRAPH,
        namespace_registry=sup.NS,
        job_seed=sup.SEED,
        mask_key=KEY,
        current_table="t",
        row_offset=row_offset,
    )


def _handler(df: pd.DataFrame, formula: str) -> pd.Series:
    out, _ = FormulaStrategyHandler().run(
        df.copy(), "c", sup.seed_of("formula", formula=formula), _ctx()
    )
    return out["c"]


def _ints(series: pd.Series) -> list[Any]:
    return [None if pd.isna(v) else int(v) for v in series]


def _public(cells: list[Any], formula: str, *, gate: list[int] | None = None) -> pa.Table:
    when = "g == 1" if gate else None
    seeds = {
        "c": sup.seed_of("formula", when=when, formula=formula),
        "g": sup.seed_of("passthrough"),
    }
    table = pa.table(
        {"c": cells, "g": pa.array(gate or [0] * len(cells), type=pa.int64())},
    )
    return sup.run(sup.plan_of(seeds), table).outputs["t"]


# --- no-draw path ----------------------------------------------------------------------------


def test_a_large_result_beside_a_null_stays_exact_without_draws() -> None:
    out = _apply(pd.Series(pd.array([1, None, 3], dtype="Int64")), BIG_FORMULA)
    assert str(out.dtype) == "Int64"
    assert _ints(out) == [BIG, None, BIG + 2]


def test_an_unsigned_result_past_int64_beside_a_null_is_uint64() -> None:
    out = _apply(pd.Series(pd.array([1, None], dtype="Int64")), "int(value) + 9223372036854775812")
    assert str(out.dtype) == "UInt64"
    assert _ints(out) == [2**63 + 5, None]


def test_a_null_free_result_is_a_plain_int64() -> None:
    out = _apply(pd.Series([1, 2, 3]), BIG_FORMULA)
    assert out.dtype == "int64"
    assert out.tolist() == [BIG, BIG + 1, BIG + 2]


def test_the_expression_index_and_name_survive() -> None:
    src = pd.Series(pd.array([1, None, 3], dtype="Int64"), index=[7, 7, 9], name="orig")
    out = _apply(src, BIG_FORMULA)
    assert list(out.index) == [7, 7, 9]
    assert out.name == "orig"
    assert _ints(out) == [BIG, None, BIG + 2]


def test_a_small_integer_beside_a_float_is_float64_as_before_without_draws() -> None:
    out = _apply(pd.Series([1, 2], dtype=object), "7 if value == 1 else 0.5")
    assert out.dtype == "float64"
    assert out.tolist() == [7.0, 0.5]


def test_a_large_integer_beside_a_float_stays_an_exact_object_without_draws() -> None:
    out = _apply(pd.Series([1, 2], dtype=object), f"{BIG} if value == 1 else 0.5")
    assert out.dtype == object
    assert out.tolist() == [BIG, 0.5]
    assert type(out.tolist()[0]) is int


def test_a_small_integer_beside_a_float_stays_object_with_draws() -> None:
    # S5 kept this rule: a row writes the same text, `7` not `7.0`, in any batch.
    out = _apply(
        pd.Series([1, 2], dtype=object),
        "randint(7, 7) if value == 1 else 0.5",
        draw_key=KEY,
        namespace=NS,
    )
    assert out.dtype == object
    assert out.tolist() == [7, 0.5]
    assert type(out.tolist()[0]) is int


def test_a_mixed_exact_result_stringifies_exactly() -> None:
    out = _apply(pd.Series([1, 2], dtype=object), f"{BIG} if value == 1 else 'x'")
    assert out.dtype == object
    assert [str(v) for v in out] == [str(BIG), "x"]


def test_a_list_valued_cell_is_a_value_not_a_missing_cell() -> None:
    src = pd.Series([[1, 2], None, [3]], dtype=object)
    out = _apply(src, "len(value)")
    assert _ints(out) == [2, None, 1]
    assert str(out.dtype) == "Int64"


def test_a_categorical_source_is_evaluated_once_per_row() -> None:
    cat = pd.Series(pd.Categorical([1, 1, None, 3, 1], categories=[1, 3, 9]))
    out = _apply(cat, BIG_FORMULA)
    assert _ints(out) == [BIG, BIG, None, BIG + 2, BIG]


def test_a_failing_categorical_row_refuses_with_the_fixed_text() -> None:
    # The row number reaches only the dropped detail text; the refusal keeps code and summary.
    cat = pd.Series(pd.Categorical(["1", "1", "x", "1"]))
    with pytest.raises(ExecutionError) as caught:
        _apply(cat, "int(value)", table="t", row_numbers=[10, 11, 12, 13])
    assert caught.value.code == reasons.runtime.MASK_FORMULA_EVALUATION_FAILED
    assert_summary_text(caught.value)


# --- draw path -------------------------------------------------------------------------------


def _reference_draw(value: Any, lo: int, hi: int) -> int:
    seed = int.from_bytes(derive(KEY, NS, faker_key_bytes(value)), "big")
    return random.Random(seed).randint(lo, hi)


def test_a_drawn_large_result_beside_a_null_stays_exact() -> None:
    out = _apply(
        pd.Series(pd.array([5, None, 7], dtype="Int64")),
        f"randint({BIG}, {BIG})",
        draw_key=KEY,
        namespace=NS,
    )
    assert str(out.dtype) == "Int64"
    assert _ints(out) == [BIG, None, BIG]


def test_fixed_draw_vectors_follow_the_value_not_the_row_order() -> None:
    formula = f"value + randint(0, 10**6) + {2**53}"
    values = [4, 9, 4, 11]
    whole = _apply(pd.Series(values), formula, draw_key=KEY, namespace=NS).tolist()
    assert whole == [v + 2**53 + _reference_draw(v, 0, 10**6) for v in values]
    reordered = _apply(pd.Series(values[::-1]), formula, draw_key=KEY, namespace=NS).tolist()
    assert reordered == whole[::-1]
    subset = _apply(pd.Series([11, 4]), formula, draw_key=KEY, namespace=NS).tolist()
    assert subset == [whole[3], whole[0]]


def test_the_draw_follows_the_value_beside_a_null_that_moves() -> None:
    formula = f"value + randint(0, 10**6) + {2**53}"
    src = pd.Series(pd.array([None, 4, 9], dtype="Int64"))
    shifted = pd.Series(pd.array([4, None, 9], dtype="Int64"))
    first = _apply(src, formula, draw_key=KEY, namespace=NS)
    second = _apply(shifted, formula, draw_key=KEY, namespace=NS)
    assert _ints(first)[1:] == [_ints(second)[0], _ints(second)[2]]


def test_a_draw_on_a_repeating_categorical_is_one_draw_per_value() -> None:
    cat = pd.Series(pd.Categorical([4, 9, 4, None, 9], categories=[4, 9, 12]))
    out = _apply(cat, f"value + randint(0, 10**6) + {2**53}", draw_key=KEY, namespace=NS)
    ints = _ints(out)
    assert ints[0] == ints[2] == 4 + 2**53 + _reference_draw(4, 0, 10**6)
    assert ints[1] == ints[4] == 9 + 2**53 + _reference_draw(9, 0, 10**6)
    assert ints[3] is None


# --- handler and public routes ----------------------------------------------------------------


def test_the_handler_keeps_a_large_result_beside_a_null() -> None:
    df = pd.DataFrame({"c": pd.array([1, None, 3], dtype="Int64")}, index=[5, 5, 6])
    out = _handler(df, BIG_FORMULA)
    assert str(out.dtype) == "Int64"
    assert _ints(out) == [BIG, None, BIG + 2]


def test_the_handler_assigns_by_position_not_label() -> None:
    df = pd.DataFrame({"c": pd.array([1, 2, 3], dtype="Int64")}, index=[2, 1, 2])
    assert _ints(_handler(df, BIG_FORMULA)) == [BIG, BIG + 1, BIG + 2]


def test_a_public_whole_run_delivers_the_exact_integers() -> None:
    out = _public([1, None, 3], BIG_FORMULA)
    assert out.schema.field("c").type == pa.int64()
    assert out.column("c").to_pylist() == [BIG, None, BIG + 2]


def test_a_public_gated_run_delivers_exact_results_and_keeps_retained_rows() -> None:
    out = _public([1, None, 3, 4], BIG_FORMULA, gate=[1, 1, 0, 1])
    assert out.schema.field("c").type == pa.int64()
    assert out.column("c").to_pylist() == [BIG, None, 3, BIG + 3]


# --- unchanged shapes: categorical schema and empty dtype -------------------------------------


def test_a_public_identity_over_dictionary_strings_keeps_the_dictionary_type() -> None:
    source = pa.array(["x", "y", "x", None]).dictionary_encode()
    field = _public(source, "value").schema.field("c")
    assert pa.types.is_dictionary(field.type)


def test_a_one_to_one_formula_keeps_codes_and_category_order() -> None:
    cat = pd.Series(pd.Categorical(["b", "a", "b", None], categories=["b", "a", "unused"]))
    out = _apply(cat, "value + '!'")
    assert isinstance(out.dtype, pd.CategoricalDtype)
    assert list(out.cat.categories) == ["b!", "a!", "unused!"]
    assert out.tolist()[:3] == ["b!", "a!", "b!"]
    assert pd.isna(out.tolist()[3])


def test_a_public_one_to_one_formula_delivers_the_mapped_dictionary_in_order() -> None:
    source = pa.DictionaryArray.from_arrays(
        pa.array([0, 1, 0], type=pa.int8()), pa.array(["b", "a"])
    )
    got = _public(source, "value + '!'").column("c").combine_chunks()
    assert pa.types.is_dictionary(got.type)
    assert got.dictionary.to_pylist() == ["b!", "a!"]
    assert got.to_pylist() == ["b!", "a!", "b!"]


def test_a_many_to_one_formula_over_a_categorical_is_not_categorical() -> None:
    # Two categories map to one result, so the parent's map gave a plain column too.
    cat = pd.Series(pd.Categorical(["a", "b", "a"]))
    out = _apply(cat, "'k'")
    assert not isinstance(out.dtype, pd.CategoricalDtype)
    assert out.tolist() == ["k", "k", "k"]


def test_an_empty_nullable_integer_column_is_object_without_draws() -> None:
    # What the parent returned; no produced integer exists to repair here.
    out = _apply(pd.Series([], dtype="Int64"), "value")
    assert out.dtype == object


def test_an_empty_plain_column_keeps_its_dtype_without_draws() -> None:
    assert _apply(pd.Series([], dtype="int64"), "value").dtype == "int64"
    assert _apply(pd.Series([], dtype="float64"), "value").dtype == "float64"


def test_an_empty_column_with_draws_is_object() -> None:
    out = _apply(pd.Series([], dtype="Int64"), "randint(1, 2)", draw_key=KEY, namespace=NS)
    assert out.dtype == object


def test_a_two_to_the_63_result_is_uint64_and_a_public_inexact_mix_is_refused() -> None:
    out = _apply(pd.Series([1, 2]), "int(value) + 9223372036854775807")
    assert out.dtype == "uint64"
    with pytest.raises(ExecutionError) as caught:
        _public([1, 2], f"{BIG} if int(value) == 1 else 0.5")
    assert caught.value.code == reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE


# --- categorical mapping is the parent's own ----------------------------------------------------


def test_a_large_int_beside_a_float_over_a_dictionary_never_rounds() -> None:
    source = pa.array(["a", "b"]).dictionary_encode()
    with pytest.raises(ExecutionError) as caught:
        _public(source, f"{BIG} if value == 'a' else 0.5")
    assert caught.value.code == reasons.runtime.MASKED_OUTPUT_NOT_CONVERTIBLE


def test_an_exact_int_result_over_a_categorical_is_delivered_exactly() -> None:
    cat = pd.Series(pd.Categorical(["a", "b", "a"]))
    out = _apply(cat, f"{BIG} if value == 'a' else {BIG + 2}")
    assert out.tolist() == [BIG, BIG + 2, BIG]


def test_an_unused_numpy_category_reaches_the_formula_as_the_parent_boxed_it() -> None:
    # `bit_length` exists on a Python int and on np.int64 only through the parent's boxing.
    cat = pd.Series(pd.Categorical.from_codes([0], categories=pd.Index([1, 4], dtype="int64")))
    out = _apply(cat, "value.bit_length()")
    assert list(out.cat.categories) == [1, 3]


def test_a_duration_mapping_keeps_its_categories_including_an_unused_one() -> None:
    # np.timedelta64 subclasses np.signedinteger but is not an integer result.
    cats = pd.to_timedelta([1, 2, 3], unit="s")
    cat = pd.Series(pd.Categorical.from_codes([0, 1, 0], categories=cats))
    out = _apply(cat, "value.to_timedelta64()")
    assert isinstance(out.dtype, pd.CategoricalDtype)
    assert list(out.cat.categories) == list(cats)
    assert out.cat.codes.tolist() == [0, 1, 0]


def test_a_narrow_identity_categorical_keeps_the_full_dictionary_type() -> None:
    cat = pd.Series(pd.Categorical.from_codes([0, 1], categories=pd.Index([1, 4], dtype="int16")))
    out = _apply(cat, "value")
    assert pa.Array.from_pandas(out).type == pa.dictionary(pa.int8(), pa.int16())


# --- per-label exactness and row names ---------------------------------------------------------


def test_an_exact_int_beside_a_float_keeps_the_float_dictionary() -> None:
    # 7 is exact as 7.0, so the parent's mapped dictionary is delivered unchanged.
    source = pa.array(["a", "b", "a"]).dictionary_encode()
    got = _public(source, "7 if value == 'a' else 0.5").column("c").combine_chunks()
    assert pa.types.is_dictionary(got.type)
    assert got.type.value_type == pa.float64()
    assert got.dictionary.to_pylist() == [7.0, 0.5]
    assert got.indices.to_pylist() == [0, 1, 0]


def test_a_numpy_int_that_a_float_label_would_round_is_kept_exact() -> None:
    times = pd.to_datetime([BIG, BIG + 10], unit="ns")
    cat = pd.Series(pd.Categorical(times))
    out = _apply(cat, f"value.to_datetime64().astype('int64') if value.value == {BIG} else 0.5")
    assert out.dtype == object
    assert out.tolist() == [BIG, 0.5]
    assert type(out.tolist()[0]).__name__ == "int64"


def test_a_failing_unused_category_is_the_coded_refusal_not_an_index_error() -> None:
    one = pd.Series(pd.Categorical.from_codes([0], categories=["1", "bad"]))
    with pytest.raises(ExecutionError) as caught:
        _apply(one, "int(value)", row_numbers=[40])
    assert caught.value.code == reasons.runtime.MASK_FORMULA_EVALUATION_FAILED


def test_a_failing_used_category_is_the_coded_refusal() -> None:
    cat = pd.Series(pd.Categorical(["1", "bad", "1", "bad"]))
    with pytest.raises(ExecutionError) as caught:
        _apply(cat, "int(value)", row_numbers=[10, 11, 12, 13])
    assert caught.value.code == reasons.runtime.MASK_FORMULA_EVALUATION_FAILED


def test_the_fallback_reuses_the_recorded_results_without_a_second_evaluation() -> None:
    cat = pd.Series(pd.Categorical(["a", "b", "a"]))
    out = _apply(cat, f"{BIG} if value == 'a' else 0.5")
    assert out.tolist() == [BIG, 0.5, BIG]
