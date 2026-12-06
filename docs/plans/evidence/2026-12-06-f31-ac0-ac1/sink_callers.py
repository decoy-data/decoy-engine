"""Caller tables for the F31 AC1 sink boundaries, read from the CLI syntax tree.

Usage: python3 -I sink_callers.py MODE SRC [SEED ...]
  SRC   the CLI package folder, `<cli checkout>/src/decoy`
  MODE  helpers    every function that forwards one of its own parameters into `emit_error` or
                   into another such helper (fixpoint), with its call count
        emit       every direct `emit_error` call and the kind of its message and hint
        checks     every `add_pass`, `add_warn` and `add_fail` call and the kind of its message
        findings   every `GateFinding(...)` call and the kind of its message
        raises     every `raise Class(...)` whose first argument is not a string literal
  SEED  `path:name`, a function to count as a helper although the walk does not find it: it
        writes its own error line, or it forwards text made from a parameter (`str(exc)`) and
        not the parameter itself. For `helpers` only

Rows are tab separated and carry no source text: `path:line`, a name, a kind and a count.
Kinds: literal, fstring, name, attr, call:<function>, other, absent, none.

Limits of a syntax walk. A call is matched by name: a plain name in the defining module or in a
module that imports that name, and for a method or a nested function an attribute or name call in
the same folder. `functools.partial`, a dict of callables and `getattr` by string are not seen.
"""

from __future__ import annotations

import ast
import builtins
import sys
from collections import Counter
from pathlib import Path

CHECK_ADDERS = frozenset({"add_pass", "add_warn", "add_fail"})
BUILTIN_ERRORS = frozenset(
    name
    for name, obj in vars(builtins).items()
    if isinstance(obj, type) and issubclass(obj, BaseException)
)


def called_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def kind(node: ast.expr | None) -> str:
    if node is None:
        return "absent"
    if isinstance(node, ast.Constant):
        return "none" if node.value is None else "literal"
    if isinstance(node, ast.JoinedStr):
        return "fstring"
    if isinstance(node, ast.Name):
        return "name"
    if isinstance(node, ast.Attribute):
        return "attr"
    if isinstance(node, ast.Call):
        return f"call:{called_name(node) or '?'}"
    return "other"


def keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def load(src: Path) -> dict[str, ast.Module]:
    return {
        str(path.relative_to(src)): ast.parse(path.read_text(encoding="utf-8"))
        for path in sorted(src.rglob("*.py"))
    }


class Func:
    """One function definition and where it sits."""

    def __init__(self, path: str, node: ast.FunctionDef, owner: ast.AST | None, method: bool):
        self.path, self.node, self.owner, self.method = path, node, owner, method
        args = node.args
        self.params = [a.arg for a in [*args.posonlyargs, *args.args]]
        self.keyword_only = [a.arg for a in args.kwonlyargs]
        self.protected: set[str] = set()
        self.calls = 0


def collect(path: str, tree: ast.Module) -> list[Func]:
    found: list[Func] = []

    def walk(node: ast.AST, owner: ast.AST | None, in_class: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.append(Func(path, child, owner, in_class))  # type: ignore[arg-type]
                walk(child, child, False)
            elif isinstance(child, ast.ClassDef):
                walk(child, child, True)
            else:
                walk(child, owner, in_class)

    walk(tree, None, False)
    return found


def own_calls(func: ast.AST):
    """Calls in the body of `func`, not in a function nested inside it."""
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            yield node
        stack.extend(ast.iter_child_nodes(node))


def module_path(
    module: str | None, level: int, here: str, trees: dict[str, ast.Module]
) -> str | None:
    """The tree key of an imported module, or None when it is outside the package."""
    parts = [p for p in (module or "").split(".") if p]
    if level:
        base = list(Path(here).parent.parts)
        parts = [*base[: len(base) - (level - 1)], *parts]
    elif parts and parts[0] == "decoy":
        parts = parts[1:]
    else:
        return None
    stem = "/".join(parts)
    for candidate in (f"{stem}.py", f"{stem}/__init__.py" if stem else "__init__.py"):
        if candidate in trees:
            return candidate
    return None


class Index:
    """Resolves a call to the function it names, by scope and by import."""

    def __init__(self, trees: dict[str, ast.Module]):
        self.funcs = [f for path, tree in trees.items() for f in collect(path, tree)]
        self.top = {(f.path, f.node.name): f for f in self.funcs if f.owner is None}
        self.by_node = {id(f.node): f for f in self.funcs}
        self.names: dict[str, dict[str, tuple[str, str]]] = {}  # path -> alias -> (module, name)
        self.modules: dict[str, dict[str, str]] = {}  # path -> alias -> module
        for path, tree in trees.items():
            names, modules = self.names.setdefault(path, {}), self.modules.setdefault(path, {})
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    source = module_path(node.module, node.level, path, trees)
                    for alias in node.names:
                        shown = alias.asname or alias.name
                        dotted = f"{node.module}.{alias.name}" if node.module else alias.name
                        child = module_path(dotted, node.level, path, trees)
                        if child is not None:
                            modules[shown] = child
                        elif source is not None:
                            names[shown] = (source, alias.name)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        target = module_path(alias.name, 0, path, trees)
                        if target is not None and alias.asname:
                            modules[alias.asname] = target

    def exported(self, module: str, name: str, depth: int = 0) -> Func | None:
        if (module, name) in self.top:
            return self.top[(module, name)]
        if depth < 3 and name in self.names.get(module, {}):  # a facade re-export
            return self.exported(*self.names[module][name], depth + 1)
        return None

    def resolve(self, call: ast.Call, caller: Func | None, path: str) -> Func | None:
        func = call.func
        if isinstance(func, ast.Name):
            scope = caller
            while scope is not None:  # a definition nested in an enclosing function wins
                for f in self.funcs:
                    if f.owner is scope.node and f.node.name == func.id and not f.method:
                        return f
                scope = self.by_node.get(id(scope.owner))
            if (path, func.id) in self.top:
                return self.top[(path, func.id)]
            if func.id in self.names[path]:
                return self.exported(*self.names[path][func.id])
            return None
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            if func.value.id in self.modules[path]:
                return self.exported(self.modules[path][func.value.id], func.attr)
            folder = str(Path(path).parent)
            methods = [
                f
                for f in self.funcs
                if f.method and f.node.name == func.attr and str(Path(f.path).parent) == folder
            ]
            return methods[0] if len(methods) == 1 else None
        return None


def bound(call: ast.Call, target: Func):
    """Yield (parameter name, argument node) for each argument of `call`."""
    by_attribute = isinstance(call.func, ast.Attribute)
    params = target.params[1:] if target.method and by_attribute else target.params
    for position, value in enumerate(call.args):
        if position < len(params) and not isinstance(value, ast.Starred):
            yield params[position], value
    for item in call.keywords:
        if item.arg is not None:
            yield item.arg, item.value


def _role(f: Func, sinks: set[int], seeded: set[int]) -> str:
    if id(f) in seeded:
        return "seed"
    return "sink" if id(f) in sinks else "helper"


def helpers(trees: dict[str, ast.Module], seeds: set[tuple[str, str]]):
    index = Index(trees)
    for f in index.funcs:
        if (f.path, f.node.name) == ("ui/output.py", "emit_error"):
            f.protected = {"message", "hint"}
        elif (f.path, f.node.name) in seeds:
            f.protected = {p for p in [*f.params, *f.keyword_only] if p not in {"self", "state"}}
    sinks = {id(f) for f in index.funcs if f.protected}
    seeded = {id(f) for f in index.funcs if (f.path, f.node.name) in seeds}
    changed = True
    while changed:
        changed = False
        for f in index.funcs:
            own = {*f.params, *f.keyword_only}
            for call in own_calls(f.node):
                target = index.resolve(call, f, f.path)
                if target is None or not target.protected or target is f:
                    continue
                for param, value in bound(call, target):
                    forwards = isinstance(value, ast.Name) and value.id in own
                    if param in target.protected and forwards and value.id not in f.protected:
                        f.protected.add(value.id)
                        changed = True
    for path, tree in trees.items():
        stack: list[tuple[ast.AST, Func | None]] = [(tree, None)]
        while stack:
            node, caller = stack.pop()
            if isinstance(node, ast.Call):
                target = index.resolve(node, caller, path)
                if target is not None and target.protected and target is not caller:
                    target.calls += 1
            inner = index.by_node.get(id(node), caller)
            stack.extend((child, inner) for child in ast.iter_child_nodes(node))
    return [
        (f"{f.path}:{f.node.lineno}", f.node.name, _role(f, sinks, seeded), f.calls)
        for f in sorted(index.funcs, key=lambda f: (f.path, f.node.lineno))
        if f.protected
    ]


def call_rows(trees: dict[str, ast.Module], wanted: frozenset[str], position: int | None):
    rows = []
    for path, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and called_name(node) in wanted:
                message = keyword(node, "message")
                if message is None and position is not None and len(node.args) > position:
                    message = node.args[position]
                rows.append(
                    (
                        f"{path}:{node.lineno}",
                        called_name(node),
                        kind(message),
                        kind(keyword(node, "hint")),
                    )
                )
    return sorted(rows)


def error_classes(trees: dict[str, ast.Module]) -> set[str]:
    bases: dict[str, set[str]] = {}
    for tree in trees.values():
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases.setdefault(node.name, set()).update(
                    b.id if isinstance(b, ast.Name) else b.attr
                    for b in node.bases
                    if isinstance(b, (ast.Name, ast.Attribute))
                )
    known: set[str] = set()
    changed = True
    while changed:
        changed = False
        for name, parents in bases.items():
            if name not in known and parents & (known | BUILTIN_ERRORS):
                known.add(name)
                changed = True
    return known


def raise_rows(trees: dict[str, ast.Module]):
    owned = error_classes(trees)
    rows = []
    for path, tree in trees.items():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            name = called_name(node.exc)
            first = node.exc.args[0] if node.exc.args else None
            if name is None or first is None:
                continue
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                continue
            rows.append(
                (f"{path}:{node.lineno}", name, "cli" if name in owned else "foreign", kind(first))
            )
    return sorted(rows)


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] not in {"helpers", "emit", "checks", "findings", "raises"}:
        print(__doc__, file=sys.stderr)
        return 2
    mode, trees = argv[0], load(Path(argv[1]))
    if mode == "helpers":
        seeds = {tuple(seed.rsplit(":", 1)) for seed in argv[2:]}
        rows = helpers(trees, seeds)  # type: ignore[arg-type]
    elif mode == "emit":
        rows = call_rows(trees, frozenset({"emit_error"}), 2)
    elif mode == "checks":
        rows = call_rows(trees, CHECK_ADDERS, 1)
    elif mode == "findings":
        rows = call_rows(trees, frozenset({"GateFinding"}), 3)
    else:
        rows = raise_rows(trees)
    for row in rows:
        print("\t".join(str(cell) for cell in row))
    tally = Counter(row[2] for row in rows)
    print(
        f"# {len(rows)} rows; " + ", ".join(f"{k}={v}" for k, v in sorted(tally.items())),
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
