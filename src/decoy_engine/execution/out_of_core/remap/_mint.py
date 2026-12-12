"""REMAP minting for the out-of-core FK joiners: orphan keys in the parent column's domain.

An orphan key is normalized like the oracle's child keys and minted in the type its parent column
holds (`fk_remap_source`), then masked by the parent strategy, so it keys like the parent row that
later holds the same value.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution.out_of_core._join import _fk_key_value_roundtrip_type
from decoy_engine.internal.key_domain import KeyDomain, column_key_domain
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge

if TYPE_CHECKING:
    from decoy_engine.execution.out_of_core._relation import ParentKeyRelation


def parent_key_domains(
    relation: ParentKeyRelation, edge: RelationshipEdge
) -> tuple[KeyDomain | None, ...]:
    """The key domain of each parent key column of `edge`, from the relation's source types.

    Under REMAP an orphan is minted in its parent column's domain, so a source type the relation
    did not record is an error, not a reason to key the orphan by its own type. Other policies
    never mint, so they need no domain.
    """
    width = len(edge.parent_columns)
    types = relation.source_key_types
    if len(types) != width or any(t is None for t in types):
        if edge.orphan_policy is OrphanPolicy.REMAP:
            raise ExecutionError(
                code=reasons.runtime.ORPHAN_REMAP_PARENT_MISSING,
                message=(
                    f"REMAP needs the source type of the parent key {edge.parent_table}, "
                    "but its parent relation did not record it."
                ),
            )
        return (None,) * width
    return tuple(column_key_domain(t) for t in types if t is not None)


def remap_input_type(child_type: pa.DataType, parent: KeyDomain | None) -> pa.DataType:
    """The type an orphan key has when it reaches the parent's strategy (see `fk_remap_source`)."""
    if parent is KeyDomain.BOOL and (
        pa.types.is_boolean(child_type) or pa.types.is_integer(child_type)
    ):
        return pa.bool_()
    return _fk_key_value_roundtrip_type(child_type)


@dataclass
class RemapMintTally:
    """Rows `mint_remap_values` hashed in Python during one run, per `(child table, column)`."""

    rows: dict[tuple[str, str], int] = field(default_factory=dict)


ACTIVE_MINTS: ContextVar[RemapMintTally | None] = ContextVar("remap_mint_tally", default=None)


def bind_remap_mint_tally(tally: RemapMintTally) -> Token[RemapMintTally | None]:
    """Make `tally` the run's mint counter; hand the token back to `unbind_remap_mint_tally`."""
    return ACTIVE_MINTS.set(tally)


def unbind_remap_mint_tally(token: Token[RemapMintTally | None]) -> None:
    ACTIVE_MINTS.reset(token)


__all__ = [
    "ACTIVE_MINTS",
    "RemapMintTally",
    "bind_remap_mint_tally",
    "parent_key_domains",
    "remap_input_type",
    "unbind_remap_mint_tally",
]
