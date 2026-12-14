"""Every capacity refusal on a linked job is built by `fk_capacity_refusal`.

The factory (`execution/_errors.py`) is the one place that picks the code and writes the text, so
the text stays value-free and the code follows the case type. A second site that builds
`ExecutionError(code=<one of these codes>)` itself is a second copy that can drift, so the scan
fails on it. Both spellings are seen: the registry constant (`reasons.runtime.X`) and the wire
string. The scan reads the syntax tree, so a rename or an alias of `ExecutionError` is still found
when it is imported by name.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).parents[2] / "src" / "decoy_engine"
FACTORY_HOME = SRC / "execution" / "_errors.py"
_CONSTANTS = {
    "FK_FULL_FRAME_OOM_RISK_REJECTED",
    "FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED",
    "FK_SEQUENTIAL_CAPACITY_EXCEEDED",
}
_WIRE = {name.lower() for name in _CONSTANTS}


def _names_a_capacity_code(node: ast.expr) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and sub.attr in _CONSTANTS:
            return True
        if isinstance(sub, ast.Name) and sub.id in _CONSTANTS:
            return True
        if isinstance(sub, ast.Constant) and sub.value in _WIRE:
            return True
    return False


def _execution_error_names(tree: ast.AST) -> set[str]:
    """Local names bound to `ExecutionError`, through `import ... as` and `from ... import`."""
    names = {"ExecutionError"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "ExecutionError":
                    names.add(alias.asname or alias.name)
    return names


def direct_raises(source: str) -> list[int]:
    """Line numbers of `ExecutionError(code=<capacity code>)` calls in `source`."""
    tree = ast.parse(source)
    names = _execution_error_names(tree)
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        callee = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if callee not in names:
            continue
        if any(kw.arg == "code" and _names_a_capacity_code(kw.value) for kw in node.keywords):
            lines.append(node.lineno)
    return lines


def test_no_capacity_refusal_is_built_outside_the_factory() -> None:
    offenders = [
        f"{path.relative_to(SRC)}:{line}"
        for path in sorted(SRC.rglob("*.py"))
        if path != FACTORY_HOME
        for line in direct_raises(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_the_scan_finds_a_direct_raise() -> None:
    constant = (
        "from decoy_engine.execution._errors import ExecutionError\n"
        "raise ExecutionError(code=reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED, message='x')\n"
    )
    wire = "raise ExecutionError(code='fk_full_frame_oom_risk_rejected_estimated')\n"
    aliased = (
        "from decoy_engine.execution._errors import ExecutionError as Boom\n"
        "raise Boom(code=FK_SEQUENTIAL_CAPACITY_EXCEEDED)\n"
    )
    other = "raise ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING)\n"
    assert direct_raises(constant) == [2]
    assert direct_raises(wire) == [1]
    assert direct_raises(aliased) == [2]
    assert direct_raises(other) == []
