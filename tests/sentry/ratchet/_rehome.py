"""Admission of moved keys into a baseline: declared ``moved_from`` and inferred moves.

``tests/sentry/_ratchet.py`` loads this file by path (``_helper("_rehome")``), the same way it
loads ``_integrity.py``, and hands it the vendored rules (``layout/_moves.py``) and the key
table (``ratchet/_identity.py``) it loaded itself. The rules live in ``_moves.py``; this file
only wires them to the base tree, the checkout and git's rename list.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import ModuleType
from typing import Any


def _site_parts(key: str) -> tuple[str, str, str] | None:
    """Split ``<file>::<qualname>::<name>`` with an optional all-digit ``::<ordinal>`` suffix."""
    parts = key.split("::")
    if len(parts) == 4 and parts[3].isdigit():
        parts = parts[:3]
    return (parts[0], parts[1], parts[2]) if len(parts) == 3 else None


def site_gone(key: str, tree: Any, read_head: Any, mv: ModuleType) -> bool:
    """True when ``<file>.py::<qualname>::<name>`` is proven absent from the source tree.

    ``<file>`` is relative to ``src/``. Proof by AST: the qualified def or class is missing, or it
    is present but neither binds nor reads ``name`` in any same-named def. A qualname part that is
    not an identifier (``<lambda>``) is never proven. A missing file proves it only when the file
    existed at the base. A key of another shape, an unresolvable path, or a file that never
    existed is "not proven" and returns false.
    """
    parts = _site_parts(key)
    if parts is None or not parts[0].endswith(".py") or not parts[2].isidentifier():
        return False
    file, qualname, name = parts
    if not all(q.isidentifier() for q in qualname.split(".")):
        return False
    try:
        text = read_head(f"src/{file}")  # the checkout reader: no links, proven absence only
        nodes = [] if text is None else mv.qualname_nodes(ast.parse(text), qualname)
    except Exception:
        return False
    if text is None:
        return bool(tree.has_file(f"src/{file}"))
    return not any(mv.mentions(n, name) for node in nodes for n in ast.walk(node))


def admit(
    sid: str,
    root: Path,
    tree: Any,
    helper: ModuleType,
    mv: ModuleType,
    ident: ModuleType,
    grown: frozenset[str],
    head_entries: dict[str, object],
    lost: dict[str, object],
    legacy: bool,
) -> tuple[frozenset[str], list[str], list[str]]:
    """Split ``grown`` into admitted moves and the rest: ``(still grown, report, findings)``.

    A declared move names the old key in ``moved_from``. For the two ``legacy`` sentries it keeps
    the binding proof (same bound name, no reference left at the old site). For any other sentry
    with a key shape it needs the old qualified def gone and the whole bound kept. After the
    declarations, unclaimed keys of a sentry with a key shape may pair by inference (``_moves``).
    Every admitted pair also passes ``entry_match`` (a counted legacy move: only when the lost
    entry carries a ``max``). Each admission is one report line.
    """
    base_side, head_side = helper.Side("base", root, tree), helper.Side("head", root)

    # The moves module cannot import the helper's error types, so it knows one ``ReadError``.
    read_errors = (helper.InputReadError, helper.BaseReadError)

    def read_base(path: str) -> str | None:
        try:
            return helper.open_input(base_side, path)
        except read_errors as exc:
            raise mv.ReadError(path) from exc

    def raw_head(path: str) -> str | None:
        return helper.open_input(head_side, path)

    def read_head(path: str) -> str | None:
        try:
            return raw_head(path)
        except read_errors as exc:
            raise mv.ReadError(path) from exc

    def raw_renames() -> dict[str, str]:
        return helper.checkout_renames(root, tree.sha)

    def renames() -> dict[str, str]:
        try:
            return raw_renames()
        except read_errors as exc:
            raise mv.ReadError("renames") from exc

    shape = ident.IDENTITY.get(sid)
    claims: dict[str, list[str]] = {}
    for key in grown:
        entry = head_entries.get(key)
        old = entry.get("moved_from") if isinstance(entry, dict) else None
        if isinstance(old, str):
            claims.setdefault(old, []).append(key)
    reserved_new = {key for keys in claims.values() for key in keys}
    remaining, report = set(grown), []
    for old, keys in sorted(claims.items()):
        new = keys[0]
        if len(keys) != 1 or old not in lost:
            continue
        counted = isinstance(lost[old], dict) and "max" in lost[old]  # type: ignore[operator]
        if legacy:
            old_parts, new_parts = _site_parts(old), _site_parts(new)
            ok = old_parts is not None and new_parts is not None and old_parts[2] == new_parts[2]
            ok = ok and (not counted or mv.entry_match(lost[old], head_entries[new]))
            proof = "old site gone" if ok and site_gone(old, tree, raw_head, mv) else None
        elif shape is not None and mv.entry_match(lost[old], head_entries[new]):
            po, pn = mv.parse_key(old, shape), mv.parse_key(new, shape)
            same = po is not None and pn is not None
            same = same and (po.prefix, po.bound, po.dotted) == (pn.prefix, pn.bound, pn.dotted)  # type: ignore[union-attr]
            proof = mv.prove(po, pn, shape, read_base, read_head, renames, False) if same else None
        else:
            proof = None
        if proof is not None:
            remaining.discard(new)
            report.append(f"{sid}: moved {old} -> {new} (declared; {proof})")
    if shape is None:
        return frozenset(remaining), report, []
    pool_lost = {k: e for k, e in lost.items() if k not in claims}
    pool_grown = {k: head_entries[k] for k in sorted(remaining - reserved_new)}

    def proves(po: Any, pn: Any) -> str | None:
        return mv.prove(po, pn, shape, read_base, read_head, renames)

    moves, ties = mv.infer_moves(pool_lost, pool_grown, shape, raw_renames, proves)
    for move in moves:
        remaining.discard(move.new)
        report.append(f"{sid}: moved {move.old} -> {move.new} (inferred; {move.proof})")
    return frozenset(remaining), report, [f"{sid}: {t}" for t in ties]
