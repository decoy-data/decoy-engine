"""The scanner behind the source-read boundary sentry.

Arrow to pandas conversion has one owner, `internal/pandas_compat.py`. Its functions turn a value
pandas cannot hold into a coded error. A bare `to_pandas` or `pandas.read_*` elsewhere skips that
and lets pandas and Arrow raise an error whose text quotes the cell.

Four shapes are hits. Each hit is keyed by (file, enclosing function, kind):

- `to_pandas`: any attribute named `to_pandas`, called or only referenced (`pa.Table.to_pandas(t)`,
  `t.to_pandas(types_mapper=m)`, a bound method passed as an argument).
- `pandas_read:<reader>`: an attribute `read_*` whose chain starts at a name bound to the `pandas`
  package (`import pandas as p`, `from pandas import io`), or a `from pandas... import read_*`. A
  name taken from another decoy_engine module that binds it to pandas counts too
  (`from ._cloud_readers import pd`), followed through any chain of such imports. The reader name is
  in the kind, so swapping `read_csv` for `read_parquet` at an allowed site is a new key.
- `adapter_read:<reader>`: an attribute `read_*` of the guarded pandas adapter
  (`fileaccess/adapters/pandas.py`), or a `from` import of one. The adapter wraps pandas, so a new
  caller is a new route to a bare read and needs a listed reason.
- `private_import`: a name that starts with an underscore, taken from the choke point module by
  `from ... import _x` (relative or absolute) or by attribute on an alias of the module.

Pure AST. No scanned module is imported. Deliberate evasion (`getattr(t, "to_pandas")`, `eval`,
`importlib`) is outside the listed shapes.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Mapping
from functools import cache
from pathlib import Path

from tests.sentry.defects._defect_scan import attr_chain, resolve_from

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy_engine"
CHOKE_POINT = "internal/pandas_compat.py"
CHOKE_MODULE = "decoy_engine.internal.pandas_compat"
ADAPTER_MODULE = "decoy_engine.fileaccess.adapters.pandas"

Key = tuple[str, str, str]  # (file below src/decoy_engine, enclosing function, kind)


def read_sources(src: Path = SRC) -> dict[str, str]:
    return {
        p.relative_to(src).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(src.rglob("*.py"))
    }


@cache
def _parse(rel: str, text: str) -> ast.Module:
    """One parse per (path, text). The walkers only read the tree, so sharing it is safe."""
    return ast.parse(text, filename=rel)


@cache
def _file_hits(rel: str, text: str, pandas_names: frozenset[str]) -> tuple[tuple[int, Key], ...]:
    """Hits of one file. The only cross-file input to a walk is which names bind to pandas."""
    tree = _parse(rel, text)
    walker = _Walker(rel, tree)
    walker.bind.pandas = set(pandas_names)
    walker.visit(tree)
    return tuple(walker.hits)


def _module_name(rel: str) -> tuple[str, bool]:
    parts = ["decoy_engine", *rel.removesuffix(".py").split("/")]
    is_pkg = parts[-1] == "__init__"
    if is_pkg:
        parts.pop()
    return ".".join(parts), is_pkg


class _Bindings:
    """Local names bound to the pandas package and to the choke point module, from every import."""

    def __init__(
        self, rel: str, tree: ast.Module, exported: Mapping[str, set[str]] | None = None
    ) -> None:
        self.pandas: set[str] = set()
        self.choke: set[str] = set()
        self.adapter: set[str] = set()
        self.targets: dict[str, str] = {}
        self.exported = exported or {}
        mod, is_pkg = _module_name(rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    local = a.asname or a.name.split(".")[0]
                    target = a.name if a.asname else a.name.split(".")[0]
                    self._bind(local, target)
            elif isinstance(node, ast.ImportFrom):
                base = resolve_from(mod, is_pkg, node)
                for a in node.names:
                    self._bind(a.asname or a.name, f"{base}.{a.name}")
                    if a.name in self.exported.get(base, ()):
                        self.pandas.add(a.asname or a.name)

    def _bind(self, local: str, target: str) -> None:
        self.targets[local] = target
        if target == "pandas" or target.startswith("pandas."):
            self.pandas.add(local)
        if target == ADAPTER_MODULE:
            self.adapter.add(local)
        if target == CHOKE_MODULE:
            self.choke.add(local)


class _Walker(ast.NodeVisitor):
    def __init__(
        self, rel: str, tree: ast.Module, exported: Mapping[str, set[str]] | None = None
    ) -> None:
        self.rel = rel
        self.bind = _Bindings(rel, tree, exported)
        self.mod, self.is_pkg = _module_name(rel)
        self.stack: list[str] = []
        self.hits: list[tuple[int, Key]] = []

    def _hit(self, node: ast.AST, kind: str) -> None:
        scope = ".".join(self.stack) or "<module>"
        self.hits.append((getattr(node, "lineno", 0), (self.rel, scope, kind)))

    def _scope(self, node: ast.AST) -> None:
        self.stack.append(getattr(node, "name", "?"))
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = _scope  # noqa: N815
    visit_AsyncFunctionDef = _scope  # noqa: N815
    visit_ClassDef = _scope  # noqa: N815

    def _is_adapter_read(self, chain: list[str]) -> bool:
        """The chain minus its reader name resolves to the adapter module through any import."""
        if chain[0] in self.bind.adapter:
            return True
        head = self.bind.targets.get(chain[0])
        return head is not None and ".".join([head, *chain[1:-1]]) == ADAPTER_MODULE

    def visit_Attribute(self, node: ast.Attribute) -> None:
        chain = attr_chain(node)
        if node.attr == "to_pandas":
            self._hit(node, "to_pandas")
        elif chain and node.attr.startswith("read_") and chain[0] in self.bind.pandas:
            self._hit(node, f"pandas_read:{node.attr}")
        elif chain and node.attr.startswith("read_") and self._is_adapter_read(chain):
            self._hit(node, f"adapter_read:{node.attr}")
        elif (
            chain
            and node.attr.startswith("_")
            and chain[0] in self.bind.choke
            and self.rel != CHOKE_POINT
        ):
            self._hit(node, "private_import")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        base = resolve_from(self.mod, self.is_pkg, node)
        for a in node.names:
            if (base == "pandas" or base.startswith("pandas.")) and a.name.startswith("read_"):
                self._hit(node, f"pandas_read:{a.name}")
            if base == ADAPTER_MODULE and a.name.startswith("read_"):
                self._hit(node, f"adapter_read:{a.name}")
            if base == CHOKE_MODULE and a.name.startswith("_") and self.rel != CHOKE_POINT:
                self._hit(node, "private_import")


@cache
def _import_bases(rel: str, text: str) -> frozenset[str]:
    """Modules this file takes names from, as absolute dotted names."""
    mod, is_pkg = _module_name(rel)
    return frozenset(
        resolve_from(mod, is_pkg, n)
        for n in ast.walk(_parse(rel, text))
        if isinstance(n, ast.ImportFrom)
    )


@cache
def _pandas_bound(
    rel: str, text: str, imported: frozenset[tuple[str, frozenset[str]]]
) -> frozenset[str]:
    """Names this file binds to pandas, given what each module it imports from exports."""
    return frozenset(_Bindings(rel, _parse(rel, text), dict(imported)).pandas)


def _resolved_pandas(rel: str, text: str, exported: Mapping[str, frozenset[str]]) -> frozenset[str]:
    """Names this file binds to pandas, given the current exports. The fixpoint and the hit pass
    both call this, so they cannot disagree on which imports count."""
    seen = frozenset((b, exported[b]) for b in _import_bases(rel, text) if exported.get(b))
    return _pandas_bound(rel, text, seen)


def _pandas_exports(sources: Mapping[str, str]) -> dict[str, frozenset[str]]:
    """Module name to the names it binds to pandas, with names re-imported from such modules.

    Repeats until no module gains a name, so a chain of re-imports resolves. Each file is looked at
    again only when a module it imports from changed its exports."""
    exported: dict[str, frozenset[str]] = {}
    while True:
        grown = {}
        for rel, text in sources.items():
            grown[_module_name(rel)[0]] = _resolved_pandas(rel, text, exported)
        if grown == exported:
            return exported
        exported = grown


def hits(sources: Mapping[str, str]) -> list[tuple[int, Key]]:
    """Every hit as (line, key), for `{path below src/decoy_engine: source text}`."""
    out: list[tuple[int, Key]] = []
    ordered = {rel: sources[rel] for rel in sorted(sources)}
    exported = _pandas_exports(ordered)
    for rel, text in ordered.items():
        out += _file_hits(rel, text, _resolved_pandas(rel, text, exported))
    return out


def counts(sources: Mapping[str, str]) -> Counter[Key]:
    return Counter(key for _, key in hits(sources))


def key_text(key: Key) -> str:
    return "::".join(key)
