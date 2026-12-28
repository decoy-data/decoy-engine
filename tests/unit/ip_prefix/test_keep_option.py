"""T3: the one rule for the two keep lengths."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.contracts.keep_part.ip_keep import (
    KEEP_V4_KEY,
    KEEP_V4_MAX,
    KEEP_V6_KEY,
    KEEP_V6_MAX,
    keep_bits,
    keep_problem,
    keep_problem_key,
)
from tests.unit.ip_prefix._support import BAD_OPTIONS, GOOD_OPTIONS


def test_the_two_keys_and_their_ranges() -> None:
    assert (KEEP_V4_KEY, KEEP_V4_MAX) == ("keep_bits_v4", 24)
    assert (KEEP_V6_KEY, KEEP_V6_MAX) == ("keep_bits_v6", 64)


@pytest.mark.parametrize("config", GOOD_OPTIONS, ids=repr)
def test_accepted_options_have_no_fault_and_give_their_lengths(config: dict[str, int]) -> None:
    assert keep_problem(config) is None
    assert keep_problem_key(config) is None
    assert keep_bits(config) == (config["keep_bits_v4"], config["keep_bits_v6"])


@pytest.mark.parametrize(("config", "fault", "key"), BAD_OPTIONS, ids=repr)
def test_refused_options_name_their_fault(config: Any, fault: str, key: str | None) -> None:
    assert keep_problem(config) == fault
    assert keep_problem_key(config) == key
    with pytest.raises(ValueError, match="keep_bits"):
        keep_bits(config)
