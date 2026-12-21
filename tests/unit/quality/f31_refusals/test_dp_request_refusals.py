"""F31: the public DP fit request checks never quote a rejected value.

A direct SDK canary. A credential URL, an email and distinctive numbers are planted as each
rejected value; none may appear in `str(exc)`, `repr`, `args`, `message` or any attribute, and
the refusal carries no cause or context that could hold the raw error.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from decoy_engine.quality import check_dp_fit_request
from decoy_engine.quality.carrier_adapter import dataframe_to_carrier_table
from decoy_engine.quality.carriers import (
    CarrierError,
    CarrierTable,
    FlagColumn,
    NumberColumn,
    TextColumn,
    sanitize_carrier_table,
)
from decoy_engine.quality.dp import DpError, fit_dp_snapshot
from decoy_engine.quality.dp_budget import DpBudgetError

_URL = "https://u:F31PASSWORD@example.invalid/x"
_EMAIL = "f31.customer@example.invalid"
_TEXT_MARKERS = ("F31PASSWORD", _URL, _EMAIL, "f31.customer")
_OK = {"age": {"kind": "numeric", "carrier": "number", "bounds": (0.0, 100.0)}}


def _assert_clean(exc: BaseException, markers: tuple[str, ...]) -> None:
    texts = [str(exc), repr(exc), *(str(a) for a in exc.args)]
    texts += [str(v) for v in vars(exc).values()]
    for text in texts:
        for marker in markers:
            assert marker not in text
    assert exc.__cause__ is None
    assert exc.__context__ is None


def _schema(**spec):
    return {"age": {**_OK["age"], **spec}}


@pytest.mark.parametrize("bad", [_URL, _EMAIL])
@pytest.mark.parametrize(
    ("schema", "params", "error", "code"),
    [
        (_schema(carrier="{bad}"), {}, CarrierError, "dp_carrier_unknown"),
        (_schema(kind="{bad}"), {}, CarrierError, "dp_kind_unknown"),
        (_OK, {"epsilon": "{bad}"}, DpError, "dp_epsilon_invalid"),
        (_OK, {"delta": "{bad}"}, DpError, "dp_delta_invalid"),
        (_OK, {"numeric_bins": "{bad}"}, DpError, "dp_numeric_bins_invalid"),
    ],
)
def test_refusal_omits_the_rejected_text(bad, schema, params, error, code):
    def plant(value):
        return bad if value == "{bad}" else value

    schema = {n: {k: plant(v) for k, v in s.items()} for n, s in schema.items()}
    request = {"epsilon": 1.0, "delta": 1e-6, "numeric_bins": 8}
    request.update({k: plant(v) for k, v in params.items()})
    with pytest.raises(error) as exc:
        check_dp_fit_request(schema, **request)
    assert exc.value.code == code
    _assert_clean(exc.value, _TEXT_MARKERS)


@pytest.mark.parametrize(
    ("params", "code", "marker"),
    [
        ({"epsilon": float("nan")}, "dp_epsilon_invalid", "nan"),
        ({"epsilon": -3.14159}, "dp_epsilon_invalid", "3.14159"),
        ({"delta": 7.5}, "dp_delta_invalid", "7.5"),
        ({"delta": 1.987654}, "dp_delta_invalid", "1.987654"),
        ({"numeric_bins": 987654}, "dp_numeric_bins_invalid", "987654"),
    ],
)
def test_numeric_parameter_refusal_omits_the_submitted_number(params, code, marker):
    request = {"epsilon": 1.0, "delta": 1e-6, "numeric_bins": 8}
    request.update(params)
    with pytest.raises(DpError) as exc:
        check_dp_fit_request(_OK, **request)
    assert exc.value.code == code
    _assert_clean(exc.value, (marker,))


@pytest.mark.parametrize("bounds", [(731942, 731941), (731942.5, 731942.5)])
def test_reversed_bounds_omit_the_numbers(bounds):
    with pytest.raises(CarrierError) as exc:
        check_dp_fit_request(_schema(bounds=bounds), epsilon=1.0, delta=1e-6, numeric_bins=8)
    assert exc.value.code == "dp_carrier_bounds_order"
    assert "'age'" in str(exc.value)
    _assert_clean(exc.value, ("731942", "731941"))


@pytest.mark.parametrize("bounds", [(0.0, float("inf")), (float("-inf"), 1.0), (float("nan"), 1.0)])
def test_nonfinite_bounds_omit_the_operand(bounds):
    with pytest.raises(CarrierError) as exc:
        check_dp_fit_request(_schema(bounds=bounds), epsilon=1.0, delta=1e-6, numeric_bins=8)
    assert exc.value.code == "dp_carrier_bounds_nonfinite"
    _assert_clean(exc.value, ("inf", "nan"))


@pytest.mark.parametrize(
    ("bounds", "bins", "markers"),
    [
        ((1.0, 1.0000000000000002), 8, ("1.0000000000000002", "numeric_bins=8")),
        ((0.0, 1.7e308), 8, ("1.7e+308", "1.7e308")),
        ((1.0, 1.0000000000000002), 777, ("777", "1.0000000000000002")),
    ],
)
def test_degenerate_bin_edges_omit_the_domain_and_bins(bounds, bins, markers):
    with pytest.raises(DpError) as exc:
        check_dp_fit_request(_schema(bounds=bounds), epsilon=1.0, delta=1e-6, numeric_bins=bins)
    assert exc.value.code == "dp_numeric_domain_invalid"
    assert "Narrow the domain" in str(exc.value)
    _assert_clean(exc.value, markers)


@pytest.mark.parametrize("bad", [_URL, _EMAIL])
def test_adapter_and_carrier_layer_withhold_the_unknown_choice(bad):
    frame = pd.DataFrame({"age": [1.0]})
    table = CarrierTable(
        row_count=0,
        columns={"age": NumberColumn(np.zeros(0), np.zeros(0, dtype=np.bool_))},
    )
    cases = [
        (lambda: dataframe_to_carrier_table(frame, _schema(carrier=bad)), "dp_carrier_unknown"),
        (lambda: dataframe_to_carrier_table(frame, _schema(kind=bad)), "dp_kind_unknown"),
        (lambda: sanitize_carrier_table(table, _schema(carrier=bad)), "dp_carrier_unknown"),
        (
            lambda: dataframe_to_carrier_table(frame, _schema(bounds=(731942, 731941))),
            "dp_carrier_bounds_order",
        ),
        (
            lambda: sanitize_carrier_table(table, _schema(bounds=(731942, 731941))),
            "dp_carrier_bounds_order",
        ),
    ]
    for call, code in cases:
        with pytest.raises(CarrierError) as exc:
            call()
        assert exc.value.code == code
        _assert_clean(exc.value, (*_TEXT_MARKERS, "731942", "731941"))


def test_one_code_gives_one_message_on_every_path():
    frame = pd.DataFrame({"age": [1.0]})
    table = CarrierTable(
        row_count=0, columns={"age": NumberColumn(np.zeros(0), np.zeros(0, dtype=np.bool_))}
    )
    seen = set()
    for call in (
        lambda: check_dp_fit_request(
            _schema(carrier="zzz"), epsilon=1.0, delta=1e-6, numeric_bins=8
        ),
        lambda: dataframe_to_carrier_table(frame, _schema(carrier="zzz")),
        lambda: sanitize_carrier_table(table, _schema(carrier="zzz")),
    ):
        with pytest.raises(CarrierError) as exc:
            call()
        seen.add(exc.value.message)
    assert len(seen) == 1


def test_fit_withholds_an_over_ceiling_epsilon():
    frame = pd.DataFrame({"age": [1.0, 2.0, 3.0]})
    with pytest.raises(DpBudgetError) as exc:
        fit_dp_snapshot(frame, _OK, epsilon=123456789.25, delta=1e-6)
    assert exc.value.code == "dp_epsilon_unsupported"
    assert "700.0" in str(exc.value)
    _assert_clean(exc.value, ("123456789", "1.2345678925e+08"))


def test_fit_withholds_the_parameters_of_an_infeasible_schedule():
    frame = pd.DataFrame({f"c{i}": ["a"] * 3 for i in range(20)})
    schema = {c: {"kind": "categorical", "carrier": "text"} for c in frame.columns}
    with pytest.raises(DpBudgetError) as exc:
        fit_dp_snapshot(frame, schema, epsilon=1.2345e-9, delta=9.8765e-10)
    assert exc.value.code == "dp_budget_infeasible"
    assert "fit fewer columns" in str(exc.value)
    _assert_clean(exc.value, ("1.2345e-09", "9.8765e-10", "1.2345e-9", "9.8765e-10"))


def _bad_table(**changes):
    """A one-column number table whose declared counts disagree with its arrays."""
    values = np.zeros(7, dtype=np.float64)
    validity = np.ones(7, dtype=np.bool_)
    fields = {"row_count": 7, "values": values, "validity": validity}
    fields.update(changes)
    column = NumberColumn(values=fields["values"], validity=fields["validity"])
    return CarrierTable(row_count=fields["row_count"], columns={"age": column})


def _assert_no_digits(exc: BaseException) -> None:
    for text in (str(exc), exc.message, *(str(a) for a in exc.args)):
        assert not any(ch.isdigit() for ch in text), text


@pytest.mark.parametrize(
    ("table", "code"),
    [
        (_bad_table(row_count=-731942), "dp_carrier_row_count_negative"),
        (_bad_table(row_count=731942), "dp_carrier_validity_length"),
        (
            _bad_table(row_count=731942, validity=np.ones(731942, dtype=np.bool_)),
            "dp_carrier_number_length",
        ),
        (_bad_table(row_count=5), "dp_carrier_validity_length"),
    ],
)
def test_public_fit_withholds_submitted_counts_and_lengths(table, code):
    with pytest.raises(CarrierError) as exc:
        fit_dp_snapshot(table, _OK, epsilon=1.0, delta=1e-6)
    assert exc.value.code == code
    assert "'age'" in str(exc.value) or code == "dp_carrier_row_count_negative"
    _assert_clean(exc.value, ("731942", "-731942"))
    _assert_no_digits(exc.value)


def test_public_fit_withholds_flag_and_text_lengths():
    flag = CarrierTable(
        row_count=731942,
        columns={"f": FlagColumn(np.zeros(3, dtype=np.bool_), np.ones(731942, dtype=np.bool_))},
    )
    text = CarrierTable(
        row_count=731942,
        columns={"t": TextColumn(("a", "b"), np.ones(731942, dtype=np.bool_))},
    )
    cases = [
        (flag, {"f": {"kind": "categorical", "carrier": "flag"}}, "dp_carrier_flag_length"),
        (text, {"t": {"kind": "categorical", "carrier": "text"}}, "dp_carrier_text_shape"),
    ]
    for table, schema, code in cases:
        with pytest.raises(CarrierError) as exc:
            sanitize_carrier_table(table, schema)
        assert exc.value.code == code
        _assert_clean(exc.value, ("731942",))
        _assert_no_digits(exc.value)


def test_unreadable_bound_refusal_chains_nothing():
    """float() on an oversized int raises with the number in its text; none of it follows."""
    huge = 10**400
    for bounds in ((huge, 1), (0.0, huge)):
        with pytest.raises(CarrierError) as exc:
            check_dp_fit_request(_schema(bounds=bounds), epsilon=1.0, delta=1e-6, numeric_bins=8)
        assert exc.value.code == "dp_carrier_bounds_type"
        _assert_clean(exc.value, ("1000000", "OverflowError"))


def test_missing_bounds_refusal_chains_nothing():
    schema = {"age": {"kind": "numeric", "carrier": "number"}}
    table = _bad_table()
    with pytest.raises(CarrierError) as exc:
        sanitize_carrier_table(table, schema)
    assert exc.value.code == "dp_carrier_bounds_missing"
    _assert_clean(exc.value, ())


# -- the public boundary: a failure the engine never raised itself ---------------------------
# Each case reaches a foreign exception (AttributeError, IndexError) on the old revision.


def test_f31_boundary_regression_empty_columns_list():
    """A directly built CarrierTable whose `columns` is a list, not a mapping."""
    table = CarrierTable(3, [])  # type: ignore[arg-type]
    with pytest.raises(CarrierError) as exc:
        fit_dp_snapshot(table, _OK, epsilon=1.0, delta=1e-6)
    assert exc.value.code == "dp_input_malformed"
    assert exc.value.__cause__ is None and exc.value.__context__ is None
    assert exc.value.args == (str(exc.value),)


def test_f31_boundary_regression_schema_entry_not_a_mapping():
    """A schema entry that is a number reaches `.get` in the sanitizer."""
    table = CarrierTable(
        row_count=2,
        columns={"age": NumberColumn(np.zeros(2), np.ones(2, dtype=np.bool_))},
    )
    with pytest.raises(CarrierError) as exc:
        sanitize_carrier_table(table, {"age": 5})  # type: ignore[dict-item]
    assert exc.value.code == "dp_input_malformed"
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_f31_boundary_regression_short_validity_mask():
    """A two-element mask against row_count 5 reaches an index error in `released_values`."""
    from decoy_engine.quality.carriers import released_values

    table = CarrierTable(
        row_count=5,
        columns={"age": NumberColumn(np.zeros(5), np.array([True, True]))},
    )
    with pytest.raises(CarrierError) as exc:
        released_values(table)
    assert exc.value.code == "dp_input_malformed"
    assert exc.value.__cause__ is None and exc.value.__context__ is None
