"""The two fallbacks that answer "unknown" or "not this spelling" for bad input, and only that."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from decoy_engine.internal.cell_text import safe_text
from decoy_engine.plan.column_access import _declarations


def test_a_decimal_nan_key_that_cannot_sort_skips_only_that_spelling() -> None:
    cell = {Decimal("NaN"): "x", 1: "y"}
    assert list(safe_text(lambda: json.dumps(cell, sort_keys=True, default=str))) == []


@pytest.mark.parametrize("raised", [MemoryError(), OSError(28, "No space left on device")])
def test_a_resource_failure_in_a_spelling_propagates(raised: BaseException) -> None:
    def render() -> str:
        raise raised

    with pytest.raises(type(raised)):
        list(safe_text(render))


def test_an_integer_past_the_digit_limit_gives_unknown_reads() -> None:
    access = _declarations._derived({"provider_config": {"expression": 10**5000}})
    assert access.reads_unknown
