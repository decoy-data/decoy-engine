"""Move rules of the sentry ratchet: when a lost key and a grown key are one site that moved.

Stdlib only and free of repo imports, so the engine and the CLI share one copy (the CLI copies
this file byte for byte and pins its digest in ``test_vendored_files.py``). The checker passes in
everything that touches the outside world: the base and head source readers and the rename list.
A key that cannot be parsed or proven is simply "not a move"; nothing here raises on odd input.

A move pairs one lost key with one grown key of the same identity: same prefix and bound, and
exactly one of file or qualname kept (file-only keys pair by git's reported rename and move only when the contents are identical). The pair is
admitted only when the entries match (``entry_match``), the two defs are equal once their own name
is masked, and the old site is gone from the head tree. Ties are findings; there is no tie-break.
"""

from __future__ import annotations

import ast
import copy
import inspect
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from typing import Protocol


class Shape(Protocol):
    """The key table row the move rules read: field letters, allowed prefixes and the path root."""

    @property
    def fields(self) -> str: ...

    @property
    def prefixes(self) -> Collection[str]: ...

    @property
    def root(self) -> str: ...


class ReadError(Exception):
    """A reader passed to ``prove`` could not read; ``prove`` then proves nothing."""


Reader = Callable[[str], "str | None"]
Renames = Callable[[], Mapping[str, str]]
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@dataclass(frozen=True)
class Parsed:
    """A key split into its parts. ``qualname`` is empty for a file-only or module-level key."""

    prefix: str
    file: str  # relative to the shape's root, or a dotted module name when ``dotted``
    qualname: str
    bound: tuple[str, ...]
    dotted: bool = False


@dataclass(frozen=True)
class Move:
    old: str
    new: str
    proof: str


def _qualname_ok(text: str) -> bool:
    return bool(text) and all(part.isidentifier() for part in text.split("."))


def _path_ok(text: str) -> bool:
    parts = text.split("/")
    return (
        text.endswith(".py") and "\\" not in text and all(p not in {"", ".", ".."} for p in parts)
    )


def parse_key(key: str, shape: Shape) -> Parsed | None:
    """Split ``key`` by ``shape.fields`` (letters: P prefix, F file, Q qualname, N qualname or
    ``None``, B bound part, M dotted module, D ``dotted.module.func``); ``None`` when malformed."""
    fields = shape.fields
    if fields == "D":
        module, dot, func = key.rpartition(".")
        ok = dot and "::" not in key and _qualname_ok(module) and func.isidentifier()
        return Parsed("", module, func, (), True) if ok else None
    parts = key.split("::")
    if len(parts) != len(fields) or not all(parts):
        return None
    prefix, file, qual, bound, dotted = "", "", "", [], False
    for letter, part in zip(fields, parts, strict=True):
        if letter == "P" and part in shape.prefixes:
            prefix = part
        elif letter == "F" and _path_ok(part):
            file = part
        elif letter == "M" and _qualname_ok(part):
            file, dotted = part, True
        elif letter == "Q" and _qualname_ok(part):
            qual = part
        elif letter == "N" and (part == "None" or _qualname_ok(part)):
            qual = "" if part == "None" else part
        elif letter == "B":
            bound.append(part)
        else:
            return None
    return Parsed(prefix, file, qual, tuple(bound), dotted) if file else None


def find_defs(node: ast.AST, part: str) -> list[ast.AST]:
    """Every def or class named ``part`` under ``node``, looking inside if/try/with/for blocks."""
    found: list[ast.AST] = []
    todo = list(ast.iter_child_nodes(node))
    while todo:
        child = todo.pop(0)
        if isinstance(child, _DEFS):
            if child.name == part:
                found.append(child)
            continue
        todo.extend(ast.iter_child_nodes(child))
    return found


def qualname_nodes(tree: ast.AST, qualname: str) -> list[ast.AST]:
    nodes: list[ast.AST] = [tree]
    for part in qualname.split("."):
        nodes = [d for n in nodes for d in find_defs(n, part)]
    return nodes


def mentions(n: ast.AST, name: str) -> bool:
    """True when ``n`` binds or reads ``name``: a closure that only reads it still holds the site."""
    if isinstance(n, ast.arg):
        return n.arg == name
    if isinstance(n, ast.Name):
        return n.id == name
    if isinstance(n, ast.Attribute):
        return n.attr == name
    if isinstance(n, ast.alias):
        return (n.asname or n.name.partition(".")[0]) == name
    if isinstance(n, ast.MatchMapping):
        return n.rest == name
    # def, class, except-as, match capture, type-param and any later form that names itself.
    return getattr(n, "name", None) == name


def normalized(source: str, qualname: str) -> str | None:
    """The dump of the one def named ``qualname`` with its own name masked and docstrings
    dedented; ``None`` when the def is missing, ambiguous or the source does not parse."""
    try:
        nodes = qualname_nodes(ast.parse(source), qualname)
    except (SyntaxError, ValueError, RecursionError):
        return None
    if len(nodes) != 1:
        return None
    node = copy.deepcopy(nodes[0])
    node.name = "<moved>"  # type: ignore[attr-defined]
    for sub in ast.walk(node):
        body = getattr(sub, "body", None)
        if isinstance(sub, _DEFS) and body:
            first = body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                first.value.value = inspect.cleandoc(first.value.value)
    return ast.dump(node, include_attributes=False)


def _same(a: object, b: object) -> bool:
    """Equal with equal JSON type: a bool is never an int."""
    return type(a) is type(b) and a == b


def entry_match(old: object, new: object) -> bool:
    """The grown entry equals the lost one except its reason text and its bounds.

    ``max`` may stay or fall, ``min`` may stay or rise, and a bound that is present stays present
    with the same type. ``category`` and every other field compare exactly. A ``moved_from``
    declaration is not part of the comparison.
    """
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    a = {k: v for k, v in old.items() if k != "moved_from"}
    b = {k: v for k, v in new.items() if k != "moved_from"}
    if set(a) != set(b):
        return False
    for field, was in a.items():
        now = b[field]
        if field == "reason":
            continue
        if field in {"max", "min"}:
            if type(was) is not int or type(now) is not int:
                return False
            if (now > was) if field == "max" else (now < was):
                return False
        elif not _same(was, now):
            return False
    return True


def locate(p: Parsed, root: str, load: Reader) -> str | None:
    """The source path of ``p``: root plus file, or the one module file a dotted name resolves to."""
    if not p.dotted:
        return root + p.file
    stem = root + p.file.replace(".", "/")
    found = [c for c in (f"{stem}.py", f"{stem}/__init__.py") if load(c) is not None]
    return found[0] if len(found) == 1 else None


def renamed_pair(old: Parsed, new: Parsed, shape: Shape, renames: Mapping[str, str]) -> bool:
    """True when git reports exactly this old path renamed to this new path."""
    return old.file != new.file and renames.get(shape.root + old.file) == shape.root + new.file


def prove(
    old: Parsed,
    new: Parsed,
    shape: Shape,
    read_base: Reader,
    read_head: Reader,
    renames: Renames,
    strict: bool = True,
) -> str | None:
    """Why ``old`` (at the base) moved to ``new`` (at the head), or ``None`` when it is not proven.

    A file-only key needs git's rename record, the old path gone and identical file contents. A def key needs the def at
    both ends, the old qualified def gone from the head tree and, when ``strict``, equal
    normalized defs. A read or parse failure never proves anything.
    """
    try:
        old_path, new_path = locate(old, shape.root, read_base), locate(new, shape.root, read_head)
        if old_path is None or new_path is None:
            return None
        if not old.qualname and not new.qualname:
            gone = read_head(old_path) is None
            if not (gone and renamed_pair(old, new, shape, renames())):
                return None
            if not strict:  # a declared moved_from is the owner's word for an edited rename
                return "git rename"
            # An inferred file-wide exemption follows a rename only when the bytes are identical: a
            # similar file may have grown a guarded site. This is the one choke point for it.
            old_src, new_src = read_base(old_path), read_head(new_path)
            return "git rename" if old_src is not None and old_src == new_src else None
        if not old.qualname or not new.qualname:
            return None
        old_src, new_src = read_base(old_path), read_head(new_path)
        if old_src is None or new_src is None:
            return None
        before, after = normalized(old_src, old.qualname), normalized(new_src, new.qualname)
        if before is None or after is None or (strict and before != after):
            return None
        at_head = read_head(old_path)
        if at_head is not None and qualname_nodes(ast.parse(at_head), old.qualname):
            return None
    except (ReadError, SyntaxError, ValueError, RecursionError):
        return None
    return "same def, old site gone" if strict else "old site gone"


def _pair(old: Parsed, new: Parsed, shape: Shape, renames: Renames) -> bool:
    if (old.prefix, old.bound, old.dotted) != (new.prefix, new.bound, new.dotted):
        return False
    if not old.qualname and not new.qualname:
        return renamed_pair(old, new, shape, renames())
    if not old.qualname or not new.qualname:
        return False
    return (old.qualname == new.qualname) != (old.file == new.file)


def infer_moves(
    lost: Mapping[str, object],
    grown: Mapping[str, object],
    shape: Shape,
    renames: Renames,
    proves: Callable[[Parsed, Parsed], str | None],
) -> tuple[list[Move], list[str]]:
    """Moves among ``lost`` (base entries) and ``grown`` (head entries), and tie findings.

    Pure: the inputs are not changed and the same inputs give the same result.
    """
    olds = {k: p for k in sorted(lost) if (p := parse_key(k, shape)) is not None}
    news = {k: p for k in sorted(grown) if (p := parse_key(k, shape)) is not None}
    partners: dict[str, list[str]] = {k: [] for k in olds}
    sources: dict[str, list[str]] = {k: [] for k in news}
    for old, po in olds.items():
        for new, pn in news.items():
            if _pair(po, pn, shape, renames):
                partners[old].append(new)
                sources[new].append(old)
    findings = [
        f"move of {new} is ambiguous between {', '.join(srcs)}"
        for new, srcs in sources.items()
        if len(srcs) > 1
    ] + [
        f"move of {old} is ambiguous between {', '.join(dests)}"
        for old, dests in partners.items()
        if len(dests) > 1
    ]
    moves: list[Move] = []
    for old, dests in partners.items():
        if len(dests) != 1 or len(sources[dests[0]]) != 1:
            continue
        new = dests[0]
        proof = proves(olds[old], news[new]) if entry_match(lost[old], grown[new]) else None
        if proof is not None:
            moves.append(Move(old, new, proof))
    return moves, findings
