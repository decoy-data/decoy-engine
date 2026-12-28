"""T3: the one rule for the `keep` option."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.contracts.keep_part.email_keep import (
    KEEP_CHOICES,
    KEEP_KEY,
    keep_problem,
    keep_value,
)
from tests.unit.email_mask._support import BAD_OPTIONS, GOOD_OPTIONS


def test_the_two_words() -> None:
    assert KEEP_KEY == "keep"
    assert KEEP_CHOICES == ("domain", "domain_class")


@pytest.mark.parametrize("config", GOOD_OPTIONS, ids=repr)
def test_an_accepted_option_has_no_fault_and_gives_its_word(config: dict[str, str]) -> None:
    assert keep_problem(config) is None
    assert keep_value(config) == config["keep"]


@pytest.mark.parametrize(("config", "fault"), BAD_OPTIONS, ids=repr)
def test_a_refused_option_names_its_fault(config: Any, fault: str) -> None:
    assert keep_problem(config) == fault
    with pytest.raises(ValueError, match="keep"):
        keep_value(config)
