"""Relationship-aware validators: parent_window_respected, reconciliation_holds
(Sprint 2 honesty pack, S4 / p5-j-validators-extended).

Both validators mirror `_fk_validators.py`'s parent-first edge-lookup pattern
(SDV HMA1 method, Patki et al., IEEE DSAA 2016; method only, no SDV code: SDV is
BUSL-1.1): find the declared `relationships:` edge linking
the two named tables, resolve child rows to their parent via the edge's FK
columns, then apply the validator's own check. No second join mechanism is
invented (trap T8); `_edge_for` below is the one lookup helper both share.

parent_window_respected pairs with the `windowed_date` generate strategy:
every child date must fall within its parent's declared window (dbt
relationship-test style, inclusive bounds).

reconciliation_holds pairs with the `derived_aggregate` strategy: a parent
aggregate cell must reconcile with its child rows under an absolute
tolerance (dbt-style relationship/aggregation test; money data legitimately
reconciles to a cent, hence the tolerance knob).

Both are folds that take the parent and child tables in either order. Child rows that arrive
before their parent table has completed wait in a pending map (parent_window_respected) or in
per-key sums (reconciliation_holds, which compares only when both sides are done). Every
retained key, pending observation and parent row is reserved against the key-state budget.
"""

from __future__ import annotations

from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._config_text import Name
from decoy_engine.validators._dates import UNITS, DateColumn, Instant, Reader, require_columns
from decoy_engine.validators._fk_validators import (
    _child_fk_values,
    _extract_relationships,
    key_bytes,
)
from decoy_engine.validators._fold import (
    CappedIndices,
    FoldResult,
    KeyStateBudget,
    finding_index_cap,
    run_whole,
)
from decoy_engine.validators._params import string_param
from decoy_engine.validators._types import RowSpan, SkippedColumn, ValidatorFinding


def _edge_for(
    config: dict[str, Any], *, parent_table: str, child_table: str, validator_name: str
) -> dict[str, Any]:
    """Return the unique relationship edge linking parent_table -> child_table.

    Raises ValueError (fail loud, D2's no-silent-skip rule) when zero or more
    than one edge matches: an ambiguous or missing edge must not silently
    produce zero findings.
    """
    matches = []
    for rel in _extract_relationships(config):
        parent_info = rel.get("parent") or {}
        if parent_info.get("table") != parent_table:
            continue
        children = rel.get("children") or []
        if not isinstance(children, list):
            continue
        if any(isinstance(c, dict) and c.get("table") == child_table for c in children):
            matches.append(rel)
    if len(matches) != 1:
        raise ValueError(
            f"{validator_name}: found {len(matches)} relationship edge(s) linking "
            f"parent {Name(parent_table).shown()} -> child {Name(child_table).shown()} "
            "(expected exactly 1). "
            "Declare exactly one relationships: entry for this pair."
        )
    return matches[0]


def _require_params(params: dict[str, Any], keys: list[str], validator_name: str) -> None:
    missing = [k for k in keys if not params.get(k)]
    if missing:
        raise ValueError(
            f"{validator_name} validator requires params {missing!r} (all are required strings)."
        )
    # Checked before any edge lookup, which formats these names into its own error.
    for key in keys:
        string_param(params, key, validator=validator_name)


# ---------------------------------------------------------------------------
# parent_window_respected
# ---------------------------------------------------------------------------

_OBSERVATION_BYTES = 200


def _first_missing(out: Any, columns: list[str]) -> str | None:
    """The first of ``columns`` the table lacks, or None when it holds them all."""
    return next((c for c in columns if c not in out.schema.names), None)


def _date_column(params: dict[str, Any], table: str, column: str, role: str) -> DateColumn:
    """The binding of one date field, from its ``<role>_format`` and ``<role>_unit`` params."""
    format_key, unit_key = f"{role}_format", f"{role}_unit"
    layout, unit = params.get(format_key), params.get(unit_key)
    if layout is not None and not (isinstance(layout, str) and layout.strip()):
        raise ValueError(f"parent_window_respected: params.{format_key} must be a strptime layout.")
    if unit is not None and unit not in UNITS:
        raise ValueError(
            f"parent_window_respected: params.{unit_key} must be one of {', '.join(UNITS)}."
        )
    return DateColumn(
        table=table,
        column=column,
        layout=layout,
        unit=unit,
        format_key=format_key,
        unit_key=unit_key,
    )


class ParentWindowFold:
    """parent_window_respected: every child date falls within its parent's window.

    Bounds are inclusive on both ends. A non-null child date that fails to parse IS a finding
    (a generated date that does not parse is itself a defect); null child dates are skipped. A
    null or unparseable parent window bound makes every child row mapped to that parent a
    finding (the window cannot be verified: fail loud, D2's no-silent-skip rule), not a skip.

    A child row waits as ``(row_index, parsed_date, raw_is_null)`` until its parent table has
    completed. The raw-null flag is kept beside the parsed date because a null cell and a
    malformed value both parse to NaT, and the verdict differs (skip against fail). Every
    observation is kept, so two children of one parent cannot overwrite each other.

    Raises:
        ValueError: Missing params, or zero/multiple matching relationship edges (at
            construction); the parent table never observed (at finish).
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
            [
                "child_table",
                "child_column",
                "parent_table",
                "window_start_column",
                "window_end_column",
            ],
            "parent_window_respected",
        )
        self._child_table: str = params["child_table"]
        self._child_column: str = params["child_column"]
        self._parent_table: str = params["parent_table"]
        self._start_col: str = params["window_start_column"]
        self._end_col: str = params["window_end_column"]
        edge = _edge_for(
            config,
            parent_table=self._parent_table,
            child_table=self._child_table,
            validator_name="parent_window_respected",
        )
        self._parent_cols: list[str] = (edge.get("parent") or {}).get("columns") or []
        child_info = next(
            c
            for c in edge.get("children") or []
            if isinstance(c, dict) and c.get("table") == self._child_table
        )
        self._child_fk_cols: list[str] = child_info.get("columns") or []
        self._budget = budget
        self._failing = CappedIndices(cap)
        self._starts = _date_column(params, self._parent_table, self._start_col, "window_start")
        self._ends = _date_column(params, self._parent_table, self._end_col, "window_end")
        self._children = _date_column(params, self._child_table, self._child_column, "child")
        self._windows: dict[tuple[Any, ...], tuple[Instant | None, Instant | None]] = {}
        # key -> (row_index, exact epoch nanoseconds or None, raw cell was null), in arrival order.
        self._pending: dict[tuple[Any, ...], list[tuple[int, Instant | None, bool]]] = {}
        self._parent_seen = False
        self._parent_complete = False
        self._child_seen = False
        self._child_checked = False
        self._child_gap: str | None = None

    def paired_tables(self) -> frozenset[str]:
        return frozenset()

    def add(self, table: str, span: RowSpan) -> None:
        # Every role this schema supplies binds first, so an undeclared field is refused before
        # any key is read, any bound converted or any state reserved (one table can be both).
        window_readers = self._bind_parent(span) if table == self._parent_table else None
        child_reader = self._bind_child(span) if table == self._child_table else None
        if window_readers is not None:
            self._add_parent(span, *window_readers)
        if table == self._child_table:
            self._add_child(span, child_reader)

    def _bind_parent(self, span: RowSpan) -> tuple[Reader, Reader]:
        self._parent_seen = True
        require_columns(
            span, self._parent_table, [*self._parent_cols, self._start_col, self._end_col]
        )
        schema = span.output.schema
        return (
            self._starts.bind(schema.field(self._start_col).type),
            self._ends.bind(schema.field(self._end_col).type),
        )

    def _bind_child(self, span: RowSpan) -> Reader | None:
        """Bind the child date whenever its column exists, so a missing foreign key column can
        never hide an undeclared date. The reader is returned only when the child can be checked."""
        self._child_seen = True
        gap = _first_missing(span.output, [self._child_column, *self._child_fk_cols])
        if gap is not None:
            self._child_gap = self._child_gap or gap
        if self._child_column not in span.output.schema.names:
            return None
        reader = self._children.bind(span.output.schema.field(self._child_column).type)
        return reader if gap is None else None

    def _add_parent(self, span: RowSpan, read_start: Reader, read_end: Reader) -> None:
        out = span.output
        pk_lists = [out.column(c).to_pylist() for c in self._parent_cols]
        starts = read_start(out.column(self._start_col)).instants
        ends = read_end(out.column(self._end_col)).instants
        for i in range(out.num_rows):
            key = tuple(col[i] for col in pk_lists)
            if any(v is None for v in key):
                continue
            if key not in self._windows:
                self._budget.reserve(
                    key_bytes(key) + _OBSERVATION_BYTES,
                    table=self._parent_table,
                    column=None,
                )
            self._windows[key] = (starts[i], ends[i])

    def _add_child(self, span: RowSpan, read_child: Reader | None) -> None:
        if read_child is None:
            return
        out = span.output
        self._child_checked = True
        dates, raw_null = read_child(out.column(self._child_column))
        for i, fk in enumerate(_child_fk_values(out, self._child_fk_cols)):
            if fk is None:
                continue  # null FK: not this validator's concern (see no_orphan_children)
            observation = (span.offset + i, dates[i], raw_null[i])
            if self._parent_complete:
                self._judge(observation, self._windows.get(fk))
                continue
            waiting = self._pending.get(fk)
            if waiting is None:
                self._budget.reserve(
                    key_bytes(fk),
                    table=self._child_table,
                    column=self._child_column,
                )
                waiting = self._pending[fk] = []
            self._budget.reserve(
                _OBSERVATION_BYTES, table=self._child_table, column=self._child_column
            )
            waiting.append(observation)

    def _judge(
        self,
        observation: tuple[int, Instant | None, bool],
        window: tuple[Instant | None, Instant | None] | None,
    ) -> None:
        index, date, raw_is_null = observation
        if raw_is_null:
            return  # null child date: skipped, not a violation
        if date is None:
            self._failing.add(index)  # non-null child date that fails to parse: a defect
            return
        if window is None:
            return  # FK does not resolve to a parent row: fk_intact's concern, not this one
        start, end = window
        if start is None or end is None:
            self._failing.add(index)  # window cannot be verified: fail loud, not skip
            return
        if not (start <= date <= end):
            self._failing.add(index)

    def table_complete(self, table: str) -> None:
        if table != self._parent_table or self._parent_complete:
            return
        self._parent_complete = True
        for fk, waiting in self._pending.items():
            window = self._windows.get(fk)
            for observation in waiting:
                self._judge(observation, window)
            self._budget.release(key_bytes(fk) + _OBSERVATION_BYTES * len(waiting))
        self._pending.clear()

    def finish(self) -> FoldResult:
        if not self._parent_seen:
            raise ValueError(
                f"parent_window_respected: parent table {self._parent_table!r} not found in "
                "outputs."
            )
        self.table_complete(self._parent_table)
        if not self._child_checked:
            code = (
                reasons.warning.VALIDATOR_SKIP_MISSING_COLUMN
                if self._child_seen
                else reasons.warning.VALIDATOR_SKIP_MISSING_TABLE
            )
            column = (self._child_gap or self._child_column) if self._child_seen else None
            return FoldResult((), (), (SkippedColumn(self._child_table, column, code),))
        checked = ((self._child_table, self._child_column),)
        count = self._failing.count
        if not count:
            return FoldResult((), checked)
        return FoldResult(
            (
                ValidatorFinding(
                    validator="parent_window_respected",
                    table=self._child_table,
                    column=self._child_column,
                    failing_row_indices=self._failing.indices(),
                    detail=(
                        f"{count} row(s) in {self._child_table}.{self._child_column} fall "
                        f"outside the parent {self._parent_table!r} window "
                        f"({self._start_col}..{self._end_col}), fail to parse, or map to an "
                        "unverifiable (null/unparseable) parent window"
                    ),
                    failing_row_count=count,
                ),
            ),
            checked,
        )


def validate_parent_window_respected(
    outputs: dict[str, pa.Table],
    entry: dict[str, Any],
    config: dict[str, Any],
    *,
    sources: dict[str, pa.Table] | None = None,
) -> tuple[ValidatorFinding, ...]:
    """parent_window_respected over whole tables (see `ParentWindowFold`).

    Args:
        outputs: Read-only pipeline outputs.
        entry: Config block; requires `params.child_table`, `child_column`,
            `parent_table`, `window_start_column`, `window_end_column`.
        config: Full pipeline config dict; the relationship edge is read
            from `config["relationships"]`.
        sources: Unused by this validator (registry contract, D2).

    Returns:
        Tuple of ValidatorFinding (at most one, for the child table).

    Raises:
        ValueError: Missing params, zero/multiple matching relationship edges for
            (parent_table, child_table), or the parent table absent from the outputs.
    """
    fold = ParentWindowFold(
        entry, config, cap=finding_index_cap(config), budget=KeyStateBudget(None)
    )
    return run_whole(fold, outputs).findings
