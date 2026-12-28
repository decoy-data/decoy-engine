"""Stop a run in which a test misses an autouse fixture of a conftest.py above it.

A lost fixture does not have to make a test fail: a test can pass because what would have made it
strict never ran. This reads each conftest.py for functions decorated with `autouse=True` and
checks every collected item, before any deselection, so `-k`, `xfail` and `--pyargs` cannot hide a
loss. An autouse fixture that a conftest.py only imports is not seen.
"""

from __future__ import annotations

import ast
import collections
import functools
from pathlib import Path

import pytest


def _autouse_name(node: ast.stmt) -> str | None:
    if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return None
    for call in node.decorator_list:
        if not isinstance(call, ast.Call):
            continue
        given = {k.arg: k.value.value for k in call.keywords if isinstance(k.value, ast.Constant)}
        if given.get("autouse") is True:
            return str(given.get("name") or node.name)
    return None


@functools.cache
def _wanted(folder: Path, root: Path) -> tuple[tuple[str, str], ...]:
    """`(conftest path, fixture name)` of every autouse fixture that applies in `folder`."""
    if folder != root and root not in folder.parents:
        return ()
    above = () if folder == root else _wanted(folder.parent, root)
    conftest = folder / "conftest.py"
    if not conftest.is_file():
        return above
    names = (_autouse_name(n) for n in ast.parse(conftest.read_bytes()).body)
    rel = conftest.relative_to(root).as_posix()
    return above + tuple((rel, name) for name in names if name)


def check_autouse(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Stop the session when an item lacks an autouse fixture. Call it before any deselection."""
    root = config.rootpath
    lost: collections.Counter[tuple[str, str]] = collections.Counter()
    first: dict[tuple[str, str], str] = {}
    for item in items:
        names = getattr(item, "fixturenames", None)
        if names is None:
            continue
        for want in _wanted(item.path.parent, root):
            if want[1] not in names:
                lost[want] += 1
                first.setdefault(want, item.nodeid)
    if not lost:
        return
    message = "\n".join(
        ["autouse fixtures were not applied (tests/_autouse_guard.py):"]
        + [f"{n} tests lack {w[1]} of {w[0]}, first {first[w]}" for w, n in sorted(lost.items())]
    )
    if not hasattr(config, "workerinput"):
        raise pytest.UsageError(message)
    # An xdist worker that raises reaches the controller only as a crash. A failed collect report
    # arrives with its text, and with no items nothing runs.
    items.clear()
    report = pytest.CollectReport("tests/_autouse_guard.py", "failed", message, [])
    config.hook.pytest_collectreport(report=report)
