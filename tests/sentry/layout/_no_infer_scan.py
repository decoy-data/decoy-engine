"""AST scans and the counted-baseline comparison for the no-pandas and no-inference sentries.

Both sentries count sites. A site is ``<path under src>::<enclosing function>::<operation>``
(``None`` for module level); the baseline JSON stores how many times each site occurs and is the
only allowlist. It may only shrink: a site that is not listed, a listed site with more
occurrences, and a listed site that no longer occurs (or occurs fewer times than recorded) all
fail. A fixed count with no slack means a deleted call cannot leave room for a new one.

Names are resolved by ``tests/sentry/fa/resolve.py`` (``import`` and ``from`` aliases, re-exports
through a package ``__init__``, ``functools.partial``, literal ``getattr`` and ``importlib``), and
call edges come from ``tests/sentry/fa/callgraph.py``. A call whose target is a dynamic form the
resolver cannot name is counted as ``dynamic-call``.

The inference scan counts, besides the calls named in ``ALWAYS_INFERS`` and the rules below:

- a reference to an inferring function passed as a value, as ``<name>:by-reference``;
- an explicit ``dtype=None`` or ``column_types=None`` in any call, as ``<keyword>=None``: the
  caller chose to infer, whatever the callee does with it;
- a call to, or reference to, a function that holds a counted site, as
  ``via:<module.qualname>``. The set of such functions is closed over the call graph to a fixed
  point and includes the functions of skipped files, so a helper that forwards to a helper that
  infers is traced at every hop. A skipped (setup-time) file must be reached only from skipped
  code, or its callers show up here.

Named limits of a syntax walk: a call through a runtime-built name, a function-local alias, a
call on an attribute of a value (``self.reader.read(...)``) whose class is not known, a
module-level call to a forwarder, and the readers and builders that infer without a rule here
(``read_json``, ``read_excel``, ``from_pylist``, ``pa.table`` from a dict, ``Series`` and
``DataFrame`` built without ``dtype``).

The module is repo-neutral and byte-identical in the engine and the CLI: each sentry passes its
own source root, package and skip set.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from tests.sentry.fa.callgraph import Graph, build_graph
from tests.sentry.fa.resolve import DYNAMIC, Scope, build_import_map, resolve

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
# Names that infer or can infer. Passed as a value they carry no ``format=`` or ``dtype=``.
REFERENCE_NAMES = ALWAYS_INFERS | {"to_datetime", "read_csv", "read_table", "from_pandas"}
# A keyword that chooses to infer when it is a literal None.
NONE_KEYWORDS = ("dtype", "column_types")


@dataclass(frozen=True)
class Hit:
    """One node of interest: the function it sits in (``None`` for module level), its scope."""

    label: str | None
    node: ast.AST
    scope: Scope
    callee: bool = False  # a Call's ``func``: a call, not a reference


def _walk(
    node: ast.AST, label: str | None, owner: str, scope: Scope, mod: str, is_pkg: bool, callees: set
) -> Iterator[Hit]:
    """Pre-order nodes of ``node`` with the def or class they belong to; nested defs are entered."""

    def outer(exprs: Iterable[ast.expr | None]) -> Iterator[Hit]:
        # Decorators, defaults and bases run in the enclosing scope, not the def's own.
        for expr in exprs:
            if expr is not None:
                wrapper = ast.Expr(expr)
                yield from _walk(wrapper, label, owner, scope, mod, is_pkg, callees)

    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield from outer([*child.decorator_list, *child.args.defaults, *child.args.kw_defaults])
            fn_scope = scope.child(build_import_map(child.body, mod, is_pkg))
            name = f"{owner}{child.name}"
            yield from _walk(child, name, f"{name}.", fn_scope, mod, is_pkg, callees)
        elif isinstance(child, ast.ClassDef):
            yield from outer([*child.decorator_list, *child.bases])
            name = f"{owner}{child.name}"
            yield from _walk(child, name, f"{name}.", scope, mod, is_pkg, callees)
        else:
            yield Hit(label, child, scope, id(child) in callees)
            if isinstance(child, ast.Call):
                callees.add(id(child.func))
            yield from _walk(child, label, owner, scope, mod, is_pkg, callees)


def module_hits(graph: Graph, mod: str) -> list[Hit]:
    """Every node of module ``mod`` with its enclosing function and resolver scope."""
    tree, is_pkg = graph.index.trees[mod]
    scope = Scope(graph.index.modules[mod])
    return list(_walk(tree, None, "", scope, mod, is_pkg, set()))


def _keyword(call: ast.Call, name: str) -> bool:
    """True when ``name=`` is passed with a value other than a literal None."""
    for kw in call.keywords:
        if kw.arg == name:
            return not (isinstance(kw.value, ast.Constant) and kw.value.value is None)
    return False


def _none_keyword(call: ast.Call, name: str) -> bool:
    return any(
        kw.arg == name and isinstance(kw.value, ast.Constant) and kw.value.value is None
        for kw in call.keywords
    )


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


def _read_table_ops(call: ast.Call, qualified: str) -> list[str]:
    """``pandas.read_table`` parses like ``read_csv``; ``pyarrow.parquet.read_table`` is typed."""
    if qualified.split(".")[0] != "pandas":
        return []
    return [] if _keyword(call, "dtype") else ["read_table:no-dtype"]


def _open_csv_ops(call: ast.Call, qualified: str) -> list[str]:
    if qualified.split(".")[0] != "pyarrow":
        return []
    return [] if _keyword(call, "convert_options") else ["open_csv:no-types"]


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
    "read_table": _read_table_ops,
    "open_csv": _open_csv_ops,
    "array": _array_ops,
    "from_pandas": _from_pandas_ops,
}


def _tail(func: ast.expr, canonical: str | None) -> str:
    """Last name of the callee: from the resolved name, else the attribute (a method form)."""
    if canonical and canonical != DYNAMIC and "." in canonical:
        return canonical.rsplit(".", 1)[-1]
    return func.attr if isinstance(func, ast.Attribute) else ""


def _call_ops(call: ast.Call, scope: Scope, graph: Graph) -> list[str]:
    func = call.func
    canonical = resolve(func, scope, graph.index)
    if canonical == DYNAMIC:
        return ["dynamic-call"]
    tail = _tail(func, canonical)
    qualified = canonical or ""
    ops: list[str] = []
    if tail in ALWAYS_INFERS:
        ops.append(tail)
    elif tail in _CALL_RULES:
        ops.extend(_CALL_RULES[tail](call, qualified))
    ops.extend(f"{name}=None" for name in NONE_KEYWORDS if _none_keyword(call, name))
    if _mixed_format(call):
        ops.append("format=mixed")
    return ops


def _reference_op(hit: Hit, graph: Graph) -> str | None:
    node = hit.node
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
        name = node.attr
    elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        canonical = resolve(node, hit.scope, graph.index)
        name = canonical.rsplit(".", 1)[-1] if canonical and "." in canonical else ""
    else:
        return None
    return f"{name}:by-reference" if name in REFERENCE_NAMES else None


def _inference_ops(hit: Hit, graph: Graph) -> list[str]:
    if isinstance(hit.node, ast.Call):
        return _call_ops(hit.node, hit.scope, graph)
    if hit.callee:
        return []
    op = _reference_op(hit, graph)
    return [op] if op else []


def _pandas_ops(hit: Hit, graph: Graph) -> list[str]:
    node = hit.node
    if isinstance(node, ast.Import):
        return [f"import {a.name}" for a in node.names if a.name.split(".")[0] == "pandas"]
    if isinstance(node, ast.ImportFrom):
        module = node.module or ""
        return [f"from {module}"] if node.level == 0 and module.split(".")[0] == "pandas" else []
    if isinstance(node, ast.Attribute) and node.attr in CONVERSIONS:
        return [f".{node.attr}"]
    if isinstance(node, ast.Call) and node.args:
        first = node.args[0]
        func = resolve(node.func, hit.scope, graph.index)
        literal = isinstance(first, ast.Constant) and isinstance(first.value, str)
        if func in {"importlib.import_module", "__import__"} and literal:
            name = str(first.value)  # type: ignore[attr-defined]
            return [f"import_module({name})"] if name.split(".")[0] == "pandas" else []
    return []


def _key(rel: str, label: str | None, op: str) -> str:
    return f"{rel}::{label or 'None'}::{op}"


def _rel(mod: str, graph: Graph) -> str:
    _, is_pkg = graph.index.trees[mod]
    base = mod.replace(".", "/")
    return f"{base}/__init__.py" if is_pkg else f"{base}.py"


def pandas_tree(src: Path, package: str) -> dict[str, int]:
    """``path::function::operation`` counts of every pandas import and conversion under ``src``."""
    graph = build_graph(src, package)
    found: Counts = Counter()
    for mod in sorted(graph.index.trees):
        rel = _rel(mod, graph)
        for hit in module_hits(graph, mod):
            for op in _pandas_ops(hit, graph):
                found[_key(rel, hit.label, op)] += 1
    return dict(found)


def inference_tree(src: Path, package: str, skip: Iterable[str] = ()) -> dict[str, int]:
    """Inference sites of every module under ``src`` except the files in ``skip``.

    ``skip`` lists exact paths relative to ``src``. A skipped file is not counted, but its
    functions still count as forwarders, so scanned code that reaches one is counted.
    """
    skipped = frozenset(skip)
    graph = build_graph(src, package)
    rels = {mod: _rel(mod, graph) for mod in graph.index.trees}
    hits = {mod: module_hits(graph, mod) for mod in sorted(graph.index.trees)}
    direct: dict[str, Counts] = {}  # module -> "label::op" of non-via sites
    for mod, items in hits.items():
        found: Counts = Counter()
        for hit in items:
            for op in _inference_ops(hit, graph):
                found[f"{hit.label or 'None'}::{op}"] += 1
        direct[mod] = found
    forwarders = forwarder_closure(graph, direct)
    counts: Counts = Counter()
    for mod, items in hits.items():
        if rels[mod] in skipped:
            continue
        for site, count in direct[mod].items():
            counts[f"{rels[mod]}::{site}"] += count
        for label, callee in _forwarded(graph, mod, items, forwarders):
            counts[_key(rels[mod], label, f"via:{callee}")] += 1
    return dict(counts)


def forwarder_closure(graph: Graph, direct: Mapping[str, Mapping[str, int]]) -> frozenset[str]:
    """Qualified names of every function that holds a counted site or calls one that does."""
    found = {
        f"{mod}.{site.split('::')[0]}"
        for mod, sites in direct.items()
        for site in sites
        if not site.startswith("None::")
    }
    changed = True
    while changed:
        changed = False
        for qual, func in graph.funcs.items():
            if qual not in found and any(edge.callee in found for edge in func.calls):
                found.add(qual)
                changed = True
    return frozenset(found)


def _forwarded(
    graph: Graph, mod: str, items: list[Hit], forwarders: frozenset[str]
) -> Iterator[tuple[str, str]]:
    """``(function label, callee)`` for each call of, or reference to, a forwarder in ``mod``.

    Calls come from the call graph (innermost function wins for a nested def); a reference is a
    name or attribute passed as a value that resolves to a forwarder.
    """
    prefix = f"{mod}."
    calls: dict[int, tuple[str, str]] = {}
    for qual, func in graph.funcs.items():
        if func.module != mod:
            continue
        for edge in func.calls:
            if edge.callee in forwarders and edge.callee != qual:
                calls[id(edge.call)] = (qual.removeprefix(prefix), edge.callee)
    yield from calls.values()
    for hit in items:
        node = hit.node
        if hit.label is None or hit.callee or not isinstance(node, (ast.Name, ast.Attribute)):
            continue
        if isinstance(node.ctx, ast.Load):
            target = resolve(node, hit.scope, graph.index)
            if target in forwarders and target != f"{prefix}{hit.label}":
                yield hit.label, str(target)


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
