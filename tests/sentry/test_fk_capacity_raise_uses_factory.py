"""Every capacity refusal on a linked job is built by `fk_capacity_refusal`.

The factory (`execution/_errors.py`) is the one place that picks the code and writes the text, so
the text stays value-free and the code follows the case type. A second site that builds
`ExecutionError(code=<one of these codes>)` itself is a second copy that can drift, so the scan
fails on it. The scan reads the syntax tree and follows the ways a code reaches the keyword:

- the registry constant (`reasons.runtime.X`) or the wire string;
- a local variable assigned from either, inside the same function;
- a module-level alias (`EXC_X: Final = reasons.runtime.X`) and any name imported from a module
  that defines one, with or without `as`, including `module.EXC_X` access;
- `ExecutionError` imported under another name or reached as an attribute.

The only exemption is the body of `fk_capacity_refusal` itself. Another helper in the same module
is scanned like any other site.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).parents[2] / "src" / "decoy_engine"
FACTORY_HOME = SRC / "execution" / "_errors.py"
FACTORY = "fk_capacity_refusal"
_CONSTANTS = frozenset(
    {
        "FK_FULL_FRAME_OOM_RISK_REJECTED",
        "FK_FULL_FRAME_OOM_RISK_REJECTED_ESTIMATED",
        "FK_SEQUENTIAL_CAPACITY_EXCEEDED",
    }
)
_WIRE = frozenset(name.lower() for name in _CONSTANTS)


def _names_a_code(node: ast.AST | None, bound: frozenset[str]) -> bool:
    """True when the expression holds a capacity constant, a bound name or a wire string."""
    if node is None:
        return False
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and (sub.attr in _CONSTANTS or sub.attr in bound):
            return True
        if isinstance(sub, ast.Name) and (sub.id in _CONSTANTS or sub.id in bound):
            return True
        if isinstance(sub, ast.Constant) and sub.value in _WIRE:
            return True
    return False


def _module_aliases(tree: ast.Module, bound: frozenset[str]) -> set[str]:
    """Names this module binds to a capacity code at module level or through an import."""
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and _names_a_code(node.value, bound):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found.update(t.id for t in targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in _CONSTANTS or alias.name in bound:
                    found.add(alias.asname or alias.name)
    return found


def bound_names(trees: list[ast.Module]) -> frozenset[str]:
    """Every module-level name, in any module, that carries a capacity code (to a fixed point)."""
    bound: frozenset[str] = frozenset()
    while True:
        grown = bound.union(*(_module_aliases(tree, bound) for tree in trees))
        if grown == bound:
            return bound
        bound = grown


def _execution_error_names(tree: ast.AST) -> set[str]:
    names = {"ExecutionError"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "ExecutionError":
                    names.add(alias.asname or alias.name)
    return names


def _local_names(scope: ast.AST, bound: frozenset[str]) -> frozenset[str]:
    """Names a function assigns from a capacity code, so `code = X; ExecutionError(code=code)`."""
    local: set[str] = set()
    changed = True
    while changed:
        changed = False
        for node in ast.walk(scope):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and _names_a_code(
                node.value, bound | local
            ):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name) and target.id not in local:
                        local.add(target.id)
                        changed = True
    return frozenset(local)


def direct_raises(
    source: str, bound: frozenset[str] = frozenset(), *, exempt_function: str | None = None
) -> list[int]:
    """Line numbers of `ExecutionError(code=<capacity code>)` calls outside the exempt function."""
    tree = ast.parse(source)
    names = _execution_error_names(tree)
    bound = bound | _module_aliases(tree, bound)
    lines: list[int] = []

    def visit(node: ast.AST, scope_names: frozenset[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if child.name == exempt_function:
                    continue
                visit(child, scope_names | _local_names(child, bound | scope_names))
                continue
            if isinstance(child, ast.Call):
                func = child.func
                callee = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if callee in names and any(
                    kw.arg == "code" and _names_a_code(kw.value, bound | scope_names)
                    for kw in child.keywords
                ):
                    lines.append(child.lineno)
            visit(child, scope_names)

    visit(tree, frozenset())
    return sorted(lines)


def _all_trees() -> dict[Path, ast.Module]:
    return {p: ast.parse(p.read_text(encoding="utf-8")) for p in sorted(SRC.rglob("*.py"))}


def test_no_capacity_refusal_is_built_outside_the_factory() -> None:
    trees = _all_trees()
    bound = bound_names(list(trees.values()))
    offenders = []
    for path in trees:
        exempt = FACTORY if path == FACTORY_HOME else None
        source = path.read_text(encoding="utf-8")
        offenders += [
            f"{path.relative_to(SRC)}:{line}"
            for line in direct_raises(source, bound, exempt_function=exempt)
        ]
    assert offenders == []


def test_the_live_tree_binds_the_physical_alias() -> None:
    bound = bound_names(list(_all_trees().values()))
    assert "EXC_FK_FULL_FRAME_OOM_RISK_REJECTED" in bound


_IMPORT = "from decoy_engine.execution._errors import ExecutionError\n"
_BOUND = frozenset({"EXC_FK_FULL_FRAME_OOM_RISK_REJECTED"})


def test_the_scan_finds_the_direct_spellings() -> None:
    constant = (
        _IMPORT + "raise ExecutionError(code=reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED)\n"
    )
    wire = "raise ExecutionError(code='fk_full_frame_oom_risk_rejected_estimated')\n"
    aliased_class = (
        "from decoy_engine.execution._errors import ExecutionError as Boom\n"
        "raise Boom(code=FK_SEQUENTIAL_CAPACITY_EXCEEDED)\n"
    )
    other = _IMPORT + "raise ExecutionError(code=reasons.runtime.CYCLIC_WORK_ORDERING)\n"
    assert direct_raises(constant) == [2]
    assert direct_raises(wire) == [1]
    assert direct_raises(aliased_class) == [2]
    assert direct_raises(other) == []


def test_the_scan_finds_a_local_variable_bypass() -> None:
    source = (
        _IMPORT
        + "def build():\n"
        + "    code = reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED\n"
        + "    return ExecutionError(code=code)\n"
    )
    assert direct_raises(source) == [4]
    harmless = (
        _IMPORT
        + "def build():\n"
        + "    code = reasons.runtime.CYCLIC_WORK_ORDERING\n"
        + "    return ExecutionError(code=code)\n"
    )
    assert direct_raises(harmless) == []


def test_the_scan_finds_a_module_alias_bypass() -> None:
    source = (
        _IMPORT
        + "from decoy_engine.execution.physical._reasons import EXC_FK_FULL_FRAME_OOM_RISK_REJECTED\n"
        + "def build():\n"
        + "    return ExecutionError(code=EXC_FK_FULL_FRAME_OOM_RISK_REJECTED)\n"
    )
    assert direct_raises(source, _BOUND) == [4]


def test_the_scan_finds_an_import_as_bypass() -> None:
    renamed = (
        _IMPORT
        + "from decoy_engine.execution.physical._reasons import (\n"
        + "    EXC_FK_FULL_FRAME_OOM_RISK_REJECTED as REJECTED,\n"
        + ")\n"
        + "def build():\n"
        + "    return ExecutionError(code=REJECTED)\n"
    )
    module = (
        _IMPORT
        + "import decoy_engine.execution.physical._reasons as physical\n"
        + "def build():\n"
        + "    return ExecutionError(code=physical.EXC_FK_FULL_FRAME_OOM_RISK_REJECTED)\n"
    )
    assert direct_raises(renamed, _BOUND) == [6]
    assert direct_raises(module, _BOUND) == [4]


def test_the_scan_finds_a_second_helper_beside_the_factory() -> None:
    source = (
        _IMPORT
        + f"def {FACTORY}():\n"
        + "    return ExecutionError(code=reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED)\n"
        + "def other_helper():\n"
        + "    return ExecutionError(code=reasons.runtime.FK_FULL_FRAME_OOM_RISK_REJECTED)\n"
    )
    assert direct_raises(source, exempt_function=FACTORY) == [5]
    assert direct_raises(source) == [3, 5]
