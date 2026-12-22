"""AST scans and the counted-baseline comparison for the no-pandas and no-inference sentries.

Both sentries count sites. A site is ``<path under src>::<enclosing function>::<operation>``;
the baseline JSON stores how many times each site occurs and is the only allowlist. It may only
shrink: a site that is not listed, a listed site with more occurrences, and a listed site that
no longer occurs (or occurs fewer times than recorded) all fail. A fixed count with no slack
means a deleted call cannot leave room for a new one.

Aliases are resolved per module: ``import pandas as pd``, ``from pandas import to_numeric as n``,
``from pyarrow import Schema as S`` and a simple ``alias = module.name`` assignment. A method
form (``frame.convert_dtypes()``) is matched by its attribute name because the receiver has no
static type. Named limit of a syntax walk: a call through ``getattr`` or a runtime-built name.

Scope is deny-by-default: the inference scan covers all of ``src`` except a named set of
setup-time paths (``skip``). A call from scanned code into a skipped function that holds a counted
site is counted as ``via:<module.qualname>`` (one hop, exact resolved identity), so run-time code
cannot reach a setup-time sampler through a helper. A function passed as a value
(``frame.apply(pd.to_numeric)``) is counted as ``<name>:by-reference``, because a reference
cannot carry ``format=`` or ``dtype=``.

The module is repo-neutral and byte-identical in the engine and the CLI: each sentry passes its
own source root and skip set.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

Counts = Counter[str]

CONVERSIONS = frozenset({"to_pandas", "from_pandas"})
# A call of these names always infers a type from cell values, whatever the arguments.
ALWAYS_INFERS = frozenset(
    {
        "to_numeric",
        "infer_dtype",
        "guess_datetime_format",
        "infer_objects",
        "convert_dtypes",
        "Sniffer",
    }
)
MIXED_FORMATS = frozenset({"mixed", "iso8601"})


def _chain(node: ast.expr, aliases: Mapping[str, str]) -> str | None:
    """Dotted name of a Name or Attribute chain with its root alias resolved; else None."""
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        head = _chain(node.value, aliases)
        return None if head is None else f"{head}.{node.attr}"
    return None


def _names(rel: str) -> tuple[str, str]:
    """``(module, package)`` dotted names of a path under ``src``; relative imports start at the package."""
    parts = rel.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
        return ".".join(parts), ".".join(parts)
    return ".".join(parts), ".".join(parts[:-1])


def _import_from_base(node: ast.ImportFrom, package: str) -> str | None:
    """Dotted module an ``ImportFrom`` reads from, with relative levels resolved; None if unknown."""
    if node.level == 0:
        return node.module
    base = package.split(".") if package else []
    if node.level - 1 > len(base) or not base:
        return None
    base = base[: len(base) - (node.level - 1)]
    return ".".join([*base, *([node.module] if node.module else [])])


def _import_aliases(tree: ast.AST, package: str) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                root = item.name.split(".")[0]
                aliases[item.asname or root] = item.name if item.asname else root
        elif isinstance(node, ast.ImportFrom):
            module = _import_from_base(node, package)
            for item in node.names if module else ():
                aliases[item.asname or item.name] = f"{module}.{item.name}"
    return aliases


def _assigned(node: ast.AST) -> tuple[list[ast.expr], ast.expr | None]:
    if isinstance(node, ast.Assign):
        return node.targets, node.value
    if isinstance(node, ast.AnnAssign):
        return [node.target], node.value
    return [], None


def module_aliases(tree: ast.AST, package: str = "") -> dict[str, str]:
    """Local name to qualified name, from every import and every ``name = chain`` assignment."""
    aliases = _import_aliases(tree, package)
    for _ in range(2):  # a rebinding of a rebinding
        for node in ast.walk(tree):
            targets, value = _assigned(node)
            chain = _chain(value, aliases) if value is not None else None
            if chain and chain.split(".")[0] in aliases.values():
                for target in targets:
                    if isinstance(target, ast.Name):
                        aliases[target.id] = chain
    return aliases


class _Sites(ast.NodeVisitor):
    """Walk with the enclosing def or class chain; subclasses record ops per node kind."""

    def __init__(self, aliases: Mapping[str, str]) -> None:
        self.aliases = aliases
        self.scope: list[str] = []
        self.found: Counts = Counter()

    def add(self, op: str) -> None:
        self.found[f"{'.'.join(self.scope) or 'None'}::{op}"] += 1

    def _enter(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._enter(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._enter(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._enter(node)


def _is_pandas(name: str) -> bool:
    return name.split(".")[0] == "pandas"


class _PandasSites(_Sites):
    def visit_Import(self, node: ast.Import) -> None:
        for item in node.names:
            if _is_pandas(item.name):
                self.add(f"import {item.name}")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module and node.level == 0 and _is_pandas(node.module):
            self.add(f"from {node.module}")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr in CONVERSIONS:
            self.add(f".{node.attr}")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = _chain(node.func, self.aliases)
        if name in {"importlib.import_module", "__import__", "builtins.__import__"}:
            first = node.args[0] if node.args else None
            if (
                isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and _is_pandas(first.value)
            ):
                self.add(f"import_module({first.value})")
        self.generic_visit(node)


def _keyword(call: ast.Call, name: str) -> bool:
    """True when ``name=`` is passed with a value other than a literal None."""
    for kw in call.keywords:
        if kw.arg == name:
            return not (isinstance(kw.value, ast.Constant) and kw.value.value is None)
    return False


def _positional(call: ast.Call, index: int) -> bool:
    """True when the positional argument at ``index`` exists, is not None and no ``*`` hides it."""
    if any(isinstance(a, ast.Starred) for a in call.args) or len(call.args) <= index:
        return False
    arg = call.args[index]
    return not (isinstance(arg, ast.Constant) and arg.value is None)


def _declared(call: ast.Call, keyword: str, position: int) -> bool:
    return _keyword(call, keyword) or _positional(call, position)


def _mixed_format(call: ast.Call) -> bool:
    return any(
        kw.arg == "format"
        and isinstance(kw.value, ast.Constant)
        and isinstance(kw.value.value, str)
        and kw.value.value.casefold() in MIXED_FORMATS
        for kw in call.keywords
    )


def _to_datetime_ops(call: ast.Call, _: str) -> list[str]:
    declared = _keyword(call, "format") and not _mixed_format(call)
    return [] if declared else ["to_datetime:no-format"]


def _read_csv_ops(call: ast.Call, _: str) -> list[str]:
    typed = _keyword(call, "dtype") or _keyword(call, "column_types")
    return [] if typed else ["read_csv:no-dtype"]


def _array_ops(call: ast.Call, qualified: str) -> list[str]:
    if qualified.split(".")[0] != "pyarrow":
        return []
    return [] if _declared(call, "type", 1) else ["pyarrow.array:no-type"]


def _from_pandas_ops(call: ast.Call, qualified: str) -> list[str]:
    if qualified.endswith("Schema.from_pandas"):
        return ["Schema.from_pandas"]
    if qualified.endswith("Table.from_pandas"):
        return [] if _declared(call, "schema", 1) else ["Table.from_pandas:no-schema"]
    if qualified.endswith("Array.from_pandas"):
        return [] if _declared(call, "type", 2) else ["Array.from_pandas:no-type"]
    return ["from_pandas"]


_CALL_RULES: dict[str, Callable[[ast.Call, str], list[str]]] = {
    "to_datetime": _to_datetime_ops,
    "read_csv": _read_csv_ops,
    "array": _array_ops,
    "from_pandas": _from_pandas_ops,
}
# Names that infer or can infer. Passed as a value they carry no ``format=`` or ``dtype=``.
REFERENCE_NAMES = ALWAYS_INFERS | {"to_datetime", "read_csv", "from_pandas"}


def _call_ops(call: ast.Call, tail: str, qualified: str) -> list[str]:
    """The inference operations one call performs; empty when the call declares its type."""
    if tail in ALWAYS_INFERS:
        return [tail]
    rule = _CALL_RULES.get(tail)
    return rule(call, qualified) if rule else []


class _InferenceSites(_Sites):
    def __init__(self, aliases: Mapping[str, str], forwarders: frozenset[str]) -> None:
        super().__init__(aliases)
        self.forwarders = forwarders

    def _via(self, node: ast.expr) -> None:
        chain = _chain(node, self.aliases)
        if chain in self.forwarders:
            self.add(f"via:{chain}")

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        qualified = _chain(func, self.aliases) or ""
        if isinstance(func, ast.Attribute):
            tail = func.attr
        elif isinstance(func, ast.Name) and "." in qualified:
            tail = qualified.rsplit(".", 1)[-1]  # a bare name that an import bound
        else:
            tail = ""
        for op in _call_ops(node, tail, qualified):
            self.add(op)
        if _mixed_format(node):
            self.add("format=mixed")
        self._via(func)
        # The callee is not a reference: visit what it hangs off, then the arguments.
        if isinstance(func, ast.Attribute):
            self.visit(func.value)
        for child in (*node.args, *node.keywords):
            self.visit(child)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.ctx, ast.Load):
            if node.attr in REFERENCE_NAMES:
                self.add(f"{node.attr}:by-reference")
            self._via(node)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            qualified = self.aliases.get(node.id, node.id)
            if "." in qualified and qualified.rsplit(".", 1)[-1] in REFERENCE_NAMES:
                self.add(f"{qualified.rsplit('.', 1)[-1]}:by-reference")
            self._via(node)


def pandas_sites(source: str, rel: str = "x.py") -> Counts:
    """``function::operation`` counts of every pandas import and pandas conversion."""
    tree = ast.parse(source)
    walker = _PandasSites(module_aliases(tree, _names(rel)[1]))
    walker.visit(tree)
    return walker.found


def inference_sites(
    source: str, rel: str = "x.py", forwarders: frozenset[str] = frozenset()
) -> Counts:
    """``function::operation`` counts of every call or reference that infers a type from cells.

    ``forwarders`` holds ``module.qualname`` of skipped functions that hold a counted site; a
    call to one, or a reference to one, is counted as ``via:<module.qualname>``.
    """
    tree = ast.parse(source)
    walker = _InferenceSites(module_aliases(tree, _names(rel)[1]), forwarders)
    walker.visit(tree)
    return walker.found


def scan_tree(
    src: Path, scan: Callable[[str, str], Counts], skip: Iterable[str] = ()
) -> dict[str, int]:
    """``path::function::operation`` counts over every module under ``src`` not under ``skip``.

    ``scan`` gets the source text and the path relative to ``src``. ``skip`` lists path prefixes
    (a folder ending in ``/`` or one file) that are left out.
    """
    skipped = tuple(skip)
    found: Counts = Counter()
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        if rel.startswith(skipped):
            continue
        for site, count in scan(path.read_text(encoding="utf-8"), rel).items():
            found[f"{rel}::{site}"] += count
    return dict(found)


def skipped_forwarders(src: Path, skip: Iterable[str]) -> frozenset[str]:
    """``module.qualname`` of each function under ``skip`` that holds a counted inference site."""
    skipped = tuple(skip)
    out: set[str] = set()
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        if not rel.startswith(skipped):
            continue
        module = _names(rel)[0]
        for site in inference_sites(path.read_text(encoding="utf-8"), rel):
            scope = site.split("::")[0]
            if scope != "None":
                out.add(f"{module}.{scope}")
    return frozenset(out)


def inference_tree(src: Path, skip: Iterable[str]) -> dict[str, int]:
    """The inference sites of every scanned module, with calls into skipped helpers traced."""
    forwarders = skipped_forwarders(src, skip)
    return scan_tree(src, lambda text, rel: inference_sites(text, rel, forwarders), skip)


def verdict(live: Mapping[str, int], baseline: Mapping[str, int]) -> list[str]:
    """One line per difference between the live sites and the baseline; empty means green."""
    problems: list[str] = []
    for site in sorted(set(live) | set(baseline)):
        have, allowed = live.get(site, 0), baseline.get(site)
        if allowed is None:
            problems.append(f"new site: {site} x{have}")
        elif have == 0:
            problems.append(f"stale entry, delete it: {site}")
        elif have > allowed:
            problems.append(f"added occurrence: {site} {have} > {allowed}")
        elif have < allowed:
            problems.append(f"stale count, lower max to {have}: {site} (max {allowed})")
    return problems
