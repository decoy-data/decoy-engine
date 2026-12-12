"""One comparator for a lane against its reference on the same commit (plan 4.4).

`assert_same_result(result, reference, must_differ=(), may_differ=())` projects both sides
with the R3 projection (a run that raised is compared by its failure trace, passed as a dict)
and compares everything. A `must_differ` path has to differ; a `may_differ` path may. Any
other difference fails. A path is a tuple of segments; `"*"` is one segment and a trailing `"**"` is any rest. Values
compare by JSON type and value (`1` and `true` differ), the same comparison the checker uses.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from scripts.dev.check_boundary_diff import diff_paths, matches, show

from tests.unit.execution._r3_project import project


def _as_record(side: Any) -> Any:
    return side if isinstance(side, Mapping) else project(side)


def assert_same_result(
    result: Any,
    reference: Any,
    must_differ: Sequence[tuple[Any, ...]] = (),
    may_differ: Sequence[tuple[Any, ...]] = (),
) -> None:
    differing = diff_paths(_as_record(result), _as_record(reference))
    equal_but_required = [show(p) for p in must_differ if not any(matches(p, d) for d in differing)]
    assert not equal_but_required, f"must differ but are equal: {equal_but_required}"
    allowed = (*must_differ, *may_differ)
    stray = [show(d) for d in differing if not any(matches(p, d) for p in allowed)]
    assert not stray, f"unlisted differences: {stray}"
