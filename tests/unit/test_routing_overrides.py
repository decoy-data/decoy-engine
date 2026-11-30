"""AT-5: `override_routing` and the `routing_overrides` fixture set and restore the two flags."""

from __future__ import annotations

import pytest

from decoy_engine.execution import _pipeline_routing
from tests._routing_overrides import RoutingSetter, override_routing


def _flags() -> tuple[bool, bool]:
    return (
        _pipeline_routing.USE_BYTE_ESTIMATE_ROUTING,
        _pipeline_routing.USE_PROBE_ROUTING,
    )


def test_a_block_sets_both_flags_and_restores_the_prior_values() -> None:
    before = _flags()
    with override_routing(byte_estimate=False, probe=False):
        assert _flags() == (False, False)
    assert _flags() == before


def test_an_exception_in_the_block_still_restores_the_flags() -> None:
    before = _flags()
    with pytest.raises(RuntimeError, match="boom"):
        with override_routing(byte_estimate=False, probe=False):
            raise RuntimeError("boom")
    assert _flags() == before


def test_a_flag_left_as_none_is_not_touched() -> None:
    before = _flags()
    with override_routing(probe=False):
        assert _flags() == (before[0], False)
    assert _flags() == before


def test_nested_blocks_restore_the_outer_values_on_inner_exit() -> None:
    before = _flags()
    with override_routing(byte_estimate=False):
        with override_routing(probe=False):
            assert _flags() == (False, False)
        assert _flags() == (False, before[1])
        with override_routing(byte_estimate=False):
            assert _flags() == (False, before[1])
        assert _flags() == (False, before[1])
    assert _flags() == before


def test_a_block_inside_the_fixture_setter_restores_the_fixture_value(
    routing_overrides: RoutingSetter,
) -> None:
    before = _flags()
    routing_overrides(byte_estimate=False)
    with override_routing(byte_estimate=True, probe=False):
        assert _flags() == (True, False)
    assert _flags() == (False, before[1])
    with override_routing(byte_estimate=False):
        assert _flags() == (False, before[1])
    assert _flags() == (False, before[1])


def test_the_fixture_value_is_gone_in_the_next_test() -> None:
    assert _flags() == (True, True)
