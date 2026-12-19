"""The FK facade and the leaf choose the same integer range, and the FK messages stay."""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from decoy_engine.execution import _fk_keys
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.internal.exact_values import exact_int_array


@pytest.mark.parametrize(
    "values",
    [[1, None], [2**63, None], [-(2**63), 5], [2**64 - 1, None, 0]],
)
def test_fk_array_is_the_leaf_array(values: list[Any]) -> None:
    fk = _fk_keys.fk_nullable_int_array(values)
    leaf = exact_int_array(values)
    assert fk.dtype == leaf.dtype
    assert pd.Series(fk).astype(object).tolist() == pd.Series(leaf).astype(object).tolist()


def test_fk_array_does_not_choose_its_own_range() -> None:
    """The representation rule is one function: the FK module holds no range constants."""
    for name in ("_INT64_MIN", "_INT64_MAX", "_UINT64_MAX"):
        assert not hasattr(_fk_keys, name)


@pytest.mark.parametrize(
    ("values", "text"),
    [
        ([2**64], "a resolved key exceeds the UInt64 range."),
        ([-(2**63) - 1], "a resolved key is below the Int64 range."),
        ([-1, 2**63], "a resolved key cannot share one lossless nullable UInt64 array."),
    ],
)
def test_fk_messages_are_unchanged(values: list[int], text: str) -> None:
    with pytest.raises(ExecutionError) as exc:
        _fk_keys.fk_nullable_int_array(values, table="t", column="c")
    assert str(exc.value).endswith(text) or text in str(exc.value)
