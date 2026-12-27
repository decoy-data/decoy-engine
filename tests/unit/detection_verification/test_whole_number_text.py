"""A whole number held in a float column reads to the detectors as its digits, with no `.0`.

pandas stores whole numbers as floats when one cell is empty, and a stored `.0` hid an SSN, a
phone or a card number from every detector pattern. The rule is per cell, so a column read in
batches gives the same tally as the whole column.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from decoy_engine.detection.detectors import PreparedValues, counting_scope, run_all_detectors
from decoy_engine.internal.cell_text import column_text, detector_text

FLOATS = ["float32", "float64", "Float64", "double[pyarrow]"]


def _ids(series: pd.Series, name: str) -> list[str]:
    return [m.detector_id for m in run_all_detectors(series, name)]


@pytest.mark.parametrize(
    ("cell", "text"),
    [
        (123456789.0, "123456789"),
        (-123456789.0, "-123456789"),
        (0.0, "0"),
        (-0.0, "0"),
        (1e9, "1000000000"),
        (30387.00, "30387"),
        (12.5, "12.5"),
        (4111111111111111.0, "4111111111111111"),
        (2.0**53, "9007199254740992"),
        (2.0**53 + 2, "9007199254740994"),
        (2.0**62, "4611686018427387904"),
        (2.0**63, "9223372036854775808"),
        (-(2.0**63), "-9223372036854775808"),
        (2.0**70, "1180591620717411303424"),
        (float("inf"), "inf"),
        (float("-inf"), "-inf"),
    ],
)
def test_the_text_of_one_float_cell(cell: float, text: str) -> None:
    assert column_text(pd.Series([cell, np.nan])).tolist() == [text]
    assert column_text(pd.Series([cell, None], dtype=object)).tolist() == [text]


@pytest.mark.parametrize("dtype", FLOATS)
def test_every_float_dtype_reads_alike_and_keeps_the_index(dtype: str) -> None:
    got = column_text(pd.Series([16777216, None, 12.5], dtype=dtype, index=[4, 5, 6]))
    assert got.to_dict() == {4: "16777216", 6: "12.5"}


def test_whole_cells_match_the_post_scan_text_rule() -> None:
    rng = np.random.default_rng(7)
    cells = pd.Series(np.floor(rng.random(500) * 10.0 ** rng.integers(1, 40, 500)))
    assert column_text(cells).tolist() == detector_text(cells)


def test_a_category_of_floats_reads_as_digits() -> None:
    cells = pd.Series([123456789.0, None, 123456789.0], dtype="category")
    assert column_text(cells).tolist() == ["123456789"] * 2


def test_a_column_of_empty_cells_has_no_text_and_no_match() -> None:
    cells = pd.Series([np.nan, np.nan], name="ssn")
    assert column_text(cells).tolist() == []
    assert run_all_detectors(cells, "ssn") == []


def test_a_decimal_cell_keeps_its_written_scale() -> None:
    from decimal import Decimal

    assert column_text(pd.Series([Decimal("30387.00")])).tolist() == ["30387.00"]


_KINDS: dict[str, tuple[str, list[int]]] = {
    "ssn": ("ssn", [123456789, 234567891, 345678912]),
    "us_phone": ("phone", [2125550147, 3125550188, 4155550199]),
    "pan": ("card_number", [4111111111111111, 5555555555554444, 4012888888881881]),
    "us_zip": ("zip", [60601, 10001, 94110]),
    "mrn": ("mrn", [1234567, 2345678, 3456789]),
    "cvv": ("cvv", [123, 456, 789]),
    "iso_date": ("birth_date", [19800131, 19751224, 20010506]),
}


@pytest.mark.parametrize("detector_id", list(_KINDS))
def test_one_empty_cell_changes_no_detector_result(detector_id: str) -> None:
    name, values = _KINDS[detector_id]
    full = run_all_detectors(pd.Series(values * 10), name)
    holed = run_all_detectors(pd.Series([*(values * 10), None], dtype="float64"), name)
    assert detector_id in [m.detector_id for m in full]
    assert holed == full


def test_batches_add_up_to_the_whole_column() -> None:
    # Batch one holds only whole numbers and batch two a fraction: a rule that looked at the
    # column would read the same cell differently in each.
    cells = pd.Series([123456789.0, 234567891.0, 345678912.0, 0.5])

    def tally(parts: list[pd.Series]) -> dict[str, tuple[int, int]]:
        out: dict[str, tuple[int, int]] = {}
        for part in parts:
            with counting_scope() as counts:
                run_all_detectors(part, "ssn")
            for c in counts:
                hits, n = out.get(c.detector_id, (0, 0))
                out[c.detector_id] = (hits + c.hits, n + c.n)
        return out

    assert tally([cells[:3], cells[3:]]) == tally([cells])
    assert tally([cells])["ssn"] == (3, 4)


def _amounts(whole: int) -> pd.Series:
    """100 ten-digit amounts, `whole` of them with no cents."""
    return pd.Series([2125550100.0 + i + (0.0 if i < whole else 0.25) for i in range(100)])


@pytest.mark.parametrize(("whole", "found"), [(1, []), (49, []), (50, ["us_phone"])])
def test_the_border_for_amounts_is_half_of_the_cells(whole: int, found: list[str]) -> None:
    """A float column does not say how a number was written, so cells with no cents read as whole
    numbers. A column of amounts matches a kind only when at least half of its cells are whole
    numbers of that kind's form, the same limit every column has."""
    assert _ids(_amounts(whole), "amount") == found


def test_amounts_with_cents_match_nothing() -> None:
    rng = np.random.default_rng(3)
    amounts: Any = pd.Series((rng.random(5_000) * 90_000 + 10_000).round(2))
    assert _ids(amounts, "amount") == []


# An export of a float column writes the `.0`, or an exponent, into the file itself.


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("123456789.0", "123456789"),
        ("078291952.0", "078291952"),
        (" 123456789.0 ", "123456789"),
        ("-5.0", "-5"),
        ("9007199254740993.0", "9007199254740993"),
        ("1.23456789E+08", "123456789"),
        ("1.23456789e+08", "123456789"),
        ("-1.5E+01", "-15"),
        # Java and Spark write no plus and no leading zero.
        ("1.23456789E8", "123456789"),
        ("1.23456789e8", "123456789"),
        ("4.111111111111111E15", "4111111111111111"),
        ("4.111111111111111E+15", "4111111111111111"),
        ("9.007199254740993E+15", "9007199254740993"),
        ("1.2345678900E+08", "123456789"),
        # The digits after the written ones are unknown, so the cell stays as it is.
        ("1.23457E+08", "1.23457E+08"),
        ("1.0E+999", "1.0E+999"),
        # Only the form a spreadsheet or pandas writes is read.
        ("0.0120E+0", "0.0120E+0"),
        ("0.0120E+04", "0.0120E+04"),
        ("1.5E+00", "1.5E+00"),
        ("1.0E0", "1.0E0"),
        ("1.0E+00", "1.0E+00"),
        ("1.0E10", "1.0E10"),
        ("5.0E7", "5.0E7"),
        ("1.234567895E+08", "1.234567895E+08"),
        ("1.23456789E008", "1.23456789E008"),
        ("12.3456789E+07", "12.3456789E+07"),
        ("123456789E+00", "123456789E+00"),
        ("1.5E-3", "1.5E-3"),
        ("1e9", "1e9"),
        ("1234E5", "1234E5"),
        # Money and other text.
        ("1234567890.00", "1234567890.00"),
        ("12.50", "12.50"),
        ("10.0.0.1", "10.0.0.1"),
        ("v1.0", "v1.0"),
        ("inf", "inf"),
    ],
)
def test_the_text_a_detector_reads_for_one_written_cell(written: str, read: str) -> None:
    values = PreparedValues(pd.Series([written, None], dtype=object))
    assert values.uniques.tolist() == [read]
    assert values.raw_uniques.tolist() == [written], "lengths and date parsing see the cell itself"


_KINDS["npi"] = ("npi", [1234567893, 1245319599, 1003000126])


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("detector_id", list(_KINDS))
def test_an_exported_point_zero_hides_no_kind(detector_id: str, empty: bool) -> None:
    name, values = _KINDS[detector_id]
    plain = run_all_detectors(pd.Series([str(v) for v in values * 10]), name)
    cells: list[str | None] = [f"{v}.0" for v in values * 10]
    exported = run_all_detectors(pd.Series([*cells, None] if empty else cells), name)
    assert detector_id in [m.detector_id for m in exported]
    assert [(m.detector_id, m.match_rate) for m in exported] == [
        (m.detector_id, m.match_rate) for m in plain
    ]


def test_an_exponent_column_and_a_mixed_column_are_found() -> None:
    ssns = [123456789 + 11 * i for i in range(40)]
    exponent = pd.Series([f"{n // 10**8}.{n % 10**8:08d}E+08" for n in ssns])
    assert "ssn" in _ids(exponent, "ssn")
    forms = ["{}", "{}.0"]
    mixed = pd.Series([forms[i % 2].format(n) for i, n in enumerate(ssns)])
    match = next(m for m in run_all_detectors(mixed, "ssn") if m.detector_id == "ssn")
    assert match.match_rate == 1.0


def _java(n: int) -> str:
    """A whole number as Java's `Double.toString` writes one of ten million or more."""
    digits = str(n)
    return f"{digits[0]}.{digits[1:].rstrip('0') or '0'}E{len(digits) - 1}"


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("detector_id", ["ssn", "us_phone", "pan"])
def test_a_java_or_spark_export_hides_no_kind(detector_id: str, empty: bool) -> None:
    name, values = _KINDS[detector_id]
    cells: list[str | None] = [_java(v) for v in values * 10]
    assert detector_id in _ids(pd.Series([*cells, None] if empty else cells), name)


def test_round_amounts_in_exponent_form_match_nothing() -> None:
    amounts = [_java(n * 5_000_000) for n in range(10, 60)]
    assert amounts[0] == "5.0E7"
    assert _ids(pd.Series(amounts), "amount") == []


@pytest.mark.parametrize("name", ["amount", "phone"])
@pytest.mark.parametrize(("suffix", "found"), [(".0", True), (".00", False), ("", True)])
def test_the_border_between_an_export_and_money(name: str, suffix: str, found: bool) -> None:
    """One zero is how a float column is exported; two are how money is written."""
    cells = pd.Series([f"{2125550100 + i}{suffix}" for i in range(50)])
    assert ("us_phone" in _ids(cells, name)) is found


def test_a_yyyymmdd_date_with_point_zero_is_found_but_has_no_complete_format() -> None:
    """`date_shift` parses the cell as written, and `19800131.0` does not parse."""
    (match,) = run_all_detectors(pd.Series(["19800131.0", "19751224.0"]), "birth_date")
    assert (match.detector_id, match.format_pattern_complete) == ("iso_date", False)
