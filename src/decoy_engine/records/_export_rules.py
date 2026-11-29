"""The default-export rule of a record kind: how its payload is proven free of paths and values.

Every writable kind declares one (``KindSpec.export_rule``; a spec without one is refused), so a
new kind cannot ship an export that only strips what someone remembered to name. A rule takes the
payload and returns the version safe to export plus whether it removed a remote locator, or
``None`` when it cannot prove the payload safe, in which case the record is withheld.

After any rule, ``declared_pass`` judges each declared position: a location through
``export_name`` (its file name when provably local, else the placeholder) and a name through
``approve_name`` (a refused name gets a placeholder that is unique in the record).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from decoy_engine.reasons import REMOTE_LOCATION, approve_name, is_remote

__all__ = ["ExportRule", "declared_pass", "export_name", "holds_refused", "pointer_rule"]

ExportRule = Callable[[dict[str, Any]], "tuple[dict[str, Any], bool] | None"]

_SEPARATORS = re.compile(r"[\\/]+")
_KEYS = "~keys"


def _file_name(value: str) -> str:
    parts = [p for p in _SEPARATORS.split(value) if p]
    return parts[-1] if parts else value


def export_name(value: str) -> str:
    """What a location leaves a default export as: its file name when it is provably local,
    else the placeholder. The basename is never taken first, since a URL's last segment can be
    a token."""
    return REMOTE_LOCATION if is_remote(value) else _file_name(value)


def _segments(pointer: str) -> list[str]:
    return pointer.split("/")[2:]


def _children(node: Any, head: str) -> list[Any]:
    if head == "*" and isinstance(node, list):
        return list(node)
    if head == "*" and isinstance(node, dict):
        return list(node.values())
    if isinstance(node, dict) and head in node:
        return [node[head]]
    return []


def _reduce(node: Any, segments: list[str]) -> bool:
    """Reduce the strings the pointer ``segments`` reach to export names. True when one changed."""
    head, rest = segments[0], segments[1:]
    if isinstance(node, dict) and head != "*" and head in node and not rest:
        value = node[head]
        if isinstance(value, str) and export_name(value) != value:
            node[head] = export_name(value)
            return True
        return False
    if not rest:
        return False
    return any([_reduce(child, rest) for child in _children(node, head)])


def _strings_at(node: Any, segments: list[str]) -> Iterator[str]:
    """Every ``str`` the pointer reaches; a final ``~keys`` reaches the keys of a map."""
    head, rest = segments[0], segments[1:]
    if head == _KEYS:
        if isinstance(node, dict):
            yield from (k for k in node if isinstance(k, str))
        return
    for child in _children(node, head):
        if rest:
            yield from _strings_at(child, rest)
        elif isinstance(child, str):
            yield child


def _rename(node: Any, segments: list[str], names: dict[str, str]) -> None:
    """Replace each ``str`` the pointer reaches that ``names`` maps, keeping map order."""
    head, rest = segments[0], segments[1:]
    if head == _KEYS:
        if isinstance(node, dict):
            renamed = {names.get(k, k): v for k, v in node.items()}
            node.clear()
            node.update(renamed)
        return
    if rest:
        for child in _children(node, head):
            _rename(child, rest, names)
        return
    if isinstance(node, list) and head == "*":
        node[:] = [names.get(v, v) if isinstance(v, str) else v for v in node]
    elif isinstance(node, dict):
        keys = list(node) if head == "*" else [head] if head in node else []
        for key in keys:
            if isinstance(node[key], str):
                node[key] = names.get(node[key], node[key])


def _numbered(n: int) -> str:
    return REMOTE_LOCATION if n == 1 else f"{REMOTE_LOCATION} ({n})"


def _placeholder_names(values: Iterable[str], reserved: Iterable[str] = ()) -> dict[str, str]:
    """A placeholder for each distinct refused name, none equal to a kept or reserved name.

    Refused names are taken in code point order, so the same record always gets the same map.
    """
    seen = set(values)
    taken = {v for v in seen if approve_name(v) is not None} | set(reserved)
    names: dict[str, str] = {}
    for raw in sorted(v for v in seen if approve_name(v) is None):
        n = 1
        while _numbered(n) in taken:
            n += 1
        names[raw] = _numbered(n)
        taken.add(names[raw])
    return names


def holds_refused(
    payload: dict[str, Any], path_fields: tuple[str, ...], name_fields: tuple[str, ...]
) -> bool:
    """True when a declared position holds a value the export will replace with a placeholder:
    a location that is not provably local (and not already the placeholder), or a refused name."""
    for pointer in path_fields:
        if any(
            is_remote(v) and v != REMOTE_LOCATION for v in _strings_at(payload, _segments(pointer))
        ):
            return True
    return any(
        approve_name(v) is None for p in name_fields for v in _strings_at(payload, _segments(p))
    )


def declared_pass(
    payload: dict[str, Any],
    path_fields: tuple[str, ...],
    name_fields: tuple[str, ...],
    reserved: Iterable[str] = (),
) -> dict[str, Any]:
    """``payload`` with every declared location through ``export_name`` and every refused name
    replaced by its placeholder. One map serves the whole record, so a ``row_counts`` key and the
    strategy that names the same table get the same placeholder."""
    out = copy.deepcopy(payload)
    for pointer in path_fields:
        _reduce(out, _segments(pointer))
    found = [v for p in name_fields for v in _strings_at(out, _segments(p))]
    names = _placeholder_names(found, reserved)
    if names:
        for pointer in name_fields:
            _rename(out, _segments(pointer), names)
    return out


def _drop(node: Any, segments: list[str]) -> bool:
    """Remove the set values the pointer ``segments`` reaches. True when one was removed."""
    head, rest = segments[0], segments[1:]
    if head == "*":
        if isinstance(node, list):
            children: list[Any] = list(node)
        elif isinstance(node, dict):
            children = list(node.values())
        else:
            return False
        return any([_drop(child, rest) for child in children])
    if not isinstance(node, dict) or head not in node:
        return False
    if rest:
        return _drop(node[head], rest)
    if node[head] is None:
        return False
    del node[head]
    return True


def pointer_rule(
    path_fields: tuple[str, ...],
    locator_fields: tuple[str, ...] = (),
    *,
    scrub: Callable[[dict[str, Any]], bool] | None = None,
) -> ExportRule:
    """A rule from JSON-pointer lists: path fields go through ``export_name`` and locator fields
    removed. ``scrub`` edits a copy in place for
    what the pointers cannot say (free text, loose structures) and returns False when what is left
    cannot be proven value-free."""

    def rule(payload: dict[str, Any]) -> tuple[dict[str, Any], bool] | None:
        out = copy.deepcopy(payload)
        if scrub is not None and not scrub(out):
            return None
        for pointer in path_fields:
            _reduce(out, _segments(pointer))
        removed = any([_drop(out, _segments(pointer)) for pointer in locator_fields])
        return out, removed

    return rule
