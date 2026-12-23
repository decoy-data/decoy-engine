"""Sentry: work nodes come only from the plan's provider bindings, under the run's registry.

Whether a column is a composite, what its group writes and which roles it keeps are decided by
one resolver (`plan/column_access/_bindings.py`). `build_work_list` builds every `WorkNode` from
`plan_bindings(plan, registry).runnable()`, so a route cannot dispatch a plan whose bindings the
registry it runs with refuses. Three rules, by AST over `src/decoy_engine`:

1. `WorkNode(...)` is constructed only in `build_work_list`;
2. `build_work_list` resolves the bindings, and asks for `runnable()`, before its first node;
3. the two unbound readers, `provider_is_composite` and `declared_access`, are called only
   inside `plan/column_access/`, or from a listed module that already holds the answer.

The meta-tests seed each bypass and require the scan to see it.
"""

from __future__ import annotations

import ast
from pathlib import Path

import decoy_engine

ROOT = Path(decoy_engine.__file__).parent
BUILDER = ("execution/_runner.py", "build_work_list")
RESOLVER_PACKAGE = "plan/column_access/"
UNBOUND_READERS = frozenset({"provider_is_composite", "declared_access"})
# Each caller outside the resolver package, with why it cannot disagree with the bindings.
HOLDS_THE_ANSWER = {
    # Passes `node.kind == "composite"`, which `build_work_list` set from the binding.
    "execution/work_order/operations.py": "declared_access",
    # Config-only route eligibility, with the run's registry; no node is built from it.
    "execution/native/_plan.py": "provider_is_composite",
}


def _sources() -> dict[str, str]:
    return {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(ROOT.rglob("*.py"))
    }


def _called(node: ast.Call) -> str:
    func = node.func
    return func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")


def _calls(tree: ast.AST, name: str) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _called(n) == name]


def _functions(tree: ast.AST) -> list[ast.FunctionDef]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]


def scan(sources: dict[str, str]) -> list[str]:
    problems: list[str] = []
    for rel, text in sources.items():
        tree = ast.parse(text)
        inside = {
            id(call)
            for fn in _functions(tree)
            if (rel, fn.name) == BUILDER
            for call in _calls(fn, "WorkNode")
        }
        for call in _calls(tree, "WorkNode"):
            if id(call) not in inside:
                problems.append(f"{rel}:{call.lineno} builds a WorkNode outside build_work_list")
        for fn in _functions(tree):
            if (rel, fn.name) != BUILDER:
                continue
            first_node = min((c.lineno for c in _calls(fn, "WorkNode")), default=0)
            admitted = [
                c.lineno
                for c in _calls(fn, "runnable")
                if isinstance(c.func, ast.Attribute) and _calls(c.func.value, "plan_bindings")
            ]
            if not admitted or min(admitted) > first_node:
                problems.append(f"{rel}::{fn.name} builds a node before its bindings are runnable")
        if rel.startswith(RESOLVER_PACKAGE):
            continue
        for reader in sorted(UNBOUND_READERS):
            if _calls(tree, reader) and HOLDS_THE_ANSWER.get(rel) != reader:
                problems.append(f"{rel} calls {reader} outside the binding resolver")
    return problems


def test_work_nodes_come_only_from_runnable_bindings() -> None:
    assert scan(_sources()) == []


def test_every_listed_exception_is_still_a_caller() -> None:
    sources = _sources()
    for rel, reader in HOLDS_THE_ANSWER.items():
        assert _calls(ast.parse(sources[rel]), reader), rel


def test_the_scan_sees_a_work_list_built_without_admission() -> None:
    sources = _sources()
    rel = BUILDER[0]
    seeded = sources[rel].replace(
        "plan_bindings(plan, registry).runnable()", "plan_bindings(plan, registry)"
    )
    assert seeded != sources[rel]
    sources[rel] = seeded
    assert f"{rel}::build_work_list builds a node before its bindings are runnable" in scan(sources)


def test_the_scan_sees_a_node_built_elsewhere_and_an_unbound_reader() -> None:
    sources = _sources()
    rel = "execution/_sequential.py"
    sources[rel] += (
        "\n\ndef _seeded(plan, registry):\n"
        "    if provider_is_composite('p', registry):\n"
        "        return WorkNode('t', ('c',), 'scalar', 'hash', None, None)\n"
    )
    found = scan(sources)
    assert any(p.startswith(f"{rel}:") and "outside build_work_list" in p for p in found)
    assert f"{rel} calls provider_is_composite outside the binding resolver" in found
