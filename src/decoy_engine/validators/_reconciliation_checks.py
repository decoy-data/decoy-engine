"""reconciliation_holds: a parent aggregate reconciles with its child rows.

Pairs with the `derived_aggregate` generate strategy (dbt-style relationship/aggregation test;
money data legitimately reconciles to a cent, hence the tolerance knob). Split from
`_relationship_checks.py`, whose edge lookup and param checks it shares. Child rows that arrive
before their parent table has finished wait in per-key sums, and the comparison runs once both
sides are done. Every retained key and parent row is reserved against the key-state budget.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.validators._dates import require_columns
from decoy_engine.validators._fk_validators import (
    _child_fk_values,
    key_bytes,
)
from decoy_engine.validators._fold import (
    CappedIndices,
    FoldResult,
    KeyStateBudget,
    finding_index_cap,
    run_whole,
)
from decoy_engine.validators._params import numeric_param
from decoy_engine.validators._relationship_checks import _edge_for, _first_missing, _require_params
from decoy_engine.validators._types import RowSpan, SkippedColumn, ValidatorFinding

_OPS = frozenset({"sum", "count"})
_PARENT_ROW_BYTES = 160


class ReconciliationFold:
    """reconciliation_holds: a parent aggregate reconciles with its child rows.

    Groups child rows by the FK edge, applies `op` ("sum" default, or "count"), and compares
    the result to the parent cell with an absolute tolerance (`math.isclose`-style, default
    1e-6). Non-numeric parent or child cells are findings, not skips (a reconciliation that
    cannot be computed is itself a defect).

    The child sums and the parent rows are kept until both tables are done, then compared, so
    the verdict does not depend on which table came first. One finding per parent table;
    `failing_row_indices` are the PARENT rows whose reconciliation failed. `detail` carries the
    failing-row count and the op and tolerance, never a cell value or a delta.

    Raises:
        ValueError: Missing params, unknown `op`, or zero/multiple matching relationship edges
            (at construction); the parent table never observed (at finish).
    """

    def __init__(
        self,
        entry: dict[str, Any],
        config: dict[str, Any],
        *,
        cap: int | None,
        budget: KeyStateBudget,
    ) -> None:
        params: dict[str, Any] = entry.get("params") or {}
        _require_params(
            params,
            ["parent_table", "parent_column", "child_table", "child_column"],
            "reconciliation_holds",
        )
        self._parent_table: str = params["parent_table"]
        self._parent_column: str = params["parent_column"]
        self._child_table: str = params["child_table"]
        self._child_column: str = params["child_column"]
        self._op: str = str(params.get("op", "sum"))
        self._tolerance: float = float(
            numeric_param(
                params, "tolerance", kind=float, default=1e-6, validator="reconciliation_holds"
            )
        )
        if self._op not in _OPS:
            raise ValueError(
                f"reconciliation_holds: params.op is not a known op. Known ops: {sorted(_OPS)}."
            )
        edge = _edge_for(
            config,
            parent_table=self._parent_table,
            child_table=self._child_table,
            validator_name="reconciliation_holds",
        )
        self._parent_pk_cols: list[str] = (edge.get("parent") or {}).get("columns") or []
        child_info = next(
            c
            for c in edge.get("children") or []
            if isinstance(c, dict) and c.get("table") == self._child_table
        )
        self._child_fk_cols: list[str] = child_info.get("columns") or []
        self._budget = budget
        self._cap = cap
        # Group "count": row count. "sum": numeric sum; a non-numeric non-null cell makes the
        # whole group unreconcilable (`_bad`), which the parent-side compare turns into a finding.
        self._agg: dict[tuple[Any, ...], float] = {}
        self._bad: set[tuple[Any, ...]] = set()
        self._parent_rows: list[tuple[int, tuple[Any, ...], Any]] = []
        self._parent_seen = False
        self._parent_has_column = False
        self._child_seen = False
        self._child_has_column = False
        self._child_gap: str | None = None

    def paired_tables(self) -> frozenset[str]:
        return frozenset()

    def table_complete(self, table: str) -> None:
        return None

    def add(self, table: str, span: RowSpan) -> None:
        if table == self._parent_table:
            self._add_parent(span)
        if table == self._child_table:
            self._add_child(span)

    def _add_parent(self, span: RowSpan) -> None:
        out = span.output
        self._parent_seen = True
        require_columns(span, self._parent_table, self._parent_pk_cols)
        if self._parent_column not in out.schema.names:
            return
        self._parent_has_column = True
        pk_lists = [out.column(c).to_pylist() for c in self._parent_pk_cols]
        values = out.column(self._parent_column).to_pylist()
        self._budget.reserve(
            _PARENT_ROW_BYTES * out.num_rows,
            table=self._parent_table,
            column=self._parent_column,
        )
        for i in range(out.num_rows):
            self._parent_rows.append(
                (span.offset + i, tuple(col[i] for col in pk_lists), values[i])
            )

    def _add_child(self, span: RowSpan) -> None:
        out = span.output
        self._child_seen = True
        gap = _first_missing(out, [self._child_column, *self._child_fk_cols])
        if gap is not None:
            self._child_gap = self._child_gap or gap
            return
        self._child_has_column = True
        raw = out.column(self._child_column).to_pylist()
        for i, fk in enumerate(_child_fk_values(out, self._child_fk_cols)):
            if fk is None:
                continue
            if self._op == "count":
                self._reserve_key(fk)
                self._agg[fk] = self._agg.get(fk, 0.0) + 1.0
                continue
            val = raw[i]
            if val is None:
                continue
            try:
                numeric = float(val)
            except (TypeError, ValueError):
                self._reserve_key(fk)
                self._bad.add(fk)
                continue
            self._reserve_key(fk)
            self._agg[fk] = self._agg.get(fk, 0.0) + numeric

    def _reserve_key(self, fk: tuple[Any, ...]) -> None:
        if fk not in self._agg and fk not in self._bad:
            self._budget.reserve(
                key_bytes(fk),
                table=self._child_table,
                column=self._child_column,
            )

    def _skips(self) -> tuple[SkippedColumn, ...]:
        missing_column = reasons.warning.VALIDATOR_SKIP_MISSING_COLUMN
        skips: list[SkippedColumn] = []
        if not self._child_seen:
            skips.append(
                SkippedColumn(self._child_table, None, reasons.warning.VALIDATOR_SKIP_MISSING_TABLE)
            )
        elif not self._child_has_column:
            skips.append(
                SkippedColumn(
                    self._child_table, self._child_gap or self._child_column, missing_column
                )
            )
        if not self._parent_has_column:
            skips.append(SkippedColumn(self._parent_table, self._parent_column, missing_column))
        return tuple(skips)

    def finish(self) -> FoldResult:
        if not self._parent_seen:
            raise ValueError(
                f"reconciliation_holds: parent table {self._parent_table!r} not found in outputs."
            )
        if not (self._child_seen and self._parent_has_column and self._child_has_column):
            return FoldResult((), (), self._skips())
        failing = CappedIndices(self._cap)
        for index, key, parent_val in self._parent_rows:
            if key in self._bad:
                failing.add(index)
                continue
            try:
                parent_numeric = float(parent_val) if parent_val is not None else None
            except (TypeError, ValueError):
                parent_numeric = None
            if parent_numeric is None:
                failing.add(index)
                continue
            delta = abs(parent_numeric - self._agg.get(key, 0.0))
            if delta > self._tolerance:
                failing.add(index)
        checked = ((self._parent_table, self._parent_column),)
        if not failing.count:
            return FoldResult((), checked)
        return FoldResult(
            (
                ValidatorFinding(
                    validator="reconciliation_holds",
                    table=self._parent_table,
                    column=self._parent_column,
                    failing_row_indices=failing.indices(),
                    detail=(
                        f"{failing.count} row(s) in {self._parent_table}.{self._parent_column} "
                        f"do not reconcile with {self._child_table}.{self._child_column} "
                        f"({self._op}, tolerance={self._tolerance})"
                    ),
                    failing_row_count=failing.count,
                ),
            ),
            checked,
        )


def validate_reconciliation_holds(
    outputs: dict[str, pa.Table],
    entry: dict[str, Any],
    config: dict[str, Any],
    *,
    sources: dict[str, pa.Table] | None = None,
) -> tuple[ValidatorFinding, ...]:
    """reconciliation_holds over whole tables (see `ReconciliationFold`).

    Args:
        outputs: Read-only pipeline outputs.
        entry: Config block; requires `params.parent_table`, `parent_column`,
            `child_table`, `child_column`; optional `op` (default "sum") and
            `tolerance` (default 1e-6).
        config: Full pipeline config dict; the relationship edge is read
            from `config["relationships"]`.
        sources: Unused by this validator (registry contract, D2).

    Returns:
        Tuple of ValidatorFinding (at most one, for the parent table).

    Raises:
        ValueError: Missing params, unknown `op`, zero/multiple matching relationship edges
            for (parent_table, child_table), or the parent table absent from the outputs.
    """
    fold = ReconciliationFold(
        entry, config, cap=finding_index_cap(config), budget=KeyStateBudget(None)
    )
    return run_whole(fold, outputs).findings
