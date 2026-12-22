"""The pandas footer as the Arrow-to-pandas conversion reads it: the one place the rule lives.

Conversion first drops the descriptors of fields the table no longer holds (`present_fields_meta`),
then keeps the footer only if what is left is usable (`columns` and `index_columns` lists, every
column entry carrying `pandas_type` and `numpy_type`). A footer that fails that test is dropped
and its index names stay data columns. Every reader that must agree with the conversion (index
discovery, the exact-read selector, output assembly, memory pricing) takes `checked_meta`, so the
projection, the validity decision and the stored index names are decided once. A footer pyarrow
cannot decode (not UTF-8 JSON) is carried as `undecodable`: `checked_meta` refuses it with a fixed
value-free error, while conversion preparation takes `effective_meta` and drops it. Imports
`pyarrow`, the execution-error leaf and this package.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine._pandas_meta._source_meta import decode_pandas_footer, present_fields_meta
from decoy_engine._safe_text import SafeText


def _is_column_entry(entry: object) -> bool:
    """A `columns` member carrying the two type keys pyarrow reads from every entry."""
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("pandas_type"), str)
        and isinstance(entry.get("numpy_type"), str)
    )


@dataclass(frozen=True)
class EffectiveMeta:
    """`schema` with its projected footer, and the decoded footer when conversion keeps it.

    `blob` is None when the footer is absent, undecodable or unusable. `undecodable` is True only
    when a footer is present and pyarrow could not decode it. `index_entries` are the raw
    `index_columns` members (a name or a range descriptor) of a kept footer."""

    schema: pa.Schema
    blob: dict[str, Any] | None
    index_entries: tuple[Any, ...]
    undecodable: bool = False

    @property
    def columns(self) -> tuple[dict[str, Any], ...]:
        return tuple(self.blob["columns"]) if self.blob is not None else ()

    @property
    def index_names(self) -> tuple[str, ...]:
        """The stored index fields, in footer order, each once. A name the schema does not hold is
        not one."""
        held = set(self.schema.names)
        named = dict.fromkeys(x for x in self.index_entries if isinstance(x, str))
        return tuple(name for name in named if name in held)


def effective_meta(schema: pa.Schema) -> EffectiveMeta:
    """The footer of `schema` as conversion reads it (projection, then the validity decision).

    Tolerant: an undecodable footer comes back with `undecodable` set, never raised."""
    projected = present_fields_meta(schema)
    blob, undecodable = decode_pandas_footer(projected)
    if not isinstance(blob, dict):
        return EffectiveMeta(projected, None, (), undecodable)
    columns, index = blob.get("columns"), blob.get("index_columns")
    if not isinstance(columns, list) or not isinstance(index, list):
        return EffectiveMeta(projected, None, ())
    if not all(_is_column_entry(c) for c in columns):
        return EffectiveMeta(projected, None, ())
    return EffectiveMeta(projected, blob, tuple(index))


def _undecodable_refusal() -> ExecutionError:
    return ExecutionError(
        code=reasons.runtime.SOURCE_COLUMN_UNREPRESENTABLE,
        text=SafeText.const("The pandas metadata stored with this source cannot be decoded."),
    )


def checked_meta(schema: pa.Schema) -> EffectiveMeta:
    """`effective_meta`, refusing an undecodable footer. The one accessor of index discovery,
    output assembly and resident pricing: pyarrow's read of such a footer raises, so these must
    not accept it. The refusal is built here, outside any decode handler, so it carries no cause,
    no context and no footer byte."""
    meta = effective_meta(schema)
    if meta.undecodable:
        raise _undecodable_refusal()
    return meta
