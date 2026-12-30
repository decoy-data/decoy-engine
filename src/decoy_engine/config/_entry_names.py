"""A name that is a URL with a password is refused where it enters, before anything can show it.

A table, column, reference, namespace or layout name is data the engine repeats: in messages,
logs, plans and records. `refuse_name` is the one decision (the locator's `holds_password`), and
`NAME_PLACES` lists where a config holds names. A query, a fragment, a user with no password, a
plain URL, an e-mail address, a unit, a path and a UNC name all pass.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any, ClassVar

from pydantic import BaseModel, model_validator

from decoy_engine import reasons
from decoy_engine._safe_text._locator import scan_locator
from decoy_engine.errors import PipelineValidationError

KEYS = "@keys"  # the names are the keys of the mapping reached
EACH = "*"  # every item of a list, or every value of a mapping

_COLUMN_OPTIONS = ("group_by", "column", "anchor", "coherent_with")
_END = ("table", "columns")

NAME_PLACES: tuple[tuple[str, ...], ...] = (
    ("sources", KEYS),
    ("targets", KEYS),
    ("namespaces", KEYS),
    ("namespaces", EACH, "declared_by"),
    ("sources", EACH, "column_names"),
    ("sources", EACH, "layout", "columns", EACH, "name"),
    ("targets", EACH, "layout", "columns", EACH, "name"),
    ("tables", EACH, "name"),
    ("tables", EACH, "columns", EACH, "name"),
    ("tables", EACH, "columns", EACH, "namespace"),
    *(("tables", EACH, "columns", EACH, "provider_config", o) for o in _COLUMN_OPTIONS),
    ("tables", EACH, "generate_columns", EACH, "name"),
    ("tables", EACH, "generate_columns", EACH, "namespace"),
    ("tables", EACH, "generate_columns", EACH, "reference_table"),
    ("tables", EACH, "generate_columns", EACH, "reference_column"),
    *(("tables", EACH, "generate_columns", EACH, o) for o in _COLUMN_OPTIONS),
    *(("tables", EACH, "transforms", EACH, o) for o in ("by", "columns", "column")),
    ("relationships", EACH, "namespace"),
    *(("relationships", EACH, "parent", field) for field in _END),
    *(("relationships", EACH, "children", EACH, field) for field in _END),
    ("validators", EACH, "columns", KEYS),
    ("validators", EACH, "columns", EACH),
    ("post_scan", "dismissed", EACH, "table"),
    ("post_scan", "dismissed", EACH, "column"),
    ("subset", "seeds", EACH, "table"),
    ("subset", "seeds", EACH, "key_columns"),
    ("subset", "seeds", EACH, "predicates", EACH, "column"),
)


def refuse_name(name: object, position: str) -> None:
    """Raise `name_holds_password` at `position` when `name` is a URL with a password. The text
    holds the position and never the name."""
    if not isinstance(name, str) or "@" not in name or not scan_locator(name).holds_password:
        return
    code = reasons.config.NAME_HOLDS_PASSWORD
    raise PipelineValidationError(
        f"{position}: a name is a URL that holds a password; rename the column or table",
        path=position,
        code=code,
    )


def refuse_names(names: Iterable[object], position: str) -> None:
    """`refuse_name` for each of `names`; `position` holds `{}` for the item's number from 1."""
    for number, name in enumerate(names, 1):
        refuse_name(name, position.format(number))


def refused_table(name: str) -> str:
    """`name`, a table key a caller handed over, after `refuse_name`."""
    refuse_name(name, "a table name among the sources")
    return name


def refuse_decisions(decisions: Iterable[Any]) -> None:
    """`refuse_name` for the table and column each review decision names."""
    for number, decision in enumerate(decisions, 1):
        refuse_name(getattr(decision, "table", None), f"decision {number}, table")
        refuse_name(getattr(decision, "column", None), f"decision {number}, column")


def refuse_places(data: Any, places: Iterable[tuple[str, ...]]) -> None:
    """`refuse_name` at each of `places` in `data`."""
    for place in places:
        for position, name in _walk(data, place, ""):
            refuse_name(name, position)


def _get(node: Any, key: str) -> Any:
    if isinstance(node, Mapping):
        return node.get(key)
    if isinstance(node, BaseModel):  # a model the caller built already
        return getattr(node, key, None)
    return None


def _walk(node: Any, place: tuple[str, ...], at: str) -> Iterator[tuple[str, object]]:
    """`(position, name)` for each name `place` reaches from `node`. A position is made of field
    names and numbers only: a mapping key is itself a name, so it is given by its number."""
    if not place:
        if isinstance(node, str):
            yield at, node
        elif isinstance(node, (list, tuple)):
            for index, item in enumerate(node):
                yield f"{at}[{index}]", item
        return
    head, rest = place[0], place[1:]
    if head == KEYS:
        if isinstance(node, Mapping):
            for number, key in enumerate(node, 1):
                yield f"{at}, entry {number}", key
    elif head == EACH:
        if isinstance(node, Mapping):
            for number, value in enumerate(node.values(), 1):
                yield from _walk(value, rest, f"{at}, entry {number}")
        elif isinstance(node, (list, tuple)):
            for index, item in enumerate(node):
                yield from _walk(item, rest, f"{at}[{index}]")
    else:
        yield from _walk(_get(node, head), rest, f"{at}.{head}" if at else head)


def refuse_config_names(config: Any) -> None:
    """`refuse_name` at every place of `NAME_PLACES` in a config, raw or validated."""
    refuse_places(config, NAME_PLACES)


class CheckedNames(BaseModel):
    """A config model whose names are checked before anything else reads them. The error is not a
    `ValueError`, so Pydantic passes it through and no submitted value rides with it."""

    name_places: ClassVar[tuple[tuple[str, ...], ...]] = ()

    @model_validator(mode="before")
    @classmethod
    def _no_name_holds_a_password(cls, data: Any) -> Any:
        refuse_places(data, cls.name_places)
        return data


__all__ = [
    "EACH",
    "KEYS",
    "NAME_PLACES",
    "CheckedNames",
    "refuse_config_names",
    "refuse_decisions",
    "refuse_name",
    "refuse_names",
    "refused_table",
]
