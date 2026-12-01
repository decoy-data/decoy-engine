"""Type-closure walker for the root surface (24zj W0c1).

It resolves names, not whole annotations: `typing.get_type_hints` fails on stub generics such as
`pa.Array[Any]`. Each annotation is parsed with `ast`, every referenced name is resolved in the
namespace of the module that declared it, and typing objects are expanded into their members.
"""

from __future__ import annotations

import ast
import builtins
import functools
import importlib
import inspect
import re
import sys
import typing
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, NamedTuple

import decoy_engine
from tests.sentry.release import _census as census

_ROOT = "decoy_engine"
_PUBLIC_DUNDERS = frozenset({"__init__", "__call__"})
# One entry token: an optionally backticked dotted name with an optional call suffix, such as
# `PlanCompileError(code='x')`. Entries chain with `,`, `or` or `|`.
_TOKEN = re.compile(r"`{0,2}([A-Za-z_][\w.]*?)(\([^)]*\))?`{0,2}(?![\w.])")
_JOIN = re.compile(r"\s*(?:,|\bor\b|\|)\s*")
_ENTRY_END = re.compile(r"\s*:|\s+(?:if|when|whenever|on)\b")
_PROSE_RAISE = re.compile(r"\b(?i:raises?)\s+(?:an?\s+)?")


class ClosureError(Exception):
    def __init__(self, owner: str, annotation: str, name: str) -> None:
        super().__init__(f"{owner}: cannot resolve `{name}` in {annotation!r}")


class Closure(NamedTuple):
    reached: dict[str, object]
    edges: set[tuple[str, str, str]]


def qualified(obj: object) -> str:
    return f"{obj.__module__}.{obj.__qualname__}"  # type: ignore[attr-defined]


def _in_prefix(obj: object, prefix: str) -> bool:
    return str(getattr(obj, "__module__", "")).startswith(prefix)


def _is_node(obj: object) -> bool:
    return inspect.isclass(obj) or inspect.isfunction(obj)


@functools.cache
def namespace_of(module_name: str) -> dict[str, object]:
    """Module globals plus every name imported under a top-level `if TYPE_CHECKING:`."""
    module = importlib.import_module(module_name)
    ns = dict(vars(module))
    path = getattr(module, "__file__", None)
    if path is None:
        return ns
    package = module_name if hasattr(module, "__path__") else module_name.rpartition(".")[0]
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    for node in tree.body:
        if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test):
            for stmt in node.body:
                ns.update(_imported(stmt, package))
    return ns


def _imported(stmt: ast.stmt, package: str) -> dict[str, object]:
    found: dict[str, object] = {}
    try:
        if isinstance(stmt, ast.ImportFrom):
            base = importlib.util.resolve_name("." * stmt.level + (stmt.module or ""), package)
            mod = importlib.import_module(base)
            for alias in stmt.names:
                name = alias.asname or alias.name
                try:
                    found[name] = getattr(mod, alias.name)
                except AttributeError:
                    found[name] = importlib.import_module(f"{base}.{alias.name}")
        elif isinstance(stmt, ast.Import):
            for alias in stmt.names:
                found[alias.asname or alias.name.split(".")[0]] = importlib.import_module(
                    alias.name if alias.asname else alias.name.split(".")[0]
                )
    except ImportError:
        pass  # a stub-only or optional import; a name that needs it fails later, by name
    return found


class _Resolver:
    """Resolves one annotation, in one namespace, for one owner."""

    def __init__(self, owner: str, ns: Mapping[str, object]) -> None:
        self.owner, self.ns = owner, ns
        self._active: set[int] = set()  # alias objects being expanded: a recursive alias ends here

    def refs(self, annotation: object) -> list[object]:
        if isinstance(annotation, str):
            return self._parse(annotation)
        return self.expand(annotation, annotation_text=repr(annotation))

    def _parse(self, text: str) -> list[object]:
        try:
            tree = ast.parse(text.strip(), mode="eval")
        except SyntaxError:
            return []
        return self._walk(tree.body, text)

    def _name(self, name: str, text: str) -> object:
        if name in self.ns:
            return self.ns[name]
        if hasattr(builtins, name):
            return getattr(builtins, name)
        raise ClosureError(self.owner, text, name)

    def _lookup(self, node: ast.expr, text: str) -> object:
        if isinstance(node, ast.Name):
            return self._name(node.id, text)
        assert isinstance(node, ast.Attribute)
        base = self._lookup(node.value, text)
        try:
            return getattr(base, node.attr)
        except AttributeError:
            raise ClosureError(self.owner, text, ast.unparse(node)) from None

    def _walk(self, node: ast.expr, text: str) -> list[object]:
        if isinstance(node, (ast.Name, ast.Attribute)):
            return self.expand(self._lookup(node, text), text)
        if isinstance(node, ast.Subscript):
            base = (
                self._lookup(node.value, text)
                if isinstance(node.value, (ast.Name, ast.Attribute))
                else None
            )
            if base is typing.Literal:
                return []
            if base is typing.Annotated:
                first = node.slice.elts[0] if isinstance(node.slice, ast.Tuple) else node.slice
                return self._walk(first, text)
            out = self.expand(base, text) if base is not None else []
            return out + self._walk(node.slice, text)
        if isinstance(node, ast.BinOp):
            return self._walk(node.left, text) + self._walk(node.right, text)
        if isinstance(node, (ast.Tuple, ast.List)):
            return [r for elt in node.elts for r in self._walk(elt, text)]
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return self._parse(node.value)
        return []

    def expand(self, obj: object, annotation_text: str = "") -> list[object]:
        """Classes and functions behind a resolved object, looking through typing wrappers."""
        if isinstance(obj, str) or _is_node(obj):
            return self._expand(obj)
        if id(obj) in self._active:
            return []
        self._active.add(id(obj))
        try:
            return self._expand(obj)
        finally:
            self._active.discard(id(obj))

    def _expand(self, obj: object) -> list[object]:
        if isinstance(obj, str):
            return self._parse(obj)
        if isinstance(obj, typing.ForwardRef):
            return self._parse(obj.__forward_arg__)
        if isinstance(obj, typing.TypeVar):
            members = (
                [obj.__bound__, *obj.__constraints__] if obj.__bound__ else obj.__constraints__
            )
            return [r for m in members for r in self.expand(m)]
        if hasattr(obj, "__supertype__"):
            return self.expand(obj.__supertype__)
        if isinstance(obj, typing.TypeAliasType) if hasattr(typing, "TypeAliasType") else False:
            return self.expand(obj.__value__)
        origin = typing.get_origin(obj)
        if origin is not None:
            if origin is typing.Literal:
                return []
            args = typing.get_args(obj)
            if origin is typing.Annotated:
                args = args[:1]
            members = [origin, *args] if inspect.isclass(origin) else list(args)
            return [r for m in _flatten(members) for r in self.expand(m)]
        if _is_node(obj):
            return [obj]
        return []


def _flatten(items: Sequence[object]) -> Iterator[object]:
    for item in items:
        if isinstance(item, (list, tuple)):
            yield from _flatten(item)
        else:
            yield item


def annotation_refs(annotation: object, ns: Mapping[str, object], owner: str = "?") -> list[object]:
    return _Resolver(owner, ns).refs(annotation)


def _own_functions(klass: type) -> Iterator[tuple[str, Callable[..., Any]]]:
    for name, value in vars(klass).items():
        if name.startswith("_") and name not in _PUBLIC_DUNDERS:
            continue
        if isinstance(value, (staticmethod, classmethod)):
            value = value.__func__
        elif isinstance(value, property):
            value = value.fget
        elif isinstance(value, functools.cached_property):
            value = value.func
        if inspect.isfunction(value) and not value.__code__.co_filename.startswith("<"):
            yield name, value


def _function_refs(fn: Callable[..., Any], owner: str, label: str) -> list[tuple[object, str]]:
    ns = namespace_of(fn.__module__)
    out: list[tuple[object, str]] = []
    for arg, annotation in inspect.get_annotations(fn).items():
        tag = (
            label
            if label.startswith("method")
            else ("return" if arg == "return" else f"param:{arg}")
        )
        out += [(r, tag) for r in _Resolver(owner, ns).refs(annotation)]
    return out


def _raises(
    doc: str | None, ns: Mapping[str, object], owner: str, index: Callable[[], Any]
) -> list[type]:
    if not doc:
        return []
    doc = inspect.cleandoc(doc)
    found: list[type] = []
    for name, strict in raised_names(doc):
        cls = _resolve_exception(name, ns, index)
        if cls is None and strict:
            raise ClosureError(owner, "Raises:", name)
        if cls is not None:
            found.append(cls)
    return found


def _leading_names(text: str) -> tuple[list[str], str, bool]:
    """Names at the start of `text`, the text after them, and whether a call suffix was seen."""
    names: list[str] = []
    called = False
    pos = 0
    while match := _TOKEN.match(text, pos):
        names.append(match[1])
        called = called or match[2] is not None
        pos = match.end()
        join = _JOIN.match(text, pos)
        if not join:
            break
        pos = join.end()
    return names, text[pos:], called


def raised_names(doc: str) -> Iterator[tuple[str, bool]]:
    """Exception names a docstring declares, each with whether the form is certain.

    A `Raises:` entry is a line at the entry indent. A bullet may sit at the heading's own indent.
    The entry text goes through one tokenizer, so backticks, a call suffix and dotted names are
    all handled in one place. An entry counts when the names end in a colon, a call suffix or
    "if/when/on"; any other line at that indent is a continuation. Prose "raises X" is uncertain.
    """
    lines = doc.splitlines()
    for i, line in enumerate(lines):
        if line.strip() != "Raises:":
            continue
        header = len(line) - len(line.lstrip())
        entry_indent: int | None = None
        for follow in lines[i + 1 :]:
            if not follow.strip():
                continue
            indent = len(follow) - len(follow.lstrip())
            text = follow.strip()
            bullet = text.startswith("- ")
            if indent <= header and not (bullet and indent == header):
                break
            entry_indent = indent if entry_indent is None else entry_indent
            if indent != entry_indent:
                continue
            names, rest, called = _leading_names(text.removeprefix("- "))
            if names and (called or _ENTRY_END.match(rest)):
                for name in names:
                    yield name, True
    for match in _PROSE_RAISE.finditer(doc):
        names, _, _ = _leading_names(doc[match.end() :])
        for name in names[:1]:
            yield name, False


def _resolve_exception(
    name: str, ns: Mapping[str, object], index: Callable[[], Any]
) -> type | None:
    head, _, rest = name.partition(".")
    sources: list[Callable[[], Any]] = [
        lambda: ns[head],
        lambda: vars(decoy_engine)[head],
        lambda: getattr(builtins, head),
    ]
    for source in sources:
        try:
            obj = source()
            for part in rest.split(".") if rest else []:
                obj = getattr(obj, part)
        except (KeyError, AttributeError):
            continue
        return obj if inspect.isclass(obj) and issubclass(obj, BaseException) else None
    candidates = index().get(name.rsplit(".", 1)[-1], set())
    if len(candidates) > 1:
        raise ClosureError(
            name, "exception index", f"{name} is ambiguous: {sorted(map(qualified, candidates))}"
        )
    return next(iter(candidates), None)


def exception_index(
    prefix: str = _ROOT, packages: Sequence[str] | None = None
) -> dict[str, set[type]]:
    """Class `__name__` to every exception class defined under `prefix`."""
    for package in packages if packages is not None else census.public_packages():
        try:
            importlib.import_module(package)
        except ImportError as exc:
            if census.missing_extra(package, exc) is None:
                raise
    index: dict[str, set[type]] = {}
    for module in list(sys.modules.values()):
        if not str(getattr(module, "__name__", "")).startswith(prefix):
            continue
        for value in list(vars(module).values()):
            if (
                inspect.isclass(value)
                and issubclass(value, BaseException)
                and _in_prefix(value, prefix)
            ):
                index.setdefault(value.__name__, set()).add(value)
    return index


def direct_edges(
    obj: object, prefix: str = _ROOT, index: Callable[[], Any] | None = None
) -> list[tuple[object, str]]:
    """Objects `obj` refers to, each with the label of the edge."""
    index = index or functools.cache(lambda: exception_index(prefix))
    owner = qualified(obj)
    edges: list[tuple[object, str]] = []
    docs: list[tuple[str | None, str]] = []
    if inspect.isfunction(obj):
        edges += _function_refs(obj, owner, "")
        docs.append((obj.__doc__, obj.__module__))
    elif inspect.isclass(obj):
        for klass in obj.__mro__:
            if not _in_prefix(klass, prefix):
                continue
            ns = namespace_of(klass.__module__)
            for name, annotation in inspect.get_annotations(klass).items():
                edges += [(r, f"field:{name}") for r in _Resolver(owner, ns).refs(annotation)]
            edges += [(b, "base") for b in klass.__bases__ if _in_prefix(b, prefix)]
            docs.append((vars(klass).get("__doc__"), klass.__module__))
            for name, fn in _own_functions(klass):
                label = "param" if name == "__init__" else f"method:{name}"
                edges += _function_refs(fn, owner, label)
                docs.append((fn.__doc__, fn.__module__))
    for doc, module in docs:
        ns = namespace_of(module)
        edges += [(exc, "raises") for exc in _raises(doc, ns, owner, index)]
    return edges


def closure(starts: Mapping[str, object], prefix: str = _ROOT) -> Closure:
    """Every engine class and function reachable from `starts`, with the edges that reached them."""
    index = functools.cache(lambda: exception_index(prefix))
    reached: dict[str, object] = {}
    edges: set[tuple[str, str, str]] = set()
    work: list[object] = []

    def add(source: str, target: object, label: str) -> None:
        if not (_is_node(target) and _in_prefix(target, prefix)):
            return
        name = qualified(target)
        edges.add((source, name, label))
        if name not in reached:
            reached[name] = target
            work.append(target)

    for root, obj in starts.items():
        if isinstance(obj, str):
            continue  # a constant such as RUN_RESULT_SCHEMA is a value, not a type
        for member in _Resolver(root, {}).expand(obj):
            add(root, member, "start")
    while work:
        current = work.pop()
        for target, label in direct_edges(current, prefix, index):
            add(qualified(current), target, label)
    return Closure(reached, edges)
