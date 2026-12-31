"""Where a config holds names, and the check of each.

`NAME_PLACES` lists the places; the option keys that hold a name come from the catalogs
(`name_options`). A name that itself begins `scheme://user:password@`, with anything
after it, is refused (`_config_text.refuse_name`); every other form passes.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from pydantic import BaseModel, model_validator

from decoy_engine._config_text import refuse_name
from decoy_engine.contracts.option_row import name_options, nested_options

KEYS = "<keys>"  # the names are the keys of the mapping reached
EACH = "*"  # every item of a list, or every value of a mapping
OPTIONS = "<options>"  # every value under an option key that holds a name, at any depth

# Generate keys that hold a name and that the generate catalog does not mark with a `ref_kind`
# (the marked ones register with `name_options`).
_GENERATE_NAMES = frozenset(
    {"source_column", "from_table", "value_column", "weight_column"}
    | {"reference_table", "reference_column"}
)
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
    ("sources", EACH, "read_as_text"),
    ("sources", EACH, "layout", "columns", EACH, "name"),
    ("targets", EACH, "layout", "columns", EACH, "name"),
    ("tables", EACH, "name"),
    ("tables", EACH, "unique_together", EACH),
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
    ("subset", "edge_directions", KEYS),
    ("subset", "seeds", EACH, "table"),
    ("subset", "seeds", EACH, "key_columns"),
    ("subset", "seeds", EACH, "predicates", EACH, "column"),
)


def _get(node: Any, key: str) -> Any:
    if isinstance(node, Mapping):
        return node.get(key)
    if isinstance(node, BaseModel):  # a model the caller built already
        return getattr(node, key, None)
    return None


Segments = tuple[str | int, ...]


def _named_options(
    node: Any, at: Segments, keys: frozenset[str], seen: set[int]
) -> Iterator[tuple[Segments, object]]:
    """`(position, value)` for each value under one of `keys`, through the declared option
    structures (`nested_options`) only: any other value is a literal. A key the config wrote is
    not shown: a position holds engine keys and indexes only."""
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, BaseModel):
        node = dict(node)
    if isinstance(node, Mapping):
        for key, value in node.items():
            if isinstance(key, str) and key in keys:
                yield from _walk(value, (), (*at, key), keys)
            elif isinstance(key, str) and key in nested_options():
                yield from _named_options(value, (*at, key), keys, seen)
    elif isinstance(node, (list, tuple)):
        for index, item in enumerate(node):
            yield from _named_options(item, (*at, index), keys, seen)


def _walk(
    node: Any, place: tuple[str, ...], at: Segments, keys: frozenset[str]
) -> Iterator[tuple[Segments, object]]:
    """`(position, name)` for each name `place` reaches from `node`. A mapping key is itself a
    name, so it is given by its index."""
    if not place:
        if isinstance(node, str):
            yield at, node
        elif isinstance(node, (list, tuple)):
            for index, item in enumerate(node):
                yield (*at, index), item
        return
    head, rest = place[0], place[1:]
    if head == OPTIONS:
        yield from _named_options(node, at, keys, set())
    elif head == KEYS:
        if isinstance(node, Mapping):
            for index, key in enumerate(node):
                yield (*at, index), key
    elif head == EACH:
        if isinstance(node, Mapping):
            for index, value in enumerate(node.values()):
                yield from _walk(value, rest, (*at, index), keys)
        elif isinstance(node, (list, tuple)):
            for index, item in enumerate(node):
                yield from _walk(item, rest, (*at, index), keys)
    else:
        yield from _walk(_get(node, head), rest, (*at, head), keys)


def refuse_places(data: Any, places: Iterable[tuple[str, ...]]) -> None:
    """`refuse_name` at each of `places` in `data`."""
    keys = name_options() | _GENERATE_NAMES
    for place in places:
        for position, name in _walk(data, place, (), keys):
            refuse_name(name, *position)


def refuse_config_names(config: Any) -> None:
    """`refuse_name` at every place of `NAME_PLACES` in a config, raw or validated."""
    refuse_places(config, NAME_PLACES)


def names_checked(places: tuple[tuple[str, ...], ...]) -> Any:
    """The before-validator a config model declares, so its names are checked before anything
    else reads them. The error is not a `ValueError`: Pydantic passes it through, and no
    submitted value rides with it."""

    def check(cls: type[BaseModel], data: Any) -> Any:
        refuse_places(data, places)
        return data

    method: Any = classmethod(check)  # pydantic's stubs do not type a bound factory
    return model_validator(mode="before")(method)


__all__ = [
    "EACH",
    "KEYS",
    "NAME_PLACES",
    "OPTIONS",
    "names_checked",
    "refuse_config_names",
    "refuse_places",
]
