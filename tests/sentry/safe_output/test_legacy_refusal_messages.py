"""Shrink-only count of legacy text arguments to the coded families.

`ExecutionError` and `PlanCompileError` drop a ``message=`` or positional message at construction
(`_execution_error.install_text`), so these calls are not a leak. Each one is detail a raise site
still writes and the user no longer sees; the V1.x work moves them to `SafeText.const` literals or
checked fields and lowers ``LEGACY_CALLS``. The count must equal the live figure, so a removal
lowers it in the same change and a new call fails here.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"

# Constructor name -> index of its positional message, or None when it has none.
FAMILY: dict[str, int | None] = {
    "ExecutionError": None,
    "StrategyError": None,
    "DeclaredCastRouteError": None,
    "DeclaredCastValueError": None,
    "QuarantineError": None,
    "CgroupMappingError": 0,
    "NativeChunkSchemaDriftError": 0,
    "PlanCompileError": 2,
    "NamespaceConfigError": 2,
    "DateShiftWindowError": 2,
}
LEGACY_CALLS = 485


def _legacy(call: ast.Call) -> bool:
    name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
    if name not in FAMILY:
        return False
    if any(kw.arg == "message" for kw in call.keywords):
        return True
    at = FAMILY[name]
    return at is not None and len(call.args) > at


def legacy_calls(root: Path = SRC) -> int:
    total = 0
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text("utf-8"))
        total += sum(1 for node in ast.walk(tree) if isinstance(node, ast.Call) and _legacy(node))
    return total


def test_the_legacy_call_count_only_goes_down() -> None:
    assert legacy_calls() == LEGACY_CALLS


def test_the_scan_sees_each_legacy_shape() -> None:
    source = (
        "ExecutionError(code='a', message='m')\n"
        "x.StrategyError(code='a', strategy='s', message='m')\n"
        "PlanCompileError('a', 'p', 'm')\n"
        "NativeChunkSchemaDriftError('m', table='t', chunk_index=1, detail='columns')\n"
        "PlanCompileError('a', 'p')\n"
        "ExecutionError(code='a')\n"
    )
    calls = [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call)]
    assert sum(_legacy(c) for c in calls) == 4
