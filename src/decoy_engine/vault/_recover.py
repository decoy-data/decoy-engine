"""What `unmask` reads from a vault, and when it refuses to.

A vault is keyed by (namespace, masked value) and does not say which run wrote a file. So unless
the caller states that the two belong together, a column is read only when a full-length `hash`
alone can have made every vault entry of its namespace: such a token stands for one value in
every run of the pipeline. `plan.column_access` answers that from the config.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine._arrow_types import logical_validity
from decoy_engine._execution_error import ExecutionError, name_text
from decoy_engine.internal.vault_entries import iter_vault_columns

if TYPE_CHECKING:
    from decoy_engine.plan.column_access import ValueOrigins

# What a caller can say about where a vault comes from: nothing, a statement, or proof.
_VAULT_ORIGINS = (None, "stated", "proven")
_NOT_VERIFIED = "not verified: nothing proves that this vault is from the run of these values"


class VaultOriginError(ExecutionError):
    """The call gives no `vault_origin` and holds values that need one. `columns` are the
    `(table, column)` names, never a value."""

    _FIELDS = ("columns",)

    def __init__(self, columns: tuple[tuple[str, str], ...]) -> None:
        super().__init__(code=reasons.runtime.VAULT_ORIGIN_UNPROVEN)
        self.columns = columns


@dataclass(frozen=True)
class OpenVault:
    """The entries of one loaded vault, and whether its origin is proven."""

    entries: Mapping[tuple[str, str], str]
    ambiguous: int
    proven: bool


@dataclass(frozen=True)
class Recovery:
    """One column after the lookup."""

    table: pa.Table
    status: str
    detail: str
    restored: int
    left_masked: int


def require_vault_origin_word(vault_origin: object) -> None:
    if vault_origin not in _VAULT_ORIGINS:
        raise ValueError("vault_origin must be None, 'stated' or 'proven'")


def refuse_unproven(
    config: dict[str, Any], masked_sources: Mapping[str, pa.Table], origins: ValueOrigins
) -> None:
    """Raise before anything is returned when a column with a value needs the vault's origin."""
    vaulted = iter_vault_columns(config)
    # Every writer of a namespace counts, in the file or not: an entry does not name its column.
    unsafe = {ns for table, column, ns in vaulted if not origins.of(table, column).hash_only}
    held = tuple(
        (name_text(table), name_text(column))
        for table, column, namespace in vaulted
        if namespace in unsafe and _holds_a_value(masked_sources.get(table), column)
    )
    if held:
        raise VaultOriginError(held)


def _holds_a_value(table: pa.Table | None, column: str) -> bool:
    if table is None or column not in table.schema.names:
        return False
    return pc.sum(logical_validity(table.column(column)), min_count=0).as_py() > 0


def recover_column(table: pa.Table, column: str, namespace: str, vault: OpenVault) -> Recovery:
    """Replace the vault hits in `column`. A miss keeps the masked value."""
    values = table.column(column).to_pylist()
    recovered: list[Any] = []
    hits = 0
    total = 0
    for v in values:
        if v is None:
            recovered.append(None)
            continue
        total += 1
        source = vault.entries.get((namespace, str(v)))
        if source is None:
            recovered.append(str(v))  # the restored values are text, so the column is
        else:
            recovered.append(source)
            hits += 1
    misses = total - hits
    dropped = (
        f"vault dropped {vault.ambiguous} ambiguous key(s) at write time "
        "(conflicting sources for one masked value)"
        if vault.ambiguous > 0
        else ""
    )
    if hits == 0 and total > 0:
        why = dropped or "wrong vault for this output?"
        detail = f"no masked value of this column is in the vault; {why}"
        return Recovery(table, "vault_miss", detail, 0, misses)
    parts = [] if vault.proven else [_NOT_VERIFIED]
    if misses > 0:
        parts.append(f"{misses} of {total} values not in the vault; left masked")
    if dropped:
        parts.append(dropped)
    if hits:
        idx = table.schema.get_field_index(column)
        table = table.set_column(idx, column, pa.array(recovered, type=pa.string()))
    status = "vault_reversed" if vault.proven else "vault_reversed_unverified"
    return Recovery(table, status, "; ".join(parts), hits, misses)
