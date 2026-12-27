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

from decoy_engine.detection.detectors import counting_scope, run_all_detectors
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
