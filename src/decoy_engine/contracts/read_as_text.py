"""Which source columns a config declares as `read_as_text`: the one reader of that key.

The columns belong to one source, so a reader, the hand-over gate and the config hash each ask
here and never read the key on their own. The rule itself, what a declared column becomes, is in
`decoy_engine.io._read_as_text`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

READ_AS_TEXT_KEY = "read_as_text"


def source_descriptor(config: Mapping[str, Any], table: str) -> Mapping[str, Any] | None:
    """The source of `table` in a config, or None when it has none. A raw config that the schema
    refuses can hold any shape here."""
    sources = config.get("sources")
    found = sources.get(table) if isinstance(sources, Mapping) else None
    return found if isinstance(found, Mapping) else None


def read_as_text_columns(descriptor: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The declared columns of one source descriptor, each once, in config order."""
    declared = descriptor.get(READ_AS_TEXT_KEY) if isinstance(descriptor, Mapping) else None
    return tuple(dict.fromkeys(declared or ()))


def read_as_text_hash_input(config: Mapping[str, Any]) -> dict[str, dict[str, list[str]]]:
    """What the semantic config hash adds: `{table: sorted columns}` under the key, or `{}` when no
    source declares one. A column read as text masks to other values than the number, so it is
    hashed; the rest of a source only says where the bytes are, so a local file and its cloud
    copy hash the same."""
    sources = config.get("sources")
    declared = {
        name: sorted(read_as_text_columns(descriptor))
        for name, descriptor in (sources.items() if isinstance(sources, Mapping) else ())
    }
    used = {name: columns for name, columns in declared.items() if columns}
    return {READ_AS_TEXT_KEY: used} if used else {}
