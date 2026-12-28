"""A fit withholds a sensitive number column whether or not a cell of it is empty.

Twenty people with twenty rows each: every value is held by more rows than the release floor, so
only the sensitivity rule keeps it out of the file. All values are made up.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from decoy_engine.profiling import distribution_snapshot_document

PEOPLE = {
    "ssn": [123450000 + 1111 * i for i in range(1, 21)],
    "phone": [2125550100 + i for i in range(20)],
    "mrn": [1234567 + 311 * i for i in range(20)],
    "cvv": [401 + 7 * i for i in range(20)],
    "birth_date": [19800101 + i for i in range(20)],
}


@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("column", list(PEOPLE))
def test_no_real_value_of_a_sensitive_number_column_is_in_the_fit(column: str, empty: bool) -> None:
    cells: list[int | None] = [v for v in PEOPLE[column] for _ in range(20)]
    if empty:
        cells[7] = None
    frame = pd.DataFrame({column: cells, "visits": [1 + i % 3 for i in range(400)]})
    assert frame[column].dtype.kind == ("f" if empty else "i")

    doc = distribution_snapshot_document(frame)

    assert doc["redacted_columns"] == [column]
    stats = doc["columns"][column]["stats"]
    kept = {str(v) for k in ("top_values", "quantiles", "mean") for v in [stats.get(k)] if v}
    assert kept == set()
    text = json.dumps(stats)
    # A three-digit value can be a count or an edge by chance, so only long ones are searched.
    assert [v for v in PEOPLE[column] if v > 9999 and str(v) in text] == []


@pytest.mark.parametrize("dtype", ["int64", "float64"])
def test_whole_five_digit_amounts_are_withheld_and_amounts_with_cents_are_not(dtype: str) -> None:
    """The border of the rule: a typed frame does not say whether a cell was written with `.00`, so
    whole amounts read the same as an integer column. One cent on most cells settles it."""
    whole = pd.Series([40_000 + 10 * (i % 40) for i in range(400)], dtype=dtype)
    frame = pd.DataFrame({"salary": whole, "price": whole + 0.25})
    assert distribution_snapshot_document(frame)["redacted_columns"] == ["salary"]
