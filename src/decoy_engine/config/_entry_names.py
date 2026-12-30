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
from decoy_engine.contracts.option_row import name_options
from decoy_engine.errors import PipelineValidationError

KEYS = "@keys"  # the names are the keys of the mapping reached
EACH = "*"  # every item of a list, or every value of a mapping
OPTIONS = "@options"  # every value under an option key that holds a name, at any depth

# Generate keys that hold a name and that the generate catalog does not mark with a `ref_kind`.
_GENERATE_NAMES = frozenset(
    {"source_column", "from_table", "value_column", "weight_column"}
    | {"reference_table", "reference_column"}
)
_COLUMN_REFS = frozenset({"column", "column_list", "column_via_reference", "column_in_named_table"})
_VALIDATOR_NAMES = (
    *(f"{end}_{kind}" for end in ("parent", "child") for kind in ("table", "column")),
    "window_start_column",
    "window_end_column",
)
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
    ("tables", EACH, "columns", EACH, "coherent_with"),
    ("tables", EACH, "columns", EACH, "provider_config", OPTIONS),
    ("tables", EACH, "generate_columns", EACH, "name"),
    ("tables", EACH, "generate_columns", EACH, "namespace"),
    ("tables", EACH, "generate_columns", EACH, "reference_table"),
    ("tables", EACH, "generate_columns", EACH, "reference_column"),
    ("tables", EACH, "generate_columns", EACH, "coherent_with"),
    ("tables", EACH, "generate_columns", EACH, OPTIONS),
    *(("tables", EACH, "transforms", EACH, o) for o in ("by", "columns", "column")),
    ("relationships", EACH, "namespace"),
    *(("relationships", EACH, "parent", field) for field in _END),
    *(("relationships", EACH, "children", EACH, field) for field in _END),
    ("validators", EACH, "columns", KEYS),
    ("validators", EACH, "columns", EACH),
    *(("validators", EACH, "params", key) for key in _VALIDATOR_NAMES),
    ("validators", EACH, "params", "exempt", KEYS),
    ("validators", EACH, "params", "exempt", EACH),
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


def refuse_names(names: Iterable[object], position: str, *, label: object = None) -> None:
    """`refuse_name` for each of `names`; `position` holds `{}` for the item's number from 1.
    `label` is what a caller calls the whole set, checked first."""
    refuse_name(label, "the name given to the frame")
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
    options = _name_keys()
    for place in places:
        for position, name in _walk(data, place, "", options):
            refuse_name(name, position)


def _get(node: Any, key: str) -> Any:
    if isinstance(node, Mapping):
        return node.get(key)
    if isinstance(node, BaseModel):  # a model the caller built already
        return getattr(node, key, None)
    return None


def _name_keys() -> frozenset[str]:
    """The option keys that hold a name, read from the strategy and generate catalogs now."""
    from decoy_engine.config._generate_options import GENERATE_OPTIONS  # it imports this module

    generate = (spec for options in GENERATE_OPTIONS.values() for spec in options.keys.items())
    referring = {key for key, spec in generate if spec.ref_kind in _COLUMN_REFS}
    return name_options() | referring | _GENERATE_NAMES


def _named_options(
    node: Any, at: str, keys: frozenset[str], seen: set[int]
) -> Iterator[tuple[str, object]]:
    """`(position, value)` for each value under one of `keys`, however deep. A key the config
    wrote is not shown: a position holds engine keys and numbers only."""
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, BaseModel):
        node = dict(node)
    if isinstance(node, Mapping):
        for number, (key, value) in enumerate(node.items(), 1):
            known = isinstance(key, str) and key in keys
            here = f"{at}.{key}" if known else f"{at}, entry {number}"
            if known:
                yield from _walk(value, (), here, keys)
            yield from _named_options(value, here, keys, seen)
    elif isinstance(node, (list, tuple)):
        for index, item in enumerate(node):
            yield from _named_options(item, f"{at}[{index}]", keys, seen)


def _walk(
    node: Any, place: tuple[str, ...], at: str, keys: frozenset[str]
) -> Iterator[tuple[str, object]]:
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
    if head == OPTIONS:
        yield from _named_options(node, at, keys, set())
    elif head == KEYS:
        if isinstance(node, Mapping):
            for number, key in enumerate(node, 1):
                yield f"{at}, entry {number}", key
    elif head == EACH:
        if isinstance(node, Mapping):
            for number, value in enumerate(node.values(), 1):
                yield from _walk(value, rest, f"{at}, entry {number}", keys)
        elif isinstance(node, (list, tuple)):
            for index, item in enumerate(node):
                yield from _walk(item, rest, f"{at}[{index}]", keys)
    else:
        yield from _walk(_get(node, head), rest, f"{at}.{head}" if at else head, keys)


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
    "OPTIONS",
    "CheckedNames",
    "refuse_config_names",
    "refuse_decisions",
    "refuse_name",
    "refuse_names",
    "refused_table",
]
