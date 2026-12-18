"""One route-name map: the label route and the run record's ``execution_mode`` share it.

Plan: docs/plans/2026-12-14-route-output-agree.md, section 4.1 and slice E1.
"""

from __future__ import annotations

from typing import get_args

import pytest

from decoy_engine.run_result import ROUTE_NAMES, route_name
from decoy_engine.run_result._build import _route
from decoy_engine.run_result._model import ExecutionMode
from decoy_engine.run_result._route_names import ROUTE_AUTO_CHUNK, ROUTE_UNKNOWN


class _View:
    def __init__(self, route: str) -> None:
        self.route = route
        self.reason_code = None


def _run_record_mode(route: str) -> str | None:
    return _route(_View(route), False, None, None).execution_mode


@pytest.mark.parametrize("name", sorted(ROUTE_NAMES))
def test_every_route_name_reads_the_same_in_the_run_record(name: str) -> None:
    modes = set(get_args(ExecutionMode)) - {"other"}
    got = _run_record_mode(name)
    if name == ROUTE_UNKNOWN:
        assert got is None
    elif name in modes:
        assert got == route_name(name) == name
    else:
        # A name outside the frozen enum reads "other" in the run record only.
        assert name == "mixed"
        assert got == "other"
        assert route_name(name) == "mixed"


def test_the_auto_chunk_alias_and_the_chunked_lane_are_one_name() -> None:
    assert route_name(ROUTE_AUTO_CHUNK) == "chunked"
    assert route_name("full_frame", "chunked") == "chunked"
    assert route_name("sequential", None) == "sequential"
    assert _run_record_mode(ROUTE_AUTO_CHUNK) == "chunked"


def test_a_later_route_reads_other_never_raises() -> None:
    assert _run_record_mode("some_later_route") == "other"
