"""What `unmask` reads from a vault, and when it refuses to.

A vault is keyed by (namespace, masked value) and does not say which run wrote a file. So unless
the caller states that the two belong together, a column is read only when a full-length `hash`
alone can have made every vault entry of its namespace: such a token stands for one value in
every run of the pipeline. `plan.column_access` answers that from the config. That is the config
of today, which may not be the one that made the file, so each value is also hashed again and
comes back only when the result is the cell.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import valid_cells
from decoy_engine._execution_error import ExecutionError, name_text
from decoy_engine._opaque import OpaqueBox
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
    """The entries of one loaded vault, and what the caller says about its origin. `check_key` is
    the key of the mask run's `hash`, held only when the caller says nothing. `hash_values` is
    that run's hash kernel, handed in because the vault does not import the kernels."""

    entries: Mapping[tuple[str, str], str]
    ambiguous: int
    proven: bool
    hash_values: Callable[..., pa.Array]
    check_key: OpaqueBox | None = None

    @classmethod
    def for_origin(
        cls,
        entries: Mapping[tuple[str, str], str],
        ambiguous: int,
        vault_origin: str | None,
        mask_key: OpaqueBox,
        hash_values: Callable[..., pa.Array],
    ) -> OpenVault:
        check_key = mask_key if vault_origin is None else None
        return cls(entries, ambiguous, vault_origin == "proven", hash_values, check_key)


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
    return valid_cells(table.column(column)) > 0


def _as_text(source: str) -> Iterator[object]:
    yield source


def _as_its_type(source: str) -> Iterator[object]:
    """The other values a vault text can have been written from. A vault holds text, and a hash
    reads a bool, a whole number and a timestamp by their type. A reading that cannot be
    converted is left out."""
    if source in ("True", "False"):
        yield source == "True"
    try:
        number = int(source)
    except ValueError:
        pass
    else:
        if str(number) == source:
            yield number
        return
    try:
        moment = datetime.fromisoformat(source)
        if moment.tzinfo is None or str(moment) != source:
            return
        moment.astimezone(timezone.utc)  # the hash reads UTC, which the calendar may not hold
    except (ValueError, OverflowError):
        return
    yield moment


def _not_the_hash(
    found: Collection[tuple[str, str]],
    namespaces: Collection[str],
    key: OpaqueBox,
    hash_values: Callable[..., pa.Array],
) -> set[str]:
    """The tokens of `found` `(token, source)` pairs whose source does not hash to them."""
    proven: set[str] = set()
    # The text first: most sources are hashed as their text, and need no other reading.
    for readings in (_as_text, _as_its_type):
        waiting = [
            (t, value) for t, source in found if t not in proven for value in readings(source)
        ]
        for namespace in namespaces:
            hashed = hash_values(
                [value for _, value in waiting], seed=key.item(0), namespace=namespace
            )
            made = zip(waiting, hashed.to_pylist(), strict=True)
            proven |= {token for (token, _), digest in made if token == digest}
    return {token for token, _ in found} - proven


def recover_column(
    table: pa.Table,
    column: str,
    namespace: str,
    vault: OpenVault,
    hash_namespaces: Collection[str] = (),
) -> Recovery:
    """Replace the vault hits in `column`. A miss keeps the masked value, and so does a hit that
    is not the hash of its source when the vault's origin is not known. `hash_namespaces` are
    those of the `hash` rules that wrote the column, which a child key takes from its parent."""
    values = table.column(column).to_pylist()
    refused: set[str] = set()
    if vault.check_key is not None:
        found = {
            (str(v), source)
            for v in values
            if v is not None and (source := vault.entries.get((namespace, str(v)))) is not None
        }
        refused = _not_the_hash(found, hash_namespaces, vault.check_key, vault.hash_values)
    recovered: list[Any] = []
    hits = 0
    total = 0
    unhashed = 0
    for v in values:
        if v is None:
            recovered.append(None)
            continue
        total += 1
        source = vault.entries.get((namespace, str(v)))
        if source is not None and str(v) in refused:
            unhashed += 1
            source = None
        if source is None:
            recovered.append(str(v))  # the restored values are text, so the column is
        else:
            recovered.append(source)
            hits += 1
    misses = total - hits
    dropped = (
        f"vault dropped {vault.ambiguous} ambiguous key(s) at write time "
        "(more than one source for one masked value, or none)"
        if vault.ambiguous > 0 and misses > 0
        else ""
    )
    mismatch = (
        f"{unhashed} of {total} values have a vault entry that does not hash to them; left masked"
        if unhashed
        else ""
    )
    if hits == 0 and total > 0:
        why = dropped or "wrong vault for this output?"
        detail = mismatch or f"no masked value of this column is in the vault; {why}"
        return Recovery(table, "vault_miss", detail, 0, misses)
    parts = [] if vault.proven else [_NOT_VERIFIED]
    if mismatch:
        parts.append(mismatch)
    if misses > unhashed:
        parts.append(f"{misses - unhashed} of {total} values not in the vault; left masked")
    if dropped:
        parts.append(dropped)
    if hits:
        idx = table.schema.get_field_index(column)
        table = table.set_column(idx, column, pa.array(recovered, type=pa.string()))
    status = "vault_reversed" if vault.proven else "vault_reversed_unverified"
    return Recovery(table, status, "; ".join(parts), hits, misses)
