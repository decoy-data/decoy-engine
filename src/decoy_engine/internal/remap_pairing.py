"""The REMAP key-pair choke point: one function judges every parent of a child key tuple.

An orphan is minted from its raw child value and masked by the parent's strategy, so it keys
like a parent row only when the child and parent key types are a declared pair
(`internal.key_domain.REMAP_KEY_PAIRS`). `remap_key_classes` judges every parent and returns a
`RemapPairing`, the proof both REMAP mints demand as their first argument. Messages name columns
and types, never a value. `execution._fk_keys` re-exports every name here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError, name_text
from decoy_engine.internal.key_domain import remap_key_class


class _PolicyValue(Protocol):
    @property
    def value(self) -> str: ...


class RemapEdge(Protocol):
    """The edge fields REMAP judges. `relationships.RelationshipEdge` satisfies it structurally,
    so this layer never imports the layer above it."""

    @property
    def parent_table(self) -> str: ...

    @property
    def parent_columns(self) -> tuple[str, ...]: ...

    @property
    def child_table(self) -> str: ...

    @property
    def child_columns(self) -> tuple[str, ...]: ...

    @property
    def orphan_policy(self) -> _PolicyValue: ...


__all__ = [
    "RemapEdge",
    "RemapPairing",
    "remap_key_classes",
    "remap_pairing_of",
    "remap_type_holds",
]


@dataclass(frozen=True)
class RemapPairing:
    """Proof that every parent of one child key tuple was judged against the child's key types.

    Only `remap_key_classes` builds one. Both REMAP mints (`make_remap_fn`, `mint_remap_values`)
    take it as their first argument, so no orphan is minted before the pair was judged.
    """

    child_table: str
    child_columns: tuple[str, ...]
    child_types: tuple[pa.DataType, ...]


def _key_class_label(typ: pa.DataType) -> str:
    return str(typ.value_type if pa.types.is_dictionary(typ) else typ)


def _pairing_missing() -> ExecutionError:
    return ExecutionError(
        code=reasons.runtime.ORPHAN_REMAP_PARENT_MISSING,
        message="REMAP needs the source type of every parent and child key, but one is unknown.",
    )


def remap_key_classes(
    edge: RemapEdge,
    parents: Sequence[tuple[str, Sequence[pa.DataType | None]]],
    child_types: Sequence[pa.DataType | None],
) -> RemapPairing:
    """Judge EVERY parent of a child key tuple against the child's key types, or refuse.

    `edge` is the first edge of the child tuple, `parents` holds one `(parent table, key types)`
    per edge and `child_types` the child's key types. An orphan is minted from its raw child value
    and masked by the parent's strategy, so it keys like a parent row only when the two types are
    a declared pair (`REMAP_KEY_PAIRS`). One undeclared pair raises the dtype code; an unknown
    (`None`) type raises `orphan_remap_parent_missing`. Messages name columns and types, never a
    value.
    """
    if len(child_types) != len(edge.child_columns) or any(t is None for t in child_types):
        raise _pairing_missing()
    known_child = tuple(t for t in child_types if t is not None)
    for table, types in parents:
        if len(types) != len(edge.child_columns) or any(t is None for t in types):
            raise _pairing_missing()
        for index, (parent_type, child_type) in enumerate(zip(types, known_child, strict=True)):
            if parent_type is None or remap_key_class(parent_type, child_type) is not None:
                continue
            parent_col = edge.parent_columns[index] if table == edge.parent_table else "key"
            raise ExecutionError(
                code=reasons.runtime.OUT_OF_CORE_FK_KEY_DTYPE_UNSUPPORTED,
                message=(
                    f"REMAP cannot mint orphans of {name_text(edge.child_table)}."
                    f"{name_text(edge.child_columns[index])} ({_key_class_label(child_type)}) in the key of "
                    f"{name_text(table)}.{name_text(parent_col)} ({_key_class_label(parent_type)}): "
                    "the two key types are not a declared pair."
                ),
            )
    return RemapPairing(edge.child_table, edge.child_columns, known_child)


def remap_type_holds(judged: pa.DataType, real: pa.DataType) -> bool:
    """True when a column's real type keys like the type its REMAP pair was judged over."""
    return remap_key_class(judged, real) is not None


def remap_pairing_of(
    edges: Sequence[RemapEdge], schemas: Mapping[str, pa.Schema]
) -> RemapPairing | None:
    """The pairing of a REMAP child tuple from the post-cast schemas of its tables, else `None`.

    Every parent edge is judged; a table or column the schemas lack is an unknown type, a refusal.
    """
    first = edges[0]
    if first.orphan_policy.value != "remap":
        return None

    def types(table: str, columns: tuple[str, ...]) -> list[pa.DataType | None]:
        schema = schemas.get(table)
        return [
            schema.field(c).type if schema is not None and c in schema.names else None
            for c in columns
        ]

    parents = [(e.parent_table, types(e.parent_table, e.parent_columns)) for e in edges]
    return remap_key_classes(first, parents, types(first.child_table, first.child_columns))
