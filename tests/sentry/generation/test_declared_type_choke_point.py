"""GSA-TYPE-FIX T6: one Arrow type per admitted column, on every route.

`classify_plan` fixes the type of each admitted column from the config. The whole-table builder
`arrow_table` reads it through its required `declared_types` keyword, which a caller fills from
`admitted_types`. This scan walks every module of `src/decoy_engine/` and fails when:

- an eligible `ColumnAdmission` is built anywhere but inside `admit`;
- an `arrow_table(...)` call (by name, by alias or through a module attribute) omits the keyword;
- the keyword value does not come from `admitted_types`, outside the allowlist.

The allowlist is a ratchet: it may shrink and never grows.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
ADMIT_HOME = ("generation/_admission.py", "admit")
# The aggregate post-pass rebuilds one `derived_aggregate` column. That kind is declined, so it has
# no admitted type, and the builder only applies its declared `output_type` cast there.
ALLOWED_EMPTY_MAPPING = {"generation/relational/_aggregate.py"}


def _functions(tree: ast.AST) -> dict[int, list[ast.AST]]:
    """Each node's chain of enclosing functions, outermost first."""
    chains: dict[int, list[ast.AST]] = {}

    def visit(node: ast.AST, chain: list[ast.AST]) -> None:
        chains[id(node)] = chain
        inner = (
            [*chain, node] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else chain
        )
        for child in ast.iter_child_nodes(node):
            visit(child, inner)

    visit(tree, [])
    return chains


def _builder_names(tree: ast.AST) -> set[str]:
    names = {"arrow_table"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names |= {a.asname for a in node.names if a.name == "arrow_table" and a.asname}
    return names


def _is_builder_call(node: ast.Call, names: set[str]) -> bool:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id in names
    return isinstance(func, ast.Attribute) and func.attr == "arrow_table"


def _calls(root: ast.AST, name: str) -> list[ast.Call]:
    return [
        n
        for n in ast.walk(root)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name
    ]


def _root_name(node: ast.AST) -> str | None:
    while isinstance(node, (ast.Subscript, ast.Attribute, ast.Call)):
        node = node.value if not isinstance(node, ast.Call) else node.func
    return node.id if isinstance(node, ast.Name) else None


def _comes_from_admitted_types(value: ast.AST, scope: ast.AST) -> bool:
    if _calls(value, "admitted_types"):
        return True
    root = _root_name(value)
    for node in ast.walk(scope):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == root for t in node.targets
        ):
            if _calls(node.value, "admitted_types"):
                return True
    return False


def scan_builder_calls(source: str, rel: str) -> list[str]:
    tree = ast.parse(source)
    chains = _functions(tree)
    names = _builder_names(tree)
    bad: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and _is_builder_call(node, names)):
            continue
        where = f"{rel}:{node.lineno}"
        kw = next((k for k in node.keywords if k.arg == "declared_types"), None)
        if kw is None:
            bad.append(f"{where} calls arrow_table without declared_types")
            continue
        chain = chains[id(node)]
        scope = chain[0] if chain else tree
        if rel in ALLOWED_EMPTY_MAPPING:
            if not (isinstance(kw.value, ast.Dict) and not kw.value.keys):
                bad.append(f"{where} allowlisted site must pass an empty mapping")
        elif not _comes_from_admitted_types(kw.value, scope):
            bad.append(f"{where} declared_types does not come from admitted_types")
    return bad


def scan_admissions(source: str, rel: str) -> list[str]:
    tree = ast.parse(source)
    chains = _functions(tree)
    bad: list[str] = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "ColumnAdmission"
        ):
            continue
        eligible = next((k.value for k in node.keywords if k.arg == "eligible"), None)
        if eligible is None and len(node.args) > 3:
            eligible = node.args[3]
        if isinstance(eligible, ast.Constant) and eligible.value is False:
            continue
        home = [f.name for f in chains[id(node)] if isinstance(f, ast.FunctionDef)]
        if not (rel == ADMIT_HOME[0] and ADMIT_HOME[1] in home):
            bad.append(f"{rel}:{node.lineno} builds a ColumnAdmission outside admit")
    return bad


def _violations() -> list[str]:
    bad: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        text = path.read_text(encoding="utf-8")
        bad += scan_admissions(text, rel)
        bad += scan_builder_calls(text, rel)
    return bad


def test_every_arrow_table_caller_passes_admitted_types_and_only_admit_builds_eligible() -> None:
    assert _violations() == []


def test_the_scan_sees_the_five_callers_so_it_cannot_go_empty() -> None:
    seen = 0
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = _builder_names(tree)
        seen += sum(
            1 for n in ast.walk(tree) if isinstance(n, ast.Call) and _is_builder_call(n, names)
        )
    assert seen == 5


def test_the_allowlist_holds_one_site() -> None:
    assert {"generation/relational/_aggregate.py"} == ALLOWED_EMPTY_MAPPING


@pytest.mark.parametrize(
    "snippet",
    [
        "arrow_table(d, table_name='t', statistical_specs={})",
        "from a import arrow_table as at\nat(d, table_name='t', statistical_specs={})",
        "m.arrow_table(d, table_name='t', statistical_specs={})",
        "arrow_table(d, declared_types={}, table_name='t', statistical_specs={})",
        "def f(c):\n    x = {}\n    arrow_table(d, declared_types=x)",
    ],
)
def test_seeded_builder_bypass_is_seen(snippet: str) -> None:
    assert scan_builder_calls(snippet, "generation/other.py")


def test_a_call_fed_by_admitted_types_passes() -> None:
    src = (
        "def f(c):\n"
        "    adm = admitted_types(c)\n"
        "    def g(d):\n"
        "        return arrow_table(d, declared_types=adm['t'])\n"
    )
    assert not scan_builder_calls(src, "generation/other.py")


@pytest.mark.parametrize(
    "snippet",
    [
        "def classify_x():\n    return ColumnAdmission('t', 'c', 'k', True, 'eligible')",
        "def admit():\n    pass\nx = ColumnAdmission('t', 'c', 'k', eligible=True)",
        "x = ColumnAdmission('t', 'c', 'k', ok, 'r')",
    ],
)
def test_seeded_eligible_admission_outside_admit_is_seen(snippet: str) -> None:
    assert scan_admissions(snippet, "generation/_admission.py")
