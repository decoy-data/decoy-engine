"""Key columns of a generation plan: the columns other columns read their values through.

One walk finds two kinds. `reference` columns name their target (`reference_table`,
`reference_column`). `inherit` columns read a value column of a parent row, found through the
parent key column; those edges come from `iter_generate_input_refs`, the resolver that
`relational/_inherit.py` already uses, so `via` and `column` are not parsed a second time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = ["KeyColumns", "key_column_set"]


@dataclass(frozen=True)
class KeyColumns:
    """`reference_keys`: the (table, column) targets of `reference` columns.

    `inherit_values`: for each (parent table, parent key column) an `inherit` column reads
    through, the parent value columns it reads.
    """

    reference_keys: frozenset[tuple[str, str]] = frozenset()
    inherit_values: Mapping[tuple[str, str], frozenset[str]] = field(default_factory=dict)

    @property
    def inherit_keys(self) -> frozenset[tuple[str, str]]:
        return frozenset(self.inherit_values)

    @property
    def opt_out(self) -> frozenset[tuple[str, str]]:
        """The (table, column) pairs the key opt-out reads: every key another column joins on."""
        return self.reference_keys | self.inherit_keys


def key_column_set(tables: Sequence[Mapping[str, Any]]) -> KeyColumns:
    # Here and not above: a pool draw imports this package and reads no config.
    from decoy_engine.config import generate_columns_of, iter_generate_input_refs

    reference: set[tuple[str, str]] = set()
    inherit: dict[tuple[str, str], set[str]] = {}
    for t in tables:
        for c in generate_columns_of(t):
            kind = c.get("type")
            if kind == "reference":
                reference.add((c["reference_table"], c["reference_column"]))
            elif kind == "inherit":
                for edge in iter_generate_input_refs(t, c):
                    if edge.option == "column" and edge.source_key:
                        inherit.setdefault((edge.source_table, edge.source_key), set()).add(
                            edge.source_column
                        )
    return KeyColumns(frozenset(reference), {k: frozenset(v) for k, v in sorted(inherit.items())})
