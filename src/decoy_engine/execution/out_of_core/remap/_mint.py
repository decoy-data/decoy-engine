"""REMAP minting for the out-of-core FK joiners: an orphan key is masked from its raw child value.

The key types of every parent are a declared pair (`REMAP_KEY_PAIRS`; `remap_key_classes` judges
them and hands back the `RemapPairing` every mint demands), so the raw child value already is a parent value. It is masked by the
parent strategy and keys like the parent row that later holds the same value.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import name_text
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._fk_keys import (
    NULL_FK_KEY,
    RemapPairing,
    fk_key_value,
    remap_key_classes,
)
from decoy_engine.execution.out_of_core._join import _python_roundtrip_type, fk_output_array
from decoy_engine.execution.out_of_core._mask import mask_column
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge

if TYPE_CHECKING:
    from collections.abc import Sequence

    from decoy_engine.execution.out_of_core._relation import ParentKeyRelation
    from decoy_engine.plan._types import ColumnSeed


def relation_pairing(
    relation: ParentKeyRelation,
    edge: RelationshipEdge,
    child_key_types: Sequence[pa.DataType],
) -> RemapPairing | None:
    """The key pairing of a REMAP `edge`, judged over EVERY parent merged into `relation`.

    A source type the relation did not record is a refusal: the pair cannot be judged, and an
    orphan must not be keyed by its own type. Other policies never mint and need no pairing.
    """
    if edge.orphan_policy is not OrphanPolicy.REMAP:
        return None
    members = relation.member_key_types or ((edge.parent_table, relation.source_key_types),)
    return remap_key_classes(edge, members, list(child_key_types))


def remap_input_type(child_type: pa.DataType) -> pa.DataType:
    """The type an orphan key has when it reaches the parent's strategy: its own round-trip type."""
    return _python_roundtrip_type(child_type)


def mint_remap_values(
    pairing: RemapPairing,
    keys: Sequence[pa.Array],
    seeds: Sequence[ColumnSeed],
    job_seed: bytes,
    *,
    child_table: str,
    child_columns: Sequence[str],
) -> tuple[pa.Array, ...]:
    """REMAP values for one batch of raw child keys, shared by every joiner.

    Each raw key is masked by its parent strategy at its own round-trip type
    (`remap_input_type`). A tz-naive timestamp key is built at its own unit by the seam,
    separate from the output type.
    """
    try:
        _check_keys_match(pairing, keys)
        remapped = []
        for column, seed in zip(keys, seeds, strict=True):
            values = [None if fk_key_value(v) is NULL_FK_KEY else v for v in column.to_pylist()]
            strategy_input = fk_output_array(values, remap_input_type(column.type))
            remapped.append(mask_column(strategy_input, seed, job_seed))
        # The one place every joiner hashes child keys in Python; the run's disposition reads it.
        # Counted per child column, so each REMAP entry carries its own rows.
        tally = ACTIVE_MINTS.get()
        if tally is not None:
            for name, column in zip(child_columns, keys, strict=True):
                target = (child_table, name)
                tally.rows[target] = tally.rows.get(target, 0) + len(column)
        return tuple(remapped)
    except BaseException:
        del job_seed
        raise


def _check_keys_match(pairing: RemapPairing, keys: Sequence[pa.Array]) -> None:
    """The keys minted are the child keys that were judged: same count, same value types."""

    def value_type(typ: pa.DataType) -> pa.DataType:
        return typ.value_type if pa.types.is_dictionary(typ) else typ

    if len(keys) != len(pairing.child_types) or any(
        value_type(key.type) != value_type(judged)
        for key, judged in zip(keys, pairing.child_types, strict=True)
    ):
        raise ExecutionError(
            code=reasons.runtime.OUT_OF_CORE_FK_KEY_DTYPE_UNSUPPORTED,
            message=(
                f"REMAP keys of {name_text(pairing.child_table)} are not the key types its pair was judged "
                "over."
            ),
        )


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
