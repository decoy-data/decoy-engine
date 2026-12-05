"""The chunked lane calls the pandas adapter from one place: `oracle_chunk_step`."""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine" / "execution"
SCANNED = [
    "_chunked_oracle.py",
    "native/_chunked_entry.py",
    "native/_dispatch.py",
    "pipeline/_mixed_columns.py",
    "pipeline/_column_partition.py",
]
SCANNED_DIRS = ["chunked", "native/chunked"]
STEP = "chunked/_oracle_step.py"


def _files() -> list[Path]:
    found = [SRC / name for name in SCANNED]
    for folder in SCANNED_DIRS:
        found += sorted((SRC / folder).glob("*.py"))
    return found


def _names(node: ast.AST) -> list[str]:
    out: list[str] = []
    while isinstance(node, (ast.Attribute, ast.Call)):
        if isinstance(node, ast.Attribute):
            out.append(node.attr)
            node = node.value
        else:
            node = node.func
    if isinstance(node, ast.Name):
        out.append(node.id)
    return out


def _is_adapter(node: ast.AST) -> bool:
    return any("adapter" in n for n in _names(node))


def adapter_run_sites(tree: ast.AST) -> list[int]:
    """Lines that call `<...adapter>.run`, a name bound to one, or `getattr(<adapter>, "run")`."""
    aliases: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
            if isinstance(target, ast.Name) and _is_adapter(value):
                aliases.add(target.id)
    sites: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            (
                isinstance(func, ast.Attribute)
                and func.attr == "run"
                and (_is_adapter(func.value) or _root(func.value) in aliases)
            )
            or (isinstance(func, ast.Name) and func.id in aliases)
            or (isinstance(func, ast.Call) and _is_getattr_run(func))
        ):
            sites.append(node.lineno)
    return sites


def _root(node: ast.AST) -> str | None:
    names = _names(node)
    return names[-1] if names else None


def _is_getattr_run(call: ast.Call) -> bool:
    return (
        isinstance(call.func, ast.Name)
        and call.func.id == "getattr"
        and len(call.args) == 2
        and _is_adapter(call.args[0])
        and isinstance(call.args[1], ast.Constant)
        and call.args[1].value == "run"
    )


def test_scan_is_not_empty_and_holds_every_named_file() -> None:
    files = _files()
    assert all(f.is_file() for f in files)
    assert (SRC / STEP).is_file()
    assert len(files) > len(SCANNED)


def test_exactly_one_adapter_call_site_inside_oracle_chunk_step() -> None:
    found: dict[str, list[int]] = {}
    for path in _files():
        sites = adapter_run_sites(ast.parse(path.read_text()))
        if sites:
            found[str(path.relative_to(SRC))] = sites
    assert list(found) == [STEP], found
    assert len(found[STEP]) == 1


def test_the_scanner_sees_each_bypass_spelling() -> None:
    for source in (
        "def f(state):\n    state.adapter.run(1)\n",
        "def f(state):\n    run = state.adapter.run\n    run(1)\n",
        "def f(state):\n    a = state.adapter\n    a.run(1)\n",
        "def f(state):\n    getattr(state.adapter, 'run')(1)\n",
    ):
        assert adapter_run_sites(ast.parse(source)), source
    assert not adapter_run_sites(ast.parse("def f(x):\n    x.go(1)\n"))
