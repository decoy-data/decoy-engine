"""EXACT-PRODUCED-INTS E1: one numeric model for derived values.

Every scalar the evaluator, the comparisons, the functions and the bounds see is a Python `int`,
`float`, `bool`, `str`, `None` or `Decimal`. A NumPy scalar rounds a Python int to its own width,
so one mixed comparison changed a value. The tests run the real handler on frames of each dtype
(masked and native) and read the result back, plus the generation routes. Values are synthetic.
"""

from __future__ import annotations

import dataclasses
import math
import pickle
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies import _derived
from decoy_engine.internal.exact_values import (
    Float32Text,
    Float64Text,
    NotRepresentableError,
    clip_exact,
    evaluator_scalar,
    float_edge,
    parse_bound,
)
from decoy_engine.plan._errors import PlanCompileError
from decoy_engine.transforms.derived import DerivedConfig, apply_derived
from tests._refusal_text import assert_summary_only, ctor_args_of, record_calls
from tests.unit.execution.when import _write_support as ws

TWO63 = 2**63
F32 = np.float32


def run(frame: pd.DataFrame, expression: str, bounds: dict[str, Any] | None = None) -> pd.DataFrame:
    cfg: tuple[tuple[str, Any], ...] = (("expression", expression),)
    if bounds is not None:
        cfg += (("bounds", bounds),)
    seed = dataclasses.replace(ws.derived(expression), provider_config=cfg)
    out, _ = _derived.DerivedStrategyHandler().run(
        frame.copy(),
        "d",
        seed,
        SimpleNamespace(current_table="t"),  # type: ignore[arg-type]
    )
    return out


def cells(frame: pd.DataFrame, expression: str, bounds: dict[str, Any] | None = None) -> list[Any]:
    """The `d` column as Python objects, a missing cell as None."""
    out = run(frame, expression, bounds)["d"]
    return [None if v is None or v is pd.NA or v is np.nan else v for v in out.tolist()]


def same(got: list[Any], want: list[Any]) -> bool:
    """Equal cells, NaN equal to NaN and a missing cell to None, and equal types."""
    if len(got) != len(want):
        return False
    for g, w in zip(got, want, strict=True):
        if isinstance(w, float) and math.isnan(w):
            if not (isinstance(g, float) and math.isnan(g)):
                return False
        elif g != w or type(g) is not type(w):
            return False
    return True


def masked(values: list[Any], dtype: str) -> pd.DataFrame:
    return pd.DataFrame({"c": pd.array(values, dtype=dtype)})


# ---- the one entry point ---------------------------------------------------------------------


class TestEvaluatorScalar:
    @pytest.mark.parametrize("value", [1, 2.5, "x", True, None, 2**70], ids=repr)
    def test_a_plain_python_value_comes_back_as_itself(self, value: Any) -> None:
        assert evaluator_scalar(value) is value

    @pytest.mark.parametrize(
        ("value", "want"),
        [
            (np.uint64(TWO63 + 1), TWO63 + 1),
            (np.int8(-3), -3),
            (np.bool_(True), True),
        ],
    )
    def test_numpy_integers_and_bools_become_python(self, value: Any, want: Any) -> None:
        got = evaluator_scalar(value)
        assert got == want
        assert type(got) is type(want)

    def test_float_scalars_become_exact_python_floats_that_keep_their_text(self) -> None:
        f32 = evaluator_scalar(F32(0.1))
        f64 = evaluator_scalar(np.float64(0.1))
        assert isinstance(f32, float) and not isinstance(f32, np.generic)
        assert f32 == float(F32(0.1)) and f64 == 0.1
        assert (str(f32), repr(f32)) == ("0.1", "np.float32(0.1)")
        assert (str(f64), repr(f64)) == ("0.1", "np.float64(0.1)")

    def test_a_float32_compares_with_python_semantics_not_at_its_own_width(self) -> None:
        cell = evaluator_scalar(F32(16777216.0))
        assert cell < 16777217
        assert cell != 16777217

    def test_temporal_and_missing_values_pass_through(self) -> None:
        delta, stamp = np.timedelta64(5, "s"), np.datetime64("2020-01-01")
        assert evaluator_scalar(delta) is delta
        assert evaluator_scalar(stamp) is stamp
        assert evaluator_scalar(pd.NA) is pd.NA
        assert evaluator_scalar(Decimal("1.5")) == Decimal("1.5")

    @pytest.mark.parametrize("cls", [Float32Text, Float64Text])
    def test_the_text_survives_a_pickle_and_an_explicit_format(self, cls: type) -> None:
        value = cls(0.1)
        again = pickle.loads(pickle.dumps(value))  # noqa: S301 - our own object
        assert type(again) is cls and again == value and repr(again) == repr(value)
        assert f"{value}" == str(value)
        assert f"{value:.3f}" == "0.100"
        assert format(value, ">8") == format(float(value), ">8")


# ---- exact comparisons -----------------------------------------------------------------------


class TestComparisonsAreExact:
    def test_a_float32_column_compares_with_an_int_it_cannot_hold(self) -> None:
        frame = masked([16777216.0, 1.5], "Float32")
        assert cells(frame, "c < 16777217") == [True, True]
        assert cells(frame, "c == 16777217") == [False, False]

    def test_a_float32_column_compared_with_a_float_literal_is_exact(self) -> None:
        frame = masked([0.1, 0.5], "Float32")
        assert cells(frame, "c == 0.1") == [False, False]
        assert cells(frame, "c == 0.5") == [False, True]

    def test_a_float64_beside_an_unsigned_int_picks_the_exact_branch(self) -> None:
        frame = pd.DataFrame(
            {
                "f": pd.array([float(TWO63)], dtype="Float64"),
                "u": pd.array([TWO63 + 1], dtype="UInt64"),
            }
        )
        assert cells(frame, "u if f < u else 0") == [TWO63 + 1]

    def test_every_comparison_is_exact_at_the_float_boundary(self) -> None:
        frame = pd.DataFrame(
            {
                "f": pd.array([float(TWO63)] * 6, dtype="Float64"),
                "u": pd.array([TWO63 + 1] * 6, dtype="UInt64"),
            }
        )
        got = {op: cells(frame, f"f {op} u")[0] for op in ("<", "<=", ">", ">=", "==", "!=")}
        assert got == {"<": True, "<=": True, ">": False, ">=": False, "==": False, "!=": True}

    def test_a_list_reference_is_searched_by_exact_equality(self) -> None:
        # A float array holding 2.0**63 is not a member test for 2**63 + 1 at float width.
        frame = pd.DataFrame(
            {
                "u": pd.array([TWO63 + 1, TWO63], dtype="UInt64"),
                "xs": pd.Series([np.array([float(TWO63)]), np.array([float(TWO63)])], dtype=object),
            }
        )
        assert cells(frame, "u in xs") == [False, True]

    def test_a_missing_reference_skips_the_evaluator(self) -> None:
        frame = masked([None, 1.5], "Float32")
        assert cells(frame, "c < 2") == [None, True]


# ---- arithmetic width and text ---------------------------------------------------------------


class TestArithmeticAndText:
    def test_float32_arithmetic_runs_at_binary64(self) -> None:
        frame = masked([0.1, None], "Float32")
        base = float(F32(0.1))
        out = run(frame, "c + 1")["d"]
        assert out.dtype == np.float64
        assert out.iloc[0] == base + 1
        assert run(frame, "c * 2")["d"].iloc[0] == base * 2

    def test_text_functions_keep_the_source_rendering(self) -> None:
        f32 = masked([0.1], "Float32")
        f64 = masked([0.1], "Float64")
        assert cells(f32, 'concat(c, "")') == ["0.1"]
        assert cells(f64, 'concat(c, "")') == ["0.1"]
        assert cells(f32, "slice(c, 1)") == [".1"]

    def test_list_text_keeps_the_numpy_repr_of_the_source_and_of_a_computed_result(self) -> None:
        f32 = masked([0.1], "Float32")
        f64 = masked([0.1], "Float64")
        assert cells(f32, 'concat([c], "")') == ["[np.float32(0.1)]"]
        assert cells(f64, 'concat([c], "")') == ["[np.float64(0.1)]"]
        computed = cells(f32, 'concat([c + 1], "")')[0]
        assert computed == f"[np.float64({float(F32(0.1)) + 1!r})]"

    def test_a_native_float32_column_reads_as_plain_floats(self) -> None:
        frame = pd.DataFrame({"c": np.array([0.1], dtype=np.float32)})
        assert cells(frame, 'concat(c, "")') == [str(float(F32(0.1)))]


# ---- IEEE results (declared change d) --------------------------------------------------------


NATIVE = pd.DataFrame({"c": np.array([1.0, 0.0, -1.0])})


class TestIeeeDivision:
    @pytest.mark.parametrize(
        ("expression", "want"),
        [
            ("c / 0", [math.inf, math.nan, -math.inf]),
            ("-c / 0", [-math.inf, math.nan, math.inf]),
            ("c // 0", [math.inf, math.nan, -math.inf]),
            ("c / 0.0", [math.inf, math.nan, -math.inf]),
            ("c / -0.0", [-math.inf, math.nan, math.inf]),
            ("(c / 0) > 1", [True, False, False]),
            ("1 / 0.0", [math.inf] * 3),
            ("-1 / 0.0", [-math.inf] * 3),
            ("0.0 / 0", [math.nan] * 3),
            ("1.5 // 0", [math.inf] * 3),
            ("(1 / 0.0) - (1 / 0.0)", [math.nan] * 3),
        ],
    )
    def test_a_native_float_divides_by_zero_the_ieee_way(
        self, expression: str, want: list[Any]
    ) -> None:
        assert same(cells(NATIVE, expression), want)

    def test_a_masked_float64_column_keeps_its_ieee_result_and_missing_cells(self) -> None:
        frame = masked([1.0, 0.0, None], "Float64")
        # A missing cell in a float column reads back as NaN, as it always has.
        assert same(cells(frame, "c / 0"), [math.inf, math.nan, math.nan])
        assert same(cells(frame, "-c / 0"), [-math.inf, math.nan, math.nan])
        assert same(cells(frame, "c // 0"), [math.inf, math.nan, math.nan])
        assert same(cells(frame, "(c / 0) > 1"), [True, False, None])

    def test_a_huge_integer_over_a_float_zero_has_the_sign_of_the_integer(self) -> None:
        big = "9" * 400
        assert same(cells(NATIVE.iloc[:1], f"{big} / 0.0"), [math.inf])
        assert same(cells(NATIVE.iloc[:1], f"-{big} / -0.0"), [math.inf])

    @pytest.mark.parametrize("expression", ["1 / 0", "1 // 0", "5 // 0", "0 / 0"])
    def test_integer_division_by_zero_still_fails_value_free(
        self, expression: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        built = record_calls(monkeypatch, ExecutionError, "__init__")
        with pytest.raises(ExecutionError) as exc:
            run(NATIVE.iloc[:1], expression)
        assert_summary_only(exc.value, reasons.runtime.DERIVED_EVALUATION_FAILED)
        # The public text is the registered summary; the division failure is the detail the raise
        # site handed to the real constructor.
        site = ctor_args_of(built, exc.value)
        assert site["code"] == reasons.runtime.DERIVED_EVALUATION_FAILED
        assert "division by zero" in site["message"]

    def test_finite_division_and_the_integer_true_division_are_unchanged(self) -> None:
        one = NATIVE.iloc[:1]
        assert cells(one, "7 / 2") == [3.5]
        assert cells(one, "7 // 2") == [3]
        assert cells(one, "7.0 // 2") == [3.0]
        assert cells(one, "-7 // 2.0") == [-4.0]
        assert cells(one, f"{2**70} / 2") == [float(2**69)]

    def test_the_result_does_not_depend_on_the_callers_numpy_error_state(self) -> None:
        before = np.geterr()
        with np.errstate(all="raise"):
            got = cells(NATIVE, "c / 0")
            inside = np.geterr()
        assert same(got, [math.inf, math.nan, -math.inf])
        assert inside == dict.fromkeys(("divide", "over", "under", "invalid"), "raise")
        assert np.geterr() == before

    def test_a_remainder_or_power_is_not_in_the_grammar(self) -> None:
        for expression in ("c % 2", "c ** 2"):
            with pytest.raises(Exception, match="unsupported expression"):
                DerivedConfig.from_dict({"expression": expression})


# ---- the produced column: width, null and no wrapper -----------------------------------------


class TestProducedColumn:
    def test_an_unchanged_float32_selection_keeps_binary32_when_nothing_is_missing(self) -> None:
        frame = masked([0.1, 2.5, 1.5], "Float32")
        for expression in ("c", "(c)", "c if True else c"):
            out = run(frame, expression)["d"]
            assert out.dtype == np.float32, expression
            assert out.iloc[0] == float(F32(0.1))

    def test_a_float32_column_with_a_missing_cell_stays_binary64_as_it_was(self) -> None:
        out = run(masked([0.1, None, 1.5], "Float32"), "c")["d"]
        assert out.dtype == np.float64
        assert out.isna().tolist() == [False, True, False]
        assert out.iloc[0] == float(F32(0.1))

    def test_an_all_missing_float32_reference_keeps_the_object_null_column(self) -> None:
        out = run(masked([None, None], "Float32"), "c")["d"]
        assert out.dtype == object and out.isna().tolist() == [True, True]

    def test_a_float32_mixed_with_other_cells_is_built_from_plain_floats(self) -> None:
        out = run(masked([0.1, 5.0], "Float32"), "c if c > 1 else 0.25")["d"]
        assert out.dtype == np.float64
        assert out.tolist() == [0.25, 5.0]

    def test_no_render_wrapper_reaches_the_column(self) -> None:
        f32 = masked([0.1, 1.5], "Float32")
        f64 = masked([0.1, 1.5], "Float64")
        for frame in (f32, f64):
            for expression in ("c", "c + 1", "[c]", "[c, [c + 1]]", "c if c > 1 else c * 2"):
                for cell in run(frame, expression)["d"].tolist():
                    assert _no_wrapper(cell), expression

    def test_a_list_result_keeps_its_shape_and_arrow_type(self) -> None:
        out = run(masked([0.1, None, 1.5], "Float32"), "[c]")["d"]
        assert pa.Array.from_pandas(out).type == pa.list_(pa.float32())
        assert out.tolist()[0] == [float(F32(0.1))]


def _no_wrapper(cell: Any) -> bool:
    if isinstance(cell, (list, tuple)):
        return all(_no_wrapper(c) for c in cell)
    return type(cell) is not Float32Text and type(cell) is not Float64Text


# ---- bounds ----------------------------------------------------------------------------------


def config_error(bounds: Any) -> PlanCompileError:
    with pytest.raises(PlanCompileError) as exc:
        DerivedConfig.from_dict({"expression": "c", "bounds": bounds})
    return exc.value


class TestParseBound:
    @pytest.mark.parametrize(
        ("raw", "want"),
        [
            (TWO63 + 1, TWO63 + 1),
            (str(TWO63 + 1), TWO63 + 1),
            (" -7 ", -7),
            ("1_000", 1000),
            ("+5", 5),
            (np.int64(5), 5),
            ("1e3", 1000.0),
            ("2.5", 2.5),
            (True, 1.0),
            (Decimal("1.25"), Decimal("1.25")),
            (Decimal("Infinity"), math.inf),
            (Decimal("-Infinity"), -math.inf),
            ("inf", math.inf),
            ("-inf", -math.inf),
        ],
    )
    def test_a_bound_keeps_its_exact_value_and_type(self, raw: Any, want: Any) -> None:
        got = parse_bound(raw)
        assert got == want and type(got) is type(want)

    @pytest.mark.parametrize("raw", [float("nan"), "nan", Decimal("NaN"), Decimal("sNaN")])
    def test_a_quiet_nan_is_an_inactive_endpoint(self, raw: Any) -> None:
        got = parse_bound(raw)
        assert isinstance(got, float) and math.isnan(got)
        cfg = DerivedConfig.from_dict({"expression": "c", "bounds": {"min": raw, "max": 5}})
        assert apply_derived(cfg, {"c": 9}) == 5
        assert apply_derived(cfg, {"c": -9}) == -9

    @pytest.mark.parametrize("endpoint", ["abc", "", "1.2.3", [1], {"a": 1}], ids=repr)
    def test_an_invalid_bound_is_refused_without_the_value(self, endpoint: Any) -> None:
        err = config_error({"max": endpoint})
        assert err.code == reasons.plan.DERIVED_BOUNDS_INVALID
        assert "abc" not in str(err) and "1.2.3" not in str(err)
        assert err.__cause__ is None and err.__context__ is None

    def test_an_integer_past_the_digit_limit_is_invalid_never_infinity(self) -> None:
        err = config_error({"max": "9" * 6000})
        assert err.code == reasons.plan.DERIVED_BOUNDS_INVALID
        assert "9999" not in str(err)
        assert err.__cause__ is None and err.__context__ is None

    @pytest.mark.parametrize(
        "bounds",
        [
            {"min": str(TWO63 + 1), "max": str(TWO63)},
            {"min": TWO63 + 1, "max": TWO63},
            {"min": str(TWO63 + 1), "max": float(TWO63)},
            {"min": 5, "max": 4},
            {"min": Decimal("2.5"), "max": 2},
            {"min": math.inf, "max": 10},
        ],
        ids=repr,
    )
    def test_an_inverted_interval_is_refused_exactly_and_value_free(self, bounds: Any) -> None:
        err = config_error(bounds)
        assert err.code == reasons.plan.DERIVED_BOUNDS_INVERTED
        assert not any(ch.isdigit() for ch in str(err.message).replace("bounds", ""))

    @pytest.mark.parametrize(
        "bounds",
        [{"min": TWO63, "max": str(TWO63)}, {"min": float(TWO63), "max": TWO63 + 1}, {"min": 1}],
        ids=repr,
    )
    def test_a_valid_interval_is_accepted(self, bounds: Any) -> None:
        DerivedConfig.from_dict({"expression": "c", "bounds": bounds})


def bounded(value: Any, **bounds: Any) -> Any:
    cfg = DerivedConfig.from_dict({"expression": "c", "bounds": bounds})
    return apply_derived(cfg, {"c": value})


class TestClip:
    def test_a_quoted_integer_bound_is_exact(self) -> None:
        frame = pd.DataFrame({"c": pd.array([TWO63 + 5, None, 3], dtype="UInt64")})
        assert cells(frame, "c", {"max": str(TWO63 + 1)}) == [TWO63 + 1, None, 3]
        assert cells(frame, "c", {"min": str(TWO63 + 1)}) == [TWO63 + 5, None, TWO63 + 1]

    def test_an_int_stays_an_exact_int_at_every_integral_endpoint(self) -> None:
        for endpoint in (TWO63 + 1, 5.0, Decimal("5"), "5"):
            got = bounded(2**80, max=endpoint)
            assert type(got) is int
            assert got == int(Decimal(endpoint) if isinstance(endpoint, str) else endpoint)

    def test_an_int_at_a_fractional_endpoint_gets_the_float_endpoint(self) -> None:
        assert same([bounded(9, max=2.5)], [2.5])
        assert same([bounded(-9, min=2.5)], [2.5])

    def test_an_in_range_value_is_returned_untouched(self) -> None:
        for value in (5, 5.0, TWO63 + 3, Float32Text(0.5)):
            assert bounded(value, min=-(10**30), max=10**30) is value

    def test_bool_text_and_decimal_pass_through(self) -> None:
        for value in (True, "zzz", Decimal("9"), None):
            assert bounded(value, max=1) is value

    def test_a_float_clipped_by_a_big_int_lands_inside_the_interval(self) -> None:
        # 2**53 + 1 is not a float: the nearest float below it is 2**53.
        got = bounded(1e30, max=2**53 + 1)
        assert got == float(2**53) and type(got) is float
        got = bounded(-1e30, min=2**53 + 1)
        assert got == float(2**53 + 2)

    def test_an_infinite_float_clips_to_a_finite_bound_and_nan_is_untouched(self) -> None:
        assert bounded(math.inf, max=5) == 5.0
        assert bounded(-math.inf, min=-5) == -5.0
        assert math.isnan(clip_exact(math.nan, 0, 1))

    def test_a_signed_zero_endpoint_keeps_its_sign(self) -> None:
        got = bounded(-1.0, min=-0.0)
        assert got == 0.0 and math.copysign(1.0, got) == -1.0

    def test_a_float32_keeps_the_sign_of_a_negative_zero_bound(self) -> None:
        got = bounded(Float32Text(-1.0), min=-0.0)
        assert got == 0.0 and math.copysign(1.0, got) == -1.0 and type(got) is Float32Text

    def test_a_decimal_bound_past_every_float_is_infinity_not_a_huge_int(self) -> None:
        assert parse_bound(Decimal("1E+999999999")) == math.inf
        assert parse_bound(Decimal("-1E+999999999")) == -math.inf
        assert bounded(5, max=Decimal("1E+999999999")) == 5

    def test_a_decimal_endpoint_gives_the_float_inside(self) -> None:
        endpoint = Decimal("0.1")
        up = bounded(0.0, min=endpoint)
        down = bounded(5.0, max=endpoint)
        assert Fraction_ge(up, endpoint) and Fraction_le(down, endpoint)
        assert up != down
        assert up == math.nextafter(down, math.inf)

    def test_an_infinite_endpoint_on_a_float_is_taken_directly(self) -> None:
        assert bounded(1.5, min=math.inf) == math.inf
        assert bounded(1.5, max=-math.inf) == -math.inf

    def test_an_int_cannot_take_an_infinite_endpoint_and_fails_value_free(self) -> None:
        cfg = DerivedConfig.from_dict({"expression": "c", "bounds": {"min": math.inf}})
        with pytest.raises(ValueError, match="an operand value is invalid") as exc:
            apply_derived(cfg, {"c": 7}, column="d", row_index=0)
        assert exc.value.__cause__ is None and exc.value.__context__ is None

    def test_an_interval_without_a_float_refuses_value_free(self) -> None:
        cfg = DerivedConfig.from_dict(
            {"expression": "c", "bounds": {"min": 2**53 + 1, "max": 2**53 + 1}}
        )
        with pytest.raises(ValueError, match="no value of the result type lies in the bounds") as e:
            apply_derived(cfg, {"c": 1e30}, column="d", row_index=3)
        assert "9007199254740993" not in str(e.value)
        assert e.value.__cause__ is None and e.value.__context__ is None
        assert apply_derived(cfg, {"c": 2**53 + 1}) == 2**53 + 1

    def test_the_helper_raises_the_typed_error(self) -> None:
        with pytest.raises(NotRepresentableError):
            clip_exact(1e30, 2**53 + 1, 2**53 + 1)

    def test_a_float32_is_bound_by_binary32_and_kept_at_that_width(self) -> None:
        frame = masked([0.1, 2.0, 16777216.0, 1.5], "Float32")
        out = run(frame, "c", {"max": 1.0})["d"]
        assert out.dtype == np.float32
        assert out.iloc[0] == float(F32(0.1)) and out.iloc[2] == 1.0 and out.iloc[3] == 1.0
        low = run(masked([0.0], "Float32"), "c", {"min": 0.1})["d"].iloc[0]
        assert low == float(F32(0.1)) or low == float(np.nextafter(F32(0.1), F32(1)))
        assert Fraction_ge(low, Decimal("0.1"))
        assert float(F32(low)) == low

    def test_float32_and_float64_endpoints_differ_at_the_same_decimal(self) -> None:
        endpoint = Decimal("0.1")
        f32 = bounded(Float32Text(0.0), min=endpoint)
        f64 = bounded(0.0, min=endpoint)
        assert f32 != f64
        assert float(F32(f32)) == f32 and Fraction_ge(f32, endpoint)

    @pytest.mark.parametrize("ftype", [np.float32, np.float64])
    def test_the_float_edge_rounds_toward_the_asked_side(self, ftype: type) -> None:
        from fractions import Fraction

        endpoint = Fraction(1, 10)
        lo = float_edge(endpoint, ftype, down=True)
        hi = float_edge(endpoint, ftype, down=False)
        assert Fraction(lo) < endpoint < Fraction(hi)
        assert hi == float(np.nextafter(ftype(lo), ftype(1)))
        assert float_edge(Fraction(10**400), ftype, down=True) == float(np.finfo(ftype).max)
        assert float_edge(Fraction(10**400), ftype, down=False) == math.inf


def Fraction_ge(value: float, endpoint: Decimal) -> bool:
    return value >= endpoint


def Fraction_le(value: float, endpoint: Decimal) -> bool:
    return value <= endpoint


# ---- delivered columns on both mask routes ---------------------------------------------------

ROUTES = ["full", "sequential"]


def delivered(frame: pd.DataFrame, expression: str, route: str) -> pa.Table:
    from tests.unit.execution.strategies import _shuffle_exact_support as sup

    table = pa.Table.from_pandas(frame.assign(d=0), preserve_index=False)
    shape = sup.job({"T": table}, {}, extra={"T": {"d": ws.derived(expression)}})
    return sup.run(shape, route).outputs["T"]


@pytest.mark.parametrize("route", ROUTES)
def test_delivered_float32_widths_match_the_reference_golden(route: str) -> None:
    clean = masked([0.1, 2.5, 1.5], "Float32")
    holey = masked([0.1, None, 1.5], "Float32")
    assert delivered(clean, "c", route).schema.field("d").type == pa.float32()
    assert delivered(clean, "c + 1", route).schema.field("d").type == pa.float64()
    assert delivered(clean, "[c]", route).schema.field("d").type == pa.list_(pa.float32())
    got = delivered(holey, "c", route)
    assert got.schema.field("d").type == pa.float64()
    assert got.column("d").to_pylist() == [float(F32(0.1)), None, 1.5]


@pytest.mark.parametrize("route", ROUTES)
def test_delivered_ieee_division_keeps_validity_and_values(route: str) -> None:
    frame = masked([1.0, 0.0, None], "Float64")
    got = delivered(frame, "c / 0", route).column("d")
    assert got.type == pa.float64()
    # NaN and a missing cell are both null once Arrow reads the pandas column.
    assert got.to_pylist() == [math.inf, None, None]


@pytest.mark.parametrize("route", ROUTES)
def test_delivered_comparison_of_unsigned_and_float_is_exact(route: str) -> None:
    frame = pd.DataFrame(
        {
            "f": pd.array([float(TWO63), None], dtype="Float64"),
            "u": pd.array([TWO63 + 1, TWO63 + 1], dtype="UInt64"),
        }
    )
    got = delivered(frame, "u if f < u else 0", route).column("d")
    assert got.to_pylist() == [TWO63 + 1, None]
    assert got.type == pa.uint64() or got.type == pa.int64()


# ---- property guards -------------------------------------------------------------------------

from fractions import Fraction  # noqa: E402

from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

_EDGES = [2**24, 2**53, TWO63, 2**64 - 1]
_near = st.sampled_from([e + d for e in _EDGES for d in (-1, 0, 1) if e + d <= 2**64 - 1])
_exact_ints = st.one_of(_near, st.integers(0, 2**64 - 1))
_floats = st.one_of(
    st.sampled_from([float(e) for e in _EDGES]),
    st.floats(min_value=0, max_value=1.8e19, allow_nan=False),
)
_OPS = {
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
}


@settings(max_examples=200, derandomize=True, deadline=None)
@given(u=_exact_ints, f=_floats, op=st.sampled_from(sorted(_OPS)))
def test_property_unsigned_float_comparison_matches_the_fraction_oracle(
    u: int, f: float, op: str
) -> None:
    frame = pd.DataFrame({"u": pd.array([u], dtype="UInt64"), "f": pd.array([f], dtype="Float64")})
    want = _OPS[op](Fraction(u), Fraction(f))
    assert cells(frame, f"u {op} f") == [want]


@settings(max_examples=200, derandomize=True, deadline=None)
@given(value=_exact_ints, endpoint=_exact_ints, as_text=st.booleans())
def test_property_integer_bounds_clip_exactly(value: int, endpoint: int, as_text: bool) -> None:
    frame = pd.DataFrame({"c": pd.array([value], dtype="UInt64")})
    given_bound: Any = str(endpoint) if as_text else endpoint
    assert cells(frame, "c", {"max": given_bound}) == [min(value, endpoint)]
    assert cells(frame, "c", {"min": given_bound}) == [max(value, endpoint)]


@settings(max_examples=200, derandomize=True, deadline=None)
@given(value=_floats, endpoint=_exact_ints)
def test_property_a_float_clipped_by_an_int_lands_on_the_adjacent_float_inside(
    value: float, endpoint: int
) -> None:
    got = clip_exact(value, None, endpoint)
    assert Fraction(got) <= endpoint
    if Fraction(value) > endpoint:
        assert Fraction(math.nextafter(got, math.inf)) > endpoint
    else:
        assert got == value


@pytest.mark.parametrize("route", ROUTES)
def test_a_null_bearing_int64_read_only_by_derived_stays_exact(route: str) -> None:
    from tests.unit.execution.strategies import _shuffle_exact_support as sup

    big = 2**53 + 1
    table = pa.table({"c": pa.array([big, None], pa.int64()), "d": pa.array([0, 0], pa.int64())})
    assert table.schema.pandas_metadata is None
    shape = sup.job({"T": table}, {}, extra={"T": {"d": ws.derived("c - 9007199254740992")}})
    out = sup.run(shape, route).outputs["T"].column("d")
    assert out.type == pa.int64()
    assert out.to_pylist() == [1, None]
