"""A per-call record of routing decisions, for diffing the route of a whole suite run.

Off unless `DECOY_ROUTE_LEDGER=<dir>` is set. `tests/conftest.py` calls `install()` from
`pytest_configure`, before any test module is imported, because a test can bind a routing
function at import time and a later patch would miss it.

It wraps three attributes that production code reads through their module:

- `_pipeline_routing.resolve_execution_route`: the route and reason, or the `ExecutionError`
  code when the decision raises.
- `_pipeline_routing.decide_chunk_route`: whether the chunked lane was chosen.
- `_unified_slice.maybe_run_unified_slice`: whether the unified slice admitted the run.

Each call appends one JSON line to `<dir>/<pid>.jsonl`. xdist workers write their own file, so
merge and sort the files before a diff. A test that patches one of these attributes itself hides
its own calls on both sides of a diff. Nothing is recorded in a spawned child process.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

LEDGER_ENV = "DECOY_ROUTE_LEDGER"

_calls: Counter[str] = Counter()
_originals: list[tuple[Any, str, Callable[..., Any]]] = []


def _nodeid() -> str:
    # "tests/x.py::test_y (call)" -> "tests/x.py::test_y"
    return os.environ.get("PYTEST_CURRENT_TEST", "").rsplit(" (", 1)[0]


def _append(directory: Path, **fields: Any) -> None:
    nodeid = _nodeid()
    index = _calls[nodeid]
    _calls[nodeid] += 1
    row = {"nodeid": nodeid, "call_index": index, **fields}
    with (directory / f"{os.getpid()}.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")


def _patch(owner: Any, name: str, make: Callable[[Callable[..., Any]], Callable[..., Any]]) -> None:
    original = getattr(owner, name)
    _originals.append((owner, name, original))
    setattr(owner, name, make(original))


def install() -> bool:
    """Wrap the three routing attributes. Return False, changing nothing, when the env is unset."""
    target = os.environ.get(LEDGER_ENV, "")
    if not target or _originals:
        return False
    directory = Path(target)
    directory.mkdir(parents=True, exist_ok=True)

    from decoy_engine.execution import _pipeline_routing, _unified_slice
    from decoy_engine.execution._errors import ExecutionError

    def wrap_route(original: Callable[..., Any]) -> Callable[..., Any]:
        def resolve(*args: Any, **kwargs: Any) -> Any:
            try:
                route, reason = original(*args, **kwargs)
            except ExecutionError as exc:
                _append(directory, route="raised", reason_or_code=exc.code)
                raise
            _append(directory, route=route, reason_or_code=reason)
            return route, reason

        return resolve

    def wrap_chunk(original: Callable[..., Any]) -> Callable[..., Any]:
        def decide(*args: Any, **kwargs: Any) -> Any:
            result = original(*args, **kwargs)
            _append(directory, chunked=bool(result[1]))
            return result

        return decide

    def wrap_slice(original: Callable[..., Any]) -> Callable[..., Any]:
        def maybe(*args: Any, **kwargs: Any) -> Any:
            result = original(*args, **kwargs)
            _append(directory, unified_admitted=result is not None)
            return result

        return maybe

    _patch(_pipeline_routing, "resolve_execution_route", wrap_route)
    _patch(_pipeline_routing, "decide_chunk_route", wrap_chunk)
    _patch(_unified_slice, "maybe_run_unified_slice", wrap_slice)
    return True


def uninstall() -> None:
    while _originals:
        owner, name, original = _originals.pop()
        setattr(owner, name, original)
    _calls.clear()
