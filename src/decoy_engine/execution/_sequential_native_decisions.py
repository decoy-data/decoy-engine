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
    ARROW_PYTHON,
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

PATH_SCALAR = "scalar"
PATH_REMAP = "fk_remap"
PATH_INHERITED = "fk_inherited"
INHERITED = "inherited"
MIXED = "mixed"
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
    # text_redact and text_mask: some call spliced a real cell in Rust. A column whose calls were
    # all idle or ran in Python reports `arrow_python`, as the chunked route does.
    spliced: bool = False

    def record_splice_call(self, *, spliced: bool) -> None:
        self.native_calls += 1
        self.spliced = self.spliced or spliced

    @property
    def native(self) -> bool:
        return self.backend == RUST_COMPANION

    def entry(self) -> dict[str, Any]:
        calls_decide = (
            self.strategy in (BUCKET_PERTURB, DATE_SHIFT, GROUP_KEY, FAKER) and self.native
        )
        ran = self.native_calls > 0 if calls_decide else self.rows > 0
        none_reason = (
            _NO_CALLS_REASON.get(self.strategy, _REASON_NO_ROWS) if self.rows else _REASON_NO_ROWS
        )
        reason = self.reason or (None if ran else none_reason)
        entry: dict[str, Any] = {
            "table": self.table,
            "column": self.column,
            "path": PATH_SCALAR,
        }
        backend = self.backend
        if self.strategy in (TEXT_REDACT, TEXT_MASK) and self.native and not self.spliced:
            backend = ARROW_PYTHON
        record_observed(entry, Observed.dispatched(backend, self.rows) if ran else None)
        if reason is not None:
            entry["reason"] = reason
        if self.strategy in (FAKER, TEXT_REDACT, TEXT_MASK):
            # The count is the completed kernel invocations: none for an empty table or a
            # deterministic batch of nulls, two for a draw that needed a redraw.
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
        entry: dict[str, Any] = {
            "table": self.table,
            "column": self.column,
            "path": PATH_REMAP,
        }
        if self.reasons:
            entry["reason"] = self.reasons[0]
        record_observed(entry, self._minted())
        return entry

    def _minted(self) -> Observed | None:
        """What the positive mint counts saw run; empty declarations claim nothing."""
        if self.native_rows and self.python_rows:
            return Observed.dispatched(MIXED, self.native_rows + self.python_rows)
        if self.native_rows:
            return Observed.dispatched(RUST_COMPANION, self.native_rows)
        return Observed.dispatched(PYTHON_SCALAR, self.python_rows)


Key = tuple[str, str]


def inherited_entry(
    table: str, column: str, parent_table: str, parent_column: str
) -> dict[str, Any]:
    """A child key keeps its edge and path. No lane observes which parent value a child row
    received, so it reports no backend (not observed)."""
    return {
        "table": table,
        "column": column,
        "path": PATH_INHERITED,
        "parent": f"{parent_table}.{parent_column}",
    }
