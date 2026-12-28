"""Fail a test that misses an autouse fixture of a conftest.py above it.

A lost fixture does not have to make a test fail: a test can pass because what would have made it
strict never ran. This reads each conftest.py for functions decorated with `autouse=True` and
checks before each test that it has them. An autouse fixture that a conftest.py
only imports is not seen.
"""

from __future__ import annotations

import ast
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


def pytest_runtest_setup(item: pytest.Item) -> None:
    names = getattr(item, "fixturenames", None)
    if names is None:
        return
    root = item.config.rootpath
    lost = [
        f"{name} of {path}" for path, name in _wanted(item.path.parent, root) if name not in names
    ]
    if lost:
        pytest.fail(
            "autouse fixtures not applied (tests/_autouse_guard.py): " + ", ".join(lost),
            pytrace=False,
        )
