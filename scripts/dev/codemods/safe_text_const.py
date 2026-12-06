"""F31 AE1c1 codemod: wrap the string literal of a simple engine error in `SafeText.const(...)`.

Usage: `python scripts/dev/codemods/safe_text_const.py MODE [PATH ...]` with MODE `check` or
`apply`. PATH is a file or folder under `src/decoy_engine`; with none, the whole package. The
class table is always built from the whole package. `check` writes nothing and exits 1 when a
`convert` row exists. `apply` rewrites files in place. A wrong mode, a path outside the package,
a file that does not parse, or a failed proof (see `proof`) exits 2 and names the path only.

Rows: `convert|done|hand <path>:<line> <Class> [reason]`, `import <path>`, then a `summary` line.
Rows never carry source text. The tool reads source as text and imports no engine module.
Plan: docs/plans/2026-12-06-f31-ae1c1-codemod.md. AE1c2 runs it on `src/`.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple, cast

MODES = ("check", "apply")
ROOT_CLASS = "DecoyError"
BUILTIN_BASES = frozenset(
    {"Exception", "ValueError", "TypeError", "RuntimeError", "LookupError", "KeyError"}
)
MARKS = frozenset(
    {
        "__init__",
        "__new__",
        "__str__",
        "__reduce__",
        "__reduce_ex__",
        "__getstate__",
        "__setstate__",
    }
)
WRAPPER = "SafeText"
LEAF_MODULES = ("decoy_engine._safe_text", "decoy_engine.safe_output")
IMPORT_LINE = "from decoy_engine._safe_text import SafeText"
COUNT_KEYS = ("convert", "done", "hand", "other")


class ToolError(Exception):
    """A refusal; `path` is all the message carries."""


class ClassDefInfo(NamedTuple):
    name: str
    bases: tuple[str, ...]  # last name of each base; "?" for a base that is not a name
    marked: bool


Table = dict[str, list[ClassDefInfo]]


def _base_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return "?"


def _is_marked(node: ast.ClassDef) -> bool:
    if node.decorator_list:
        return True
    for stmt in node.body:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef) and stmt.name in MARKS:
            return True
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [getattr(stmt, "target", None)]
        if any(isinstance(t, ast.Name) and t.id in MARKS for t in targets):
            return True
    return False


def _parse(path: Path, text: str) -> ast.Module:
    try:
        return ast.parse(text)
    except SyntaxError as exc:
        raise ToolError(str(path)) from exc


def _py_files(root: Path) -> list[Path]:
    return sorted(root.rglob("*.py"))


def class_table(src_root: Path) -> Table:
    """Every class under `src_root`, at any nesting, by name."""
    table: Table = {}
    for path in _py_files(src_root):
        for node in ast.walk(_parse(path, path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                info = ClassDefInfo(
                    node.name, tuple(_base_name(b) for b in node.bases), _is_marked(node)
                )
                table.setdefault(node.name, []).append(info)
    return table


def _reaches_root(info: ClassDefInfo, table: Table, seen: frozenset[str] = frozenset()) -> bool:
    if info.name == ROOT_CLASS or ROOT_CLASS in info.bases:
        return True
    return any(
        _reaches_root(d, table, seen | {info.name})
        for b in info.bases
        if b in table and b not in seen
        for d in table[b]
    )


def _is_simple(info: ClassDefInfo, table: Table, seen: frozenset[str] = frozenset()) -> bool:
    if info.name == ROOT_CLASS:
        return True  # the root's own marks are skipped: AE1b3 gives it an `__init__`
    if info.marked:
        return False
    for base in info.bases:
        if base == ROOT_CLASS or base in seen:
            continue
        if base in table:
            if not all(_is_simple(d, table, seen | {info.name}) for d in table[base]):
                return False
        elif base not in BUILTIN_BASES:
            return False
    return True


def _kind(name: str, table: Table) -> str:
    """`none`, `simple`, `shaped` or `ambiguous` for the class a call names."""
    defs = table.get(name, [])
    if not any(_reaches_root(d, table) for d in defs):
        return "none"
    if len(defs) > 1:
        return "ambiguous"
    return "simple" if _is_simple(defs[0], table) else "shaped"


def _is_str(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _is_wrap(node: ast.AST | None) -> bool:
    """`SafeText.const(<string literal>)` and nothing else."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "const"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == WRAPPER
        and len(node.args) == 1
        and not node.keywords
        and _is_str(node.args[0])
    )


def _imports(tree: ast.Module) -> tuple[dict[str, str], set[str]]:
    """The alias map (local name to class name, for engine imports) and the names imported from
    outside `decoy_engine` (a same-named foreign class is not a site)."""
    aliases: dict[str, str] = {}
    outside: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        inside = node.level > 0 or (node.module or "").split(".")[0] == "decoy_engine"
        for item in node.names:
            if inside:
                if item.asname:
                    aliases[item.asname] = item.name
            else:
                outside.update({item.name, item.asname or item.name})
    return aliases, outside


def _wrapper_binding(tree: ast.Module) -> str:
    """`bound` when a top-level import binds exactly `SafeText` to the leaf class, `taken` when
    anything else binds that name at top level, else `none`."""
    state = "none"
    for node in tree.body:
        if isinstance(node, ast.ImportFrom | ast.Import):
            for item in node.names:
                local = item.asname or item.name.split(".")[0]
                if local != WRAPPER:
                    continue
                leaf = (
                    isinstance(node, ast.ImportFrom)
                    and node.level == 0
                    and node.module in LEAF_MODULES
                    and item.name == WRAPPER
                )
                if not leaf:
                    return "taken"
                state = "bound"
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name == WRAPPER:
                return "taken"
        elif isinstance(node, ast.Assign | ast.AnnAssign | ast.AugAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
            if WRAPPER in names:
                return "taken"
    return state


def _last_import(tree: ast.Module) -> ast.stmt | None:
    found = [n for n in tree.body if isinstance(n, ast.Import | ast.ImportFrom)]
    return max(found, key=lambda n: n.end_lineno or 0) if found else None


class _FileResult(NamedTuple):
    rows: list[tuple[int, str]]  # (line, row text without the path)
    counts: dict[str, int]
    sites: list[ast.expr]  # the literal nodes to wrap
    anchor: ast.stmt | None  # where the new import goes, None when none is needed


def _analyze(source: str, table: Table, path: Path | str = "<scratch>") -> _FileResult:
    tree = _parse(Path(str(path)), source)
    aliases, outside = _imports(tree)
    binding = _wrapper_binding(tree)
    anchor = _last_import(tree)
    rows: list[tuple[int, str]] = []
    counts = dict.fromkeys(COUNT_KEYS, 0)
    sites: list[ast.expr] = []

    def add(kind: str, line: int, cls: str, reason: str = "") -> None:
        counts[kind] += 1
        rows.append((line, f"{kind} {{path}}:{line} {cls}{' ' + reason if reason else ''}"))

    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        func = call.func
        if isinstance(func, ast.Name):
            local, cls = func.id, aliases.get(func.id, func.id)
        elif isinstance(func, ast.Attribute):
            local = cls = func.attr
        else:
            continue
        kind = _kind(cls, table)
        if kind == "none" or {local, cls} & outside:
            continue
        first = call.args[0] if call.args else None
        if _is_wrap(first):
            add("done", call.lineno, cls)
            continue
        literal_kw = any(k.arg == "message" and _is_str(k.value) for k in call.keywords)
        if not (_is_str(first) or literal_kw):
            counts["other"] += 1
        elif kind == "ambiguous":
            add("hand", call.lineno, cls, "ambiguous_name")
        elif kind == "shaped":
            add("hand", call.lineno, cls, "shaped_class")
        elif not _is_str(first):
            counts["other"] += 1  # a literal `message=` on a simple class
        elif len(call.args) > 1 or call.keywords:
            add("hand", call.lineno, cls, "extra_args")
        elif binding == "taken":
            add("hand", call.lineno, cls, "safe_text_name_taken")
        elif anchor is None:
            add("hand", call.lineno, cls, "no_import_block")
        else:
            sites.append(cast(ast.expr, first))
            add("convert", call.lineno, cls)
    needs_import = bool(sites) and binding == "none"
    if needs_import:
        rows.append((0, "import {path}"))
    return _FileResult(rows, counts, sites, anchor if needs_import else None)


def rewrite(source: str, table: Table) -> str:
    """`source` with each `convert` literal wrapped, and the import added when it is missing."""
    result = _analyze(source, table)
    if not result.sites:
        return source
    data = source.encode("utf-8")
    starts = [0]
    for line in data.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    edits: list[tuple[int, bytes]] = []
    for node in result.sites:
        end_line = node.end_lineno or node.lineno
        edits.append((starts[node.lineno - 1] + node.col_offset, f"{WRAPPER}.const(".encode()))
        edits.append((starts[end_line - 1] + (node.end_col_offset or 0), b")"))
    if result.anchor is not None:
        at = starts[result.anchor.end_lineno or 0]
        lead = b"" if data[:at].endswith(b"\n") else b"\n"
        edits.append((at, lead + IMPORT_LINE.encode() + b"\n"))
    for offset, text in sorted(edits, key=lambda e: e[0], reverse=True):
        data = data[:offset] + text + data[offset:]
    return data.decode("utf-8")


def _same(old: object, new: object) -> bool:
    """Walk both trees together. A wrapper in `new` over a node that is not a wrapper in `old`
    is an added wrapper: it is compared through to its literal. A wrapper that `old` had must
    still be one in `new`, so a dropped wrapper shows as a difference."""
    if (
        isinstance(new, ast.AST)
        and _is_wrap(new)
        and not (isinstance(old, ast.AST) and _is_wrap(old))
    ):
        return _same(old, cast(ast.Call, new).args[0])
    if isinstance(old, ast.AST):
        return type(old) is type(new) and all(
            _same(getattr(old, f, None), getattr(new, f, None)) for f in old._fields
        )
    if isinstance(old, list):
        return (
            isinstance(new, list)
            and len(old) == len(new)
            and all(_same(o, n) for o, n in zip(old, new, strict=True))
        )
    return type(old) is type(new) and old == new


def proof(old: str, new: str) -> bool:
    """True when `new` equals `old` once the wrappers this rewrite added (each a
    `SafeText.const(<string literal>)` over a node `old` did not wrap) and the added import line
    are taken out. A pre-existing wrapper must survive. A `new` that does not parse is refused."""
    try:
        new_tree = ast.parse(new)
    except SyntaxError:
        return False
    old_tree = ast.parse(old)
    wanted = ast.dump(ast.parse(IMPORT_LINE).body[0])
    extra = sum(ast.dump(n) == wanted for n in new_tree.body) - sum(
        ast.dump(n) == wanted for n in old_tree.body
    )
    if extra < 0 or extra > 1:
        return False
    if extra:
        index = next(i for i, n in enumerate(new_tree.body) if ast.dump(n) == wanted)
        del new_tree.body[index]
    return _same(old_tree, new_tree)


def row_key(row: str) -> tuple[str, int, str]:
    location = row.split(" ")[1]
    path, _, line = location.partition(":")
    return path, int(line or 0), row


def _targets(src_root: Path, paths: Iterable[Path] | None) -> list[Path]:
    if paths is None:
        return _py_files(src_root)
    found: set[Path] = set()
    for given in paths:
        resolved = given.resolve()
        if not resolved.is_relative_to(src_root.resolve()) or not resolved.exists():
            raise ToolError(str(given))
        found.update(_py_files(resolved) if resolved.is_dir() else [resolved])
    return sorted(found)


def _display(path: Path, src_root: Path) -> str:
    return path.resolve().relative_to(src_root.resolve().parent.parent).as_posix()


def classify(src_root: Path, paths: Iterable[Path] | None) -> tuple[list[str], dict[str, int]]:
    """The sorted rows and the counts for `paths` (default: all of `src_root`)."""
    table = class_table(src_root)
    rows: list[str] = []
    counts = dict.fromkeys(COUNT_KEYS, 0)
    for path in _targets(src_root, paths):
        result = _analyze(path.read_text(encoding="utf-8"), table, path)
        shown = _display(path, src_root)
        rows += [text.format(path=shown) for _, text in result.rows]
        for key in COUNT_KEYS:
            counts[key] += result.counts[key]
    return sorted(rows, key=row_key), counts


def _apply(src_root: Path, paths: Iterable[Path] | None) -> None:
    """Prove every changed file first and write only when all of them pass."""
    table = class_table(src_root)
    pending: list[tuple[Path, str]] = []
    for path in _targets(src_root, paths):
        old = path.read_text(encoding="utf-8")
        new = rewrite(old, table)
        if new == old:
            continue
        if not proof(old, new):
            raise ToolError(_display(path, src_root))
        pending.append((path, new))
    for path, new in pending:
        path.write_text(new, encoding="utf-8")


def main(argv: list[str], src_root: Path | None = None) -> int:
    root = src_root or Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
    if not argv or argv[0] not in MODES:
        print(f"usage: safe_text_const.py {{{','.join(MODES)}}} [PATH ...]", file=sys.stderr)
        return 2
    mode, given = argv[0], [Path(a) for a in argv[1:]] or None
    try:
        rows, counts = classify(root, given)
        if mode == "apply":
            _apply(root, given)
    except ToolError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    for row in rows:
        print(row)
    print("summary " + " ".join(f"{k}={counts[k]}" for k in COUNT_KEYS))
    return 1 if mode == "check" and counts["convert"] else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
