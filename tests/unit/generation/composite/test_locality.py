"""AT-L1 and AT-T4: the state normalizer, and one locality table behind the composites.

Fail-before: the composite package had no state normalizer, and `load_locality_table` read a
second table, a 50-row CSV, apart from the `us_zip5_city_state` reference table.
"""

from __future__ import annotations

import pytest

from decoy_engine.generation.composite import (
    city_key,
    load_locality_table,
    state_aliases,
    state_code,
)
from decoy_engine.reference_tables import load_table


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("TX", "TX"),
        ("tx", "TX"),
        (" TX ", "TX"),
        ("Texas", "TX"),
        ("TEXAS", "TX"),
        ("New  York", "NY"),
        ("District of Columbia", "DC"),
    ],
)
def test_a_known_state_spelling_gives_its_code(value: str, code: str) -> None:
    assert state_code(value) == code


@pytest.mark.parametrize("value", ["Tex", "T.X.", "N/A", "AE", "48", "", "   ", None, 48, 48.0])
def test_an_unknown_state_spelling_gives_no_code(value: object) -> None:
    assert state_code(value) is None


def test_the_fold_ignores_case_and_whitespace_runs() -> None:
    assert city_key("  San   Antonio ") == city_key("san antonio") == "san antonio"


def test_a_spelling_with_two_codes_is_refused_at_build_time() -> None:
    with pytest.raises(ValueError, match="two codes"):
        state_aliases([("TX", "Texas"), ("TY", "texas")])


def test_the_locality_triples_are_the_reference_table_rows() -> None:
    table = load_table("us_zip5_city_state")
    expected = set(
        zip(table.column("city"), table.column("state"), table.column("zip"), strict=True)
    )
    triples = load_locality_table()
    assert len(triples) == table.row_count == len(expected)
    assert set(triples) == expected
