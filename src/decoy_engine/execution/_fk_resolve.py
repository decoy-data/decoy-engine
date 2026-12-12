"""Parent-level FK orphan-policy resolution helpers (Task 4.6 slice 5b-ii).

`resolve_fk_keys`, `gather_errored_parent_keys`, and `cascade_row_errors` used
to live in `execution/_strategies/_orphan.py`. They moved here, unchanged,
because a MASK-child column whose FK parent is a GENERATE table needs the
identical map-hit/cascade/orphan-policy precedence the pandas oracle applies
(`_pandas_adapter.py::_resolve_fk_node`) -- but the shadow coordinator that
builds a generate-parent's identity map (`execution/physical/_shadow_fk.py`)
must never import `execution._strategies` (a pandas-adapter-only package) or
pull `execution.physical` into `_strategies` the other way. Sitting at this
PARENT `execution` level, both `_pandas_adapter.py` and `execution/physical/
_shadow_fk.py` import the SAME functions -- one owner of the FK map + orphan
precedence, so the two implementations cannot drift (Codex 5b-ii plan-gate
correction #1).

`make_remap_fn` (`_strategies/_orphan.py`) stays where it is: it builds a
pandas `DataFrame` and dispatches through `StrategyContext`/`StrategyHandler`,
genuinely pandas/adapter-bound, with no shadow-side equivalent to share it
with (a generate parent's REMAP orphan is always a coded rejection on the
shadow side -- see `_shadow_fk.py`'s own remap closure). `_parent_map`
(`_pandas_adapter.py`) also stays: it owns source snapshots, parent-masking
state, and key-error exclusions the shadow side's generate-parent identity
map has no equivalent for either.

This move is behavior-preserving by construction (verbatim function bodies);
`tests/unit/execution/test_de10_fk_lossless_typing.py`'s and this module's own
pinned regression test assert `run_pipeline`'s FK output is byte-identical
before and after the extraction.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

import pandas as pd

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._row_errors import RowError
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.internal.key_domain import KeyDomain, column_key_domain
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge

if TYPE_CHECKING:
    pass

_KeyTuple = tuple[object, ...]
_NodeKey = tuple[str, tuple[str, ...]]

__all__ = [
    "cascade_row_errors",
    "gather_errored_parent_keys",
    "orphan_fk_violation_error",
    "orphan_fk_warning",
    "resolve_fk_keys",
]


def orphan_fk_violation_error(edge: RelationshipEdge, orphan_count: int) -> ExecutionError:
    """The FAIL-policy raise, built in one place for every route.

    The full-frame and sequential routes raise it from `resolve_fk_keys`; the
    out-of-core joiners raise it at their orphan precount. One producer keeps
    the code AND the message identical whichever route ran the job. Identifiers
    only: the message names tables and columns, never a key value.
    """
    return ExecutionError(
        code=reasons.runtime.ORPHAN_FK_VIOLATION,
        message=(
            f"{orphan_count} orphan row(s) in "
            f"{edge.child_table}.{edge.child_columns} reference no parent key in "
            f"{edge.parent_table}.{edge.parent_columns} (orphan_policy=fail)."
        ),
    )


def orphan_fk_warning(edge: RelationshipEdge, orphan_count: int) -> QualityWarning:
    """The WARN-policy warning, built in one place for every route.

    `detail` holds scalars only (composite column lists are comma-joined, as `column`
    is), so the evidence record accepts it.
    """
    return QualityWarning(
        code=reasons.warning.ORPHAN_FK,
        provider=edge.namespace,
        column=",".join(edge.child_columns),
        detail={
            "parent_table": edge.parent_table,
            "parent_columns": ",".join(edge.parent_columns),
            "child_table": edge.child_table,
            "child_columns": ",".join(edge.child_columns),
            "orphan_rows": orphan_count,
        },
    )


def resolve_fk_keys(
    child_keys: list[_KeyTuple | None],
    parent_map: dict[_KeyTuple, _KeyTuple],
    edge: RelationshipEdge,
    *,
    remap_fn: Callable[[list[_KeyTuple]], list[_KeyTuple]],
    errored_parent_keys: dict[_KeyTuple, str] | None = None,
    remap_sources: list[_KeyTuple | None] | None = None,
) -> tuple[list[_KeyTuple | None], list[QualityWarning], list[tuple[int, str]]]:
    """Map each child source key to its masked key, applying the orphan policy.

    `child_keys` carries one entry per child row: `None` for a null FK (preserved
    as null, never an orphan), else the row's source key tuple. Returns the masked
    key per row (None where the input was None), any aggregated warnings, and a
    cascade list of `(row_index, trigger)` for rows whose key was excluded from
    `parent_map` because its parent row was row-errored (S2 EXCLUDE-then-CASCADE).

    `errored_parent_keys` (default None, byte-parity when empty/None) maps a raw
    parent key to the trigger of the row-error that excluded it from `parent_map`.
    Precedence per row: (1) `parent_map` hit -> normal resolution (unchanged); (2)
    key in `errored_parent_keys` -> cascade, masked value is `None` (NEVER the raw
    key), recorded for the caller to emit a `RowError`; (3) otherwise -> genuine
    orphan, `orphan_policy` applies exactly as before. A cascaded key is consumed
    in branch 2 and never reaches the orphan-policy branch.

    CORRECTION (round 3): branch (1) is a "normal resolution" in the sense that
    it is neither a cascade nor an orphan; it is NOT guaranteed to be a masked
    value. A `parent_map` entry can carry a raw when-gate-unmasked value (the
    identity-map contract), so branch (1) can yield raw data. See the accepted
    when-gate limitation NOTE below and docs/relationships-memory-scaling.md.

    `remap_sources` (default None: the normalized `child_keys`) carries the same rows with the
    typed source values REMAP hands the parent's handler, so a boolean orphan key reaches a
    keyed handler as a boolean and not as the integer the join folded it to.
    """
    masked: list[_KeyTuple | None] = [None] * len(child_keys)
    orphan_positions: list[int] = []
    orphan_keys: list[_KeyTuple] = []
    cascade: list[tuple[int, str]] = []
    for i, key in enumerate(child_keys):
        if key is None:
            continue  # null FK: preserved as null
        mapped = parent_map.get(key)
        if mapped is not None:
            # NOTE (S2 remediation guide r3 section 5, accepted limitation):
            # a parent_map entry is not always a masked value. When a `when`
            # gate leaves a parent FK-key row unmasked, that row's identity
            # entry (raw -> raw) lands here too. If that same raw key value
            # also appears on a different parent row that row-errored, the
            # child resolves via THIS branch to the raw when-gate-unmasked
            # value, not a cascade. This is not a quarantine escape: the raw
            # value is already present in the parent output because the
            # user's own `when` gate deliberately left it unmasked; net-new
            # exposure is nil. Accepted and pinned (do not "fix" without a
            # product decision; see docs/relationships-memory-scaling.md).
            masked[i] = mapped
            continue
        if errored_parent_keys is not None and key in errored_parent_keys:
            # NEVER the raw key; the cascaded RowError removes/fails this row.
            # NOTE (S2 remediation guide section 4): this cascades uniformly
            # under every orphan_policy, including FAIL -- a child of a
            # quarantine-covered parent key error is quarantined (data-quality
            # disposition), not raised as an orphan_fk_violation (RI
            # disposition). If a product owner later decides FAIL must
            # hard-fail here instead, that is a one-line branch
            # (`if edge.orphan_policy is OrphanPolicy.FAIL: raise ...`); do not
            # change this without a product decision (see the guide).
            masked[i] = None
            cascade.append((i, errored_parent_keys[key]))
            continue
        orphan_positions.append(i)
        orphan_keys.append(key)

    if not orphan_positions:
        return masked, [], cascade

    policy = edge.orphan_policy
    if policy is OrphanPolicy.FAIL:
        raise orphan_fk_violation_error(edge, len(orphan_positions))

    if policy is OrphanPolicy.REMAP:
        sources = (
            orphan_keys
            if remap_sources is None
            else [typed for pos in orphan_positions if (typed := remap_sources[pos]) is not None]
        )
        remapped = remap_fn(sources)
        for pos, val in zip(orphan_positions, remapped, strict=True):
            masked[pos] = val
        return masked, [], cascade

    # PRESERVE and WARN both keep the source key unmasked.
    for pos, key in zip(orphan_positions, orphan_keys, strict=True):
        masked[pos] = key
    warnings: list[QualityWarning] = []
    if policy is OrphanPolicy.WARN:
        warnings.append(orphan_fk_warning(edge, len(orphan_positions)))
    return masked, warnings, cascade


def record_parent_key_domains(
    edge: RelationshipEdge,
    frames: Mapping[str, pd.DataFrame],
    source_snapshots: Mapping[tuple[str, str], pd.Series],
    store: dict[tuple[str, str], KeyDomain | None],
) -> None:
    """Remember the key domain of each parent column of `edge` while its source values exist.

    Read from the pre-mask snapshot when the parent column was masked, else the frame column
    (unmasked, so still the source). The sequential route evicts both once a table is done, so it
    calls this before eviction; a column already recorded is kept.
    """
    parent_frame = frames.get(edge.parent_table)
    for col in edge.parent_columns:
        key = (edge.parent_table, col)
        if key in store:
            continue
        series = source_snapshots.get(key)
        if series is None and parent_frame is not None:
            series = parent_frame[col]
        if series is not None:
            store[key] = column_key_domain(series)


def parent_key_domains(
    edge: RelationshipEdge, store: Mapping[tuple[str, str], KeyDomain | None]
) -> list[KeyDomain | None]:
    """The recorded key domain of each parent column of `edge`; `None` is a mixed column.

    Under REMAP an orphan is minted in its parent column's domain, so a parent column whose
    source type was never recorded is an error, not a reason to key the orphan by its own type.
    Other policies never mint, so they need no domain.
    """
    domains: list[KeyDomain | None] = []
    for col in edge.parent_columns:
        key = (edge.parent_table, col)
        if key not in store and edge.orphan_policy is OrphanPolicy.REMAP:
            raise ExecutionError(
                code=reasons.runtime.ORPHAN_REMAP_PARENT_MISSING,
                message=(
                    f"REMAP needs the source type of the parent column {key[0]}.{key[1]}, "
                    "but it was not read before the parent table was released."
                ),
            )
        domains.append(store.get(key))
    return domains


def gather_errored_parent_keys(
    edges: tuple[RelationshipEdge, ...],
    errored_keys_cache: dict[_NodeKey, dict[_KeyTuple, str]] | None,
) -> dict[_KeyTuple, str]:
    """S2: gather the errored parent keys for every edge a child resolves
    against, first-hit-wins (mirrors the parent-map merge order for
    multi-parent children in `_resolve_fk_node`). Extracted from
    `_pandas_adapter.py` to keep that module under the module-size cap (S2
    remediation guide section 6); returns `{}` when `errored_keys_cache` is
    None (byte-parity: `resolve_fk_keys` treats an empty dict the same as
    None via the caller's `or None`)."""
    errored_parent_keys: dict[_KeyTuple, str] = {}
    if errored_keys_cache is not None:
        for edge in edges:
            cache_key: _NodeKey = (edge.parent_table, edge.parent_columns)
            for key, trigger in errored_keys_cache.get(cache_key, {}).items():
                errored_parent_keys.setdefault(key, trigger)
    return errored_parent_keys


def cascade_row_errors(cascade: list[tuple[int, str]], column: str) -> list[RowError]:
    """S2: build one `RowError` per cascaded child row (a row whose FK key
    was excluded from `parent_map` because its parent row was row-errored).
    `column` is the attribution column (a composite FK's quarantine entry
    still carries the whole child row; the column only keys the manifest
    count). Extracted from `_pandas_adapter.py` alongside
    `gather_errored_parent_keys` (S2 remediation guide section 6)."""
    return [
        RowError(
            column=column,
            row_index=pos,
            trigger=trigger,
            reason=(
                "FK parent key was quarantined for a row error; child row "
                "cascaded to quarantine to prevent raw parent-key leak"
            ),
        )
        for pos, trigger in cascade
    ]
