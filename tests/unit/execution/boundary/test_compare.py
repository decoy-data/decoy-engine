"""C0 acceptance: `assert_same_result` is strict about differences it was not told about."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from tests.unit.execution.boundary._compare import assert_same_result

_RECORD: dict[str, Any] = {
    "tables": {"t": {"rows": {"a": [1, 2]}, "field_metadata": {}}},
    "warnings": ["w1"],
    "quality_metrics": {"unified_slice_decline": {"code": "x"}, "execution": {"mode": "ff"}},
}


def _changed(path: list[str], value: Any) -> dict[str, Any]:
    out = copy.deepcopy(_RECORD)
    node: Any = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return out


def test_an_unlisted_difference_fails() -> None:
    other = _changed(["tables", "t", "rows"], {"a": [1, 3]})
    with pytest.raises(AssertionError, match="unlisted"):
        assert_same_result(other, _RECORD, may_differ=(("warnings", "**"),))


def test_a_listed_difference_passes() -> None:
    other = _changed(["warnings"], ["w2"])
    assert_same_result(other, _RECORD, may_differ=(("warnings", "**"),))
    other = _changed(["quality_metrics", "unified_slice_decline"], {"code": "y"})
    assert_same_result(
        other, _RECORD, must_differ=(("quality_metrics", "unified_slice_decline", "**"),)
    )


def test_a_must_differ_path_that_is_equal_fails() -> None:
    with pytest.raises(AssertionError, match="must differ"):
        assert_same_result(copy.deepcopy(_RECORD), _RECORD, must_differ=(("warnings", "**"),))


def test_a_value_of_another_json_type_is_a_difference() -> None:
    """`1` and `true` are equal in Python and different in JSON."""
    other = _changed(["tables", "t", "rows"], {"a": [True, 2]})
    with pytest.raises(AssertionError, match=r"rows"):
        assert_same_result(other, _RECORD)


def test_a_dotted_key_is_not_a_nested_path() -> None:
    nested = {"a": {"b": 1}}
    flat = {"a.b": 1}
    with pytest.raises(AssertionError, match="unlisted"):
        assert_same_result(flat, nested)


def test_an_index_pattern_matches_that_index_only() -> None:
    other = _changed(["warnings"], ["w1", "w2"])
    assert_same_result(other, _RECORD, may_differ=(("warnings", 1),))
    with pytest.raises(AssertionError, match="unlisted"):
        assert_same_result(other, _RECORD, may_differ=(("warnings", 0),))


def test_a_failing_run_compares_its_trace() -> None:
    trace: dict[str, Any] = {
        "exception": {"type": "E", "code": "c"},
        "sink_calls": ["abort"],
        "published_files": [],
    }
    assert_same_result(copy.deepcopy(trace), trace)
    other = copy.deepcopy(trace)
    other["exception"]["code"] = "d"
    with pytest.raises(AssertionError, match="code"):
        assert_same_result(other, trace)
    other = copy.deepcopy(trace)
    other["sink_calls"] = []
    with pytest.raises(AssertionError, match="sink_calls"):
        assert_same_result(other, trace)


def test_an_integer_zero_is_not_a_recorded_false() -> None:
    record = {"execution": {"outputs_streamed": False}}
    with pytest.raises(AssertionError, match="outputs_streamed"):
        assert_same_result({"execution": {"outputs_streamed": 0}}, record)


def test_a_negative_zero_is_not_a_recorded_zero() -> None:
    with pytest.raises(AssertionError, match="x"):
        assert_same_result({"x": -0.0}, {"x": 0.0})
