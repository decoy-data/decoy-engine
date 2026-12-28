"""Every runner that joins child keys to parent keys first judges the types of the two ends.

A key that finds no parent stays as it is under `preserve` and `warn`, so a runner that joins a
number with a text would give out the child's own keys. `refuse_unmatchable_keys` of
`plan/checks/_relationship_keys.py` is the one judge. A runner calls it, or a preflight that does.

The joins are found by name, with the aliases the shared resolver knows. A new function that starts one of them is a
finding until it is listed: as a runner, which must judge, or as a step inside a listed runner.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.sentry._call_resolution import local_names, resolved_call_scopes

_EXECUTION = Path(__file__).resolve().parents[3] / "src" / "decoy_engine" / "execution"
_JOINS = (
    "_build_carrier",
    "_dispatch_mask_node",
    "_resolve_fk_node",
    "_run_admitted",
    "resolve_fk_keys",
    "resolve_generate_parent_fk_child",
    "resolve_incoming",
)
_JUDGES = ("refuse_unmatchable_keys", "add_judged_schema")
_PREFLIGHTS = {
    "run_chunk_ingest_guards": "_guards.py",
    "run_preflight": "out_of_core/_preflight.py",
}
_RUNNERS = {
    ("_pandas_adapter.py", "run"),
    ("_sequential.py", "run_sequential"),
    ("_pipeline_mixed_route.py", "run_mixed_route"),
    ("out_of_core/_runner.py", "run_fk_out_of_core"),
}
# Steps that a listed runner calls after its judge. The shadow lane repeats a run that was judged.
_STEPS = {
    ("_pandas_adapter.py", "_dispatch_mask_node"),
    ("_pandas_adapter.py", "_resolve_fk_node"),
    ("_mixed_fk_bridge.py", "_resolve_python"),
    ("_pipeline_mixed_route.py", "_build_carrier"),
    ("_pipeline_mixed_route.py", "_run_admitted"),
    ("physical/_shadow_fk.py", "resolve_admitted_fk_node"),
}


def _mentions(tree: ast.AST, target: str) -> set[str]:
    """Each function that names `target`, as a call or as a value it passes on. An import alias
    or a re-binding counts (the shared resolver); a nested function counts by itself."""
    names = local_names(tree, target)
    found: set[str] = set()

    def visit(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            by_name = isinstance(child, ast.Name) and child.id in names
            if by_name or (isinstance(child, ast.Attribute) and child.attr == target):
                found.add(scope)
            is_function = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            visit(child, child.name if is_function else scope)

    visit(tree, "<module>")
    return found - {"<module>"}


def _scopes(source: str, targets: tuple[str, ...]) -> set[str]:
    tree = ast.parse(source)
    return {scope for target in targets for scope in _mentions(tree, target)}


def joining(root: Path) -> set[tuple[str, str]]:
    return {
        (path.relative_to(root).as_posix(), scope)
        for path in sorted(root.rglob("*.py"))
        for scope in _scopes(path.read_text(encoding="utf-8"), _JOINS)
    }


def judges(source: str, function: str) -> bool:
    """The function calls the judge, or a preflight that does."""
    tree = ast.parse(source)
    return any(function in resolved_call_scopes(tree, t) for t in (*_JUDGES, *_PREFLIGHTS))


def test_every_function_that_starts_a_join_is_known() -> None:
    assert joining(_EXECUTION) == _RUNNERS | _STEPS


@pytest.mark.parametrize(("module", "function"), sorted(_RUNNERS))
def test_every_runner_judges(module: str, function: str) -> None:
    assert judges((_EXECUTION / module).read_text(encoding="utf-8"), function)


@pytest.mark.parametrize(("function", "module"), sorted(_PREFLIGHTS.items()))
def test_each_preflight_calls_the_judge(function: str, module: str) -> None:
    source = (_EXECUTION / module).read_text(encoding="utf-8")
    assert function in resolved_call_scopes(ast.parse(source), _JUDGES[0])


def test_the_sentry_sees_a_planted_runner(tmp_path: Path) -> None:
    planted = "from x import resolve_fk_keys as join\ndef run_new(a):\n    return join(a)\n"
    (tmp_path / "_new.py").write_text(planted, encoding="utf-8")
    assert joining(tmp_path) == {("_new.py", "run_new")}
    passed_on = "def run_other(adapter):\n    return guarded(adapter._dispatch_mask_node)\n"
    (tmp_path / "_new.py").write_text(passed_on, encoding="utf-8")
    assert joining(tmp_path) == {("_new.py", "run_other")}
    assert not judges(planted, "run_new")
    assert judges("def run_new(a):\n    refuse_unmatchable_keys(a)\n", "run_new")
