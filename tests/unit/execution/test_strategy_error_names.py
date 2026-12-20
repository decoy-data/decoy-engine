"""`StrategyError.strategy` keeps every registered handler name.

The allowed set is read from the handler registry (`SCALAR_HANDLERS`), so a handler added later is
attributed without a second list. A name outside that set is still stored as None.
"""

from __future__ import annotations

import pandas as pd
import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import StrategyError, strategy_names
from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.execution._when_gate import _eval_predicate
from decoy_engine.support import StrategyKind


@pytest.mark.parametrize("name", sorted(SCALAR_HANDLERS))
def test_every_registered_handler_name_survives(name: str) -> None:
    exc = StrategyError(code=reasons.runtime.UNSUPPORTED_STRATEGY, strategy=name)
    assert exc.strategy == name


def test_the_allowed_set_is_inside_the_shared_vocabulary() -> None:
    assert strategy_names() <= {kind.value for kind in StrategyKind}
    assert set(SCALAR_HANDLERS) <= strategy_names()


def test_a_name_outside_the_vocabulary_is_dropped() -> None:
    exc = StrategyError(code=reasons.runtime.UNSUPPORTED_STRATEGY, strategy="postgres://u:p@h/x")
    assert exc.strategy is None


def test_a_gated_group_key_predicate_failure_keeps_its_strategy() -> None:
    frame = pd.DataFrame({"a": [1, 2]})
    with pytest.raises(StrategyError) as info:
        _eval_predicate(frame, "nope == 1", "group_key", column="a")
    assert info.value.code == "when_expression_error"
    assert info.value.strategy == "group_key"
