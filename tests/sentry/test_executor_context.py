"""Every executor task and worker thread in `src/decoy_engine/` starts in a copied context.

A worker thread does not inherit the caller's `ContextVar` values. The run's thread budget and the
file-access policy both live in context variables, so a task submitted bare would run with no
budget and no policy. `map_in_context` and `run_in_context` (fileaccess/_entry.py) copy the context
at submit time. This scan fails on:

- `executor.map(...)` on a pool the module built (use `map_in_context`);
- `executor.submit(fn, ...)` on such a pool where `fn` is not a `run_in_context(...)` call;
- `threading.Thread(target=...)` where the target is not a `run_in_context(...)` call.

NATIVE-THREADS-DEFAULT S1b. Mutation that must turn it red: submit the FF1 tasks with a bare
`executor.map`.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"
POOLS = {"ThreadPoolExecutor", "ProcessPoolExecutor"}


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            return func.attr
    return None


def _pool_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.With | ast.AsyncWith):
            for item in node.items:
                if _call_name(item.context_expr) in POOLS and isinstance(
                    item.optional_vars, ast.Name
                ):
                    names.add(item.optional_vars.id)
        elif isinstance(node, ast.Assign) and _call_name(node.value) in POOLS:
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


def violations(source: str, label: str) -> list[str]:
    tree = ast.parse(source)
    pools = _pool_names(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        where = f"{label}:{node.lineno}"
        if (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in pools
        ):
            if func.attr == "map":
                found.append(f"{where} bare pool.map")
            elif func.attr == "submit" and not (
                node.args and _call_name(node.args[0]) == "run_in_context"
            ):
                found.append(f"{where} pool.submit without run_in_context")
        if _call_name(node) == "Thread":
            target = next((k.value for k in node.keywords if k.arg == "target"), None)
            if target is None or _call_name(target) != "run_in_context":
                found.append(f"{where} Thread target without run_in_context")
    return found


def test_every_executor_task_and_thread_copies_the_context() -> None:
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        found += violations(path.read_text(encoding="utf-8"), str(path.relative_to(SRC)))
    assert not found, found


def test_the_ff1_pool_is_scanned_and_a_bare_map_is_caught() -> None:
    fpe = SRC / "execution" / "_strategies" / "_fpe.py"
    text = fpe.read_text(encoding="utf-8")
    assert "ThreadPoolExecutor(" in text and violations(text, "fpe") == []
    bare = text.replace("map_in_context(executor, ", "executor.map(", 1)
    assert bare != text
    assert any("bare pool.map" in v for v in violations(bare, "fpe"))


def test_scanner_flags_a_bare_thread_and_a_bare_submit() -> None:
    assert violations("import threading\nthreading.Thread(target=f).start()\n", "s")
    pool = "from concurrent.futures import ThreadPoolExecutor\nwith ThreadPoolExecutor() as ex:\n    ex.submit(f, 1)\n"
    assert violations(pool, "s")
