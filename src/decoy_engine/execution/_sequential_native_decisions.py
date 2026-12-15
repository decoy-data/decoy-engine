"""Decision and evidence value types for the SEQ-native seam.

`ColumnDecision` and `RemapRecord` record which backend a column or REMAP edge took and render
the disposition entries; they hold no kernel or pandas logic. They live apart from
`_sequential_native.py` so that module stays under its size goal and the types can be imported
without the orchestration class.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

from decoy_engine import reasons as reason_codes
from decoy_engine.execution._operator_registry import (
    PYTHON_SCALAR,
    RUST_COMPANION,
    Observed,
    record_observed,
)
from decoy_engine.execution._sequential_native_ops import (
    BUCKET_PERTURB,
    DATE_SHIFT,
    FAKER,
    GROUP_KEY,
    HASH,
    TEXT_MASK,
    TEXT_REDACT,
)
from decoy_engine.execution.native import executed_backend

PATH_SCALAR = "scalar"
PATH_REMAP = "fk_remap"
PATH_INHERITED = "fk_inherited"
INHERITED = "inherited"
MIXED = "mixed"
_NO_KERNEL_RAN = "none"
_REASON_NO_ROWS = reason_codes.route.NO_ROWS_HASHED
_NO_CALLS_REASON = {
    BUCKET_PERTURB: reason_codes.route.NO_NATIVE_BUCKET_CALLS,
    DATE_SHIFT: reason_codes.route.NO_NATIVE_DATE_SHIFT_CALLS,
}


@dataclass
class ColumnDecision:
    """The backend one native-capable column takes for the whole run, and how many rows it ran.

    `pinned_type` is the Arrow type of the source column, read once at table prep."""

    table: str
    column: str
    backend: str
    reason: str | None
    pinned_type: pa.DataType
    rows: int = 0
    strategy: str = HASH
    # bucket_perturb, date_shift and group_key: evidence comes from the compiled calls the kernel reported,
    # so a column that parsed nothing never claims a kernel ran; `counts_preserved` is set once
    # the native path has recorded its sentinel count.
    native_calls: int = 0
    counts_preserved: bool = False
    preserved_rows: int = 0
    # text_redact and text_mask: some call spliced a real cell in Rust. A column that only ran idle calls
    # reports `arrow_python`, as the chunked and out-of-core routes do.
    spliced: bool = False

    def record_splice_call(self, *, spliced: bool) -> None:
        self.native_calls += 1
        self.spliced = self.spliced or spliced

    @property
    def native(self) -> bool:
        return self.backend == RUST_COMPANION

    def _observed(self, ran: bool, backend: str) -> Observed | None:
        """A native column reports the step's own backend. A Python-branch column reports the
        rows it minted, except a Faker one: its fallback draws through the pool sampler, which
        may select with the compiled kernel, so it stays unobserved."""
        if not ran:
            return Observed.idle(_NO_KERNEL_RAN)
        if self.native:
            return Observed.step(backend)
        return None if self.strategy == FAKER else Observed.minted(backend, self.rows)

    def entry(self) -> dict[str, Any]:
        calls_decide = self.strategy in (BUCKET_PERTURB, DATE_SHIFT, GROUP_KEY) and self.native
        ran = self.native_calls > 0 if calls_decide else self.rows > 0
        none_reason = (
            _NO_CALLS_REASON.get(self.strategy, _REASON_NO_ROWS) if self.rows else _REASON_NO_ROWS
        )
        reason = self.reason or (None if ran else none_reason)
        backend = self.backend
        if self.strategy in (TEXT_REDACT, TEXT_MASK) and self.native:
            backend = executed_backend(backend, kernel_idle=not self.spliced)
        entry: dict[str, Any] = {
            "table": self.table,
            "column": self.column,
            "path": PATH_SCALAR,
        }
        record_observed(entry, self._observed(ran, backend))
        if reason is not None:
            entry["reason"] = reason
        if self.strategy in (FAKER, TEXT_REDACT, TEXT_MASK):
            # The numeric count is the evidence that distinguishes an empty table (no call)
            # from an all-null one (one call), which `executed_backend` alone cannot.
            entry["native_calls"] = self.native_calls
        if self.counts_preserved:
            entry["preserved_rows"] = self.preserved_rows
        return entry


@dataclass
class RemapRecord:
    """Orphan rows minted by re-running one parent column's key strategy, by backend."""

    table: str
    column: str
    native_rows: int = 0
    python_rows: int = 0
    reasons: list[str] = field(default_factory=list)
    strategy: str = HASH

    def entry(self) -> dict[str, Any]:
        if self.native_rows and self.python_rows:
            backend = MIXED
        elif self.native_rows:
            backend = RUST_COMPANION
        else:
            backend = PYTHON_SCALAR
        entry: dict[str, Any] = {
            "table": self.table,
            "column": self.column,
            "path": PATH_REMAP,
        }
        record_observed(entry, Observed.minted(backend, self.native_rows + self.python_rows))
        if self.reasons:
            entry["reason"] = self.reasons[0]
        return entry


Key = tuple[str, str]


def ran_backend(decisions: dict[Key, ColumnDecision], inherited: list[Any], key: Key) -> str | None:
    """The real backend a key column's completed decision reported, following inherited children
    up to their parent; `None` when nothing ran."""
    decision = decisions.get(key)
    if decision is not None:
        backend = decision.entry().get("executed_backend")
        return None if backend in (None, "none") else backend
    edge = next((i for i in inherited if (i[1], i[2]) == key), None)
    return edge and ran_backend(decisions, inherited, (edge[3], edge[4]))


def inherited_entry(
    decisions: dict[Key, ColumnDecision],
    inherited: list[Any],
    table: str,
    column: str,
    parent_table: str,
    parent_column: str,
) -> dict[str, Any]:
    """A child key keeps its edge and path; it claims the inherited backend only when the
    parent's completed decision ran a real backend."""
    key = (parent_table, parent_column)
    parent, ran = decisions.get(key), ran_backend(decisions, inherited, key)
    entry = {
        "table": table,
        "column": column,
        "path": PATH_INHERITED,
        "parent": f"{parent_table}.{parent_column}",
        "parent_backend": parent.entry().get("executed_backend")
        if parent
        else INHERITED
        if ran
        else None,
    }
    record_observed(entry, Observed.parent(INHERITED) if ran else None)
    return entry
