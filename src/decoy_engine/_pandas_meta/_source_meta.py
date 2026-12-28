"""The decoded `b"pandas"` footer blob of a source schema, and the checks pyarrow's reader needs.

`parse_source_meta` decodes the blob once with the standard-library `json.loads` (as pyarrow's
`schema.pandas_metadata` does) and answers one question: will pyarrow's `to_pandas` read this blob
without raising? It returns a `SourceMeta`, or a `MalformedMeta` that names at most one field and
carries no backend text. The structural rules cover exactly the keys the three conversion channels
read (zone, extension and label), as pyarrow 24 reads them. Other structural cases keep main's
behavior (G-20).

`SourceMeta` gives one lookup per channel because pyarrow resolves a descriptor to a field
differently in each: the zone channel by `field_name`, then `name`, then the stored index name; the
extension channel by `field_name` when the key is present, else `name`; the label channel by
`field_name` when present, else the name as text. The verdicts that use them are in
`decoy_engine.io._descriptor_channels`. Imports only `pyarrow` and the standard library.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any, Final

import pyarrow as pa

_UNDECODABLE: Final = object()


@dataclass(frozen=True)
class MalformedMeta:
    """A blob pyarrow cannot read. `field` names the field it was found on, when one is known."""

    field: str | None = None


@dataclass(frozen=True)
class SourceMeta:
    """A structurally valid blob, with the per-channel entry lookups for one schema."""

    columns: tuple[dict[str, Any], ...] = ()
    names: tuple[str, ...] = ()
    stored_index: frozenset[str] = frozenset()
    zone_owner: tuple[str | None, ...] = ()

    def zone_entries(self, field_name: str) -> list[dict[str, Any]]:
        """The `columns` entries pyarrow's time-zone pass resolves to this field."""
        pairs = zip(self.columns, self.zone_owner, strict=True)
        return [entry for entry, owner in pairs if owner == field_name]

    def extension_entries(self, field_name: str) -> list[dict[str, Any]]:
        """The entries the extension-dtype pass keys to this field, in blob order. The key is
        `field_name` whenever that key is present, even when its value is None or empty."""
        return [e for e in self.columns if _extension_key(e) == field_name]

    def labels(self) -> dict[Any, Any]:
        """Frame label by field key, the last entry for a key winning, as pyarrow builds it.
        Raises `TypeError` for a name pyarrow cannot turn into text."""
        return {_label_key(e): e["name"] for e in self.columns}


def _extension_key(entry: dict[str, Any]) -> Any:
    return entry["field_name"] if "field_name" in entry else entry["name"]


def _label_key(entry: dict[str, Any]) -> Any:
    if "field_name" in entry:
        return entry["field_name"]
    name = entry["name"]
    if isinstance(name, (list, dict)):
        raise TypeError("a column name pyarrow cannot read")
    return name if isinstance(name, (str, float)) or name is None else str(name)


def _decode(schema: pa.Schema) -> tuple[bool, Any]:
    raw = (schema.metadata or {}).get(b"pandas")
    if raw is None:
        return False, None
    try:
        # UTF-8 first, as pyarrow's `pandas_metadata` does. `json.loads` on bytes would also
        # detect UTF-16 and UTF-32, a footer pyarrow refuses.
        return True, json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return True, _UNDECODABLE


def decode_pandas_blob(schema: pa.Schema) -> Any | None:
    """The decoded blob, or None when there is none or it does not decode."""
    return decode_pandas_footer(schema)[0]


def decode_pandas_footer(schema: pa.Schema) -> tuple[Any | None, bool]:
    """The decoded blob and whether a footer is present but does not decode (as pyarrow reads
    it: UTF-8 JSON). An absent footer is `(None, False)`; an undecodable one `(None, True)`."""
    _, value = _decode(schema)
    return (None, True) if value is _UNDECODABLE else (value, False)


def parse_source_meta(schema: pa.Schema) -> SourceMeta | MalformedMeta:
    """Decode and validate the blob of `schema`. No blob gives an empty `SourceMeta`."""
    present, value = _decode(schema)
    if not present:
        return SourceMeta(names=tuple(schema.names))
    if value is _UNDECODABLE:
        return MalformedMeta()
    return source_meta_from(value, schema)


def _zone_key(entry: dict[str, Any], position: int, n_columns: int, index: list[str]) -> Any:
    raw = entry.get("field_name")
    if not raw:  # a blob written by pyarrow before 0.8 or by fastparquet
        raw = index[position - n_columns] if position >= n_columns else entry["name"]
        if raw is None:
            raw = "None"
    return raw


def _is_range(descriptor: Any) -> bool:
    return (
        isinstance(descriptor, dict)
        and descriptor.get("kind") == "range"
        and all(key in descriptor for key in ("name", "start", "stop", "step"))
    )


def _breaks_zone_pass(entry: dict[str, Any], field: pa.Field) -> bool:
    """True when the entry of a present timestamp field would raise in pyarrow's zone pass."""
    if not pa.types.is_timestamp(field.type) or entry["pandas_type"] != "datetimetz":
        return False
    if "metadata" not in entry:
        return True
    meta = entry["metadata"]
    if not meta:
        return False
    return not isinstance(meta, dict) or not isinstance(meta.get("timezone") or "", str)


def source_meta_from(value: Any, schema: pa.Schema) -> SourceMeta | MalformedMeta:
    """Validate a decoded blob against `schema` (see the module docstring)."""
    if not isinstance(value, dict):
        return MalformedMeta()
    columns, index = value.get("columns"), value.get("index_columns")
    if not isinstance(columns, list) or not isinstance(index, list):
        return MalformedMeta()
    if not all(isinstance(c, dict) and "name" in c and "numpy_type" in c for c in columns):
        return MalformedMeta()
    index_names = [i for i in index if isinstance(i, str)]
    try:
        keys = {c.get("field_name", c["name"]) for c in columns}
        n_columns = len(columns) - len(index_names)
        zone_keys = [_zone_key(c, i, n_columns, index_names) for i, c in enumerate(columns)]
        positions = [schema.get_field_index(key) for key in zone_keys]
    except (TypeError, ValueError):  # an unhashable key, or a key pyarrow cannot look up
        return MalformedMeta()
    if not all(i in keys if isinstance(i, str) else _is_range(i) for i in index):
        return MalformedMeta()
    owners: list[str | None] = []
    for entry, position in zip(columns, positions, strict=True):
        if position == -1:  # absent or duplicate field name: the entry belongs to no field
            owners.append(None)
            continue
        field = schema.field(position)
        if "pandas_type" not in entry or _breaks_zone_pass(entry, field):
            return MalformedMeta(field.name)
        owners.append(field.name)
    return SourceMeta(tuple(columns), tuple(schema.names), frozenset(index_names), tuple(owners))


def present_fields_meta(schema: pa.Schema) -> pa.Schema:
    """`schema` carrying only the pandas descriptors of the fields it holds (rule 3c).

    A projection keeps the whole `b"pandas"` blob, and pyarrow reads every entry of it, so a
    malformed or mismatched descriptor of a field the schema no longer has breaks or changes the
    read. The reduced blob keeps present entries verbatim. The same object comes back when
    nothing is dropped, when an entry has no non-empty string `field_name` (pyarrow then resolves
    by position), or when the reduced blob would not validate."""
    blob = decode_pandas_blob(schema)
    if not isinstance(blob, dict):
        return schema
    columns, index = blob.get("columns"), blob.get("index_columns")
    if not isinstance(columns, list) or not isinstance(index, list):
        return schema
    if len(schema) == 0:  # rebuilding a zero-column table would drop its row count
        return schema
    named = (c.get("field_name") for c in columns if isinstance(c, dict))
    if not all(isinstance(c, dict) for c in columns) or not all(
        isinstance(n, str) and n for n in named
    ):
        return schema
    names = set(schema.names)
    kept_columns = [c for c in columns if c["field_name"] in names]
    kept_index = [i for i in index if not isinstance(i, str) or i in names]
    if len(kept_columns) == len(columns) and len(kept_index) == len(index):
        return schema
    reduced = {**blob, "columns": kept_columns, "index_columns": kept_index}
    if isinstance(source_meta_from(reduced, schema), MalformedMeta):
        return schema
    return schema.with_metadata(
        {**(schema.metadata or {}), b"pandas": json.dumps(reduced).encode()}
    )


def without_fields_meta(schema: pa.Schema, names: Collection[str]) -> pa.Schema:
    """`schema` whose pandas footer no longer describes the fields in `names`.

    For a field that is read as another type than the file stores: its descriptor would make
    pandas build the stored type again, and its mark as the index would take it out of the data
    columns. `_zone_key` says which field a descriptor belongs to, with or without a `field_name`.
    Every other entry stays as written. The same object comes back when nothing is dropped."""
    blob = decode_pandas_blob(schema)
    if not isinstance(blob, dict):
        return schema
    columns, index = blob.get("columns"), blob.get("index_columns")
    if not isinstance(columns, list) or not isinstance(index, list):
        return schema
    index_names = [i for i in index if isinstance(i, str)]
    n_columns = len(columns) - len(index_names)
    kept_columns = [
        c
        for position, c in enumerate(columns)
        if not (isinstance(c, dict) and "name" in c)
        or _zone_key(c, position, n_columns, index_names) not in tuple(names)
    ]
    kept_index = [i for i in index if not isinstance(i, str) or i not in names]
    if len(kept_columns) == len(columns) and len(kept_index) == len(index):
        return schema
    reduced = {**blob, "columns": kept_columns, "index_columns": kept_index}
    return schema.with_metadata(
        {**(schema.metadata or {}), b"pandas": json.dumps(reduced).encode()}
    )
