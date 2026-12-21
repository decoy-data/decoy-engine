"""Carried passthrough columns for `run_mask_chunked` (B1 revision 9).

A passthrough column is unchanged by definition, so on the engine-owned stock
adapter path `run_mask_chunked` never converts it to pandas: the profile and the
adapter see an all-null placeholder, and the output takes the source column
itself. A value the pandas round trip refuses or alters therefore comes back
exactly as the source held it, on either route and in any chunk.

A passthrough column that pandas code reads or writes goes to pandas as before (the
"read set"): a `when:` predicate evaluated by `DataFrame.eval`, a sibling reference such
as a `group_by` or `anchor`, or a column a composite generator writes. If pandas then
refuses a value in such a column,
`ExecutionError(code="chunked_passthrough_value_unrepresentable")`
names it, with the exception the public oracle raises as its cause.

The public oracle `run_mask_pipeline_chunked` and the legacy
`run_native_or_oracle_chunked` never build a `CarryPlan`.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import name_repr
from decoy_engine._field_names import repeated_names
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.plan.column_access import (
    handler_written_columns,
    has_when,
    touched_columns,
)

PASSTHROUGH_UNREPRESENTABLE_CODE = reasons.runtime.CHUNKED_PASSTHROUGH_VALUE_UNREPRESENTABLE

# Exceptions a pandas conversion raises for a value it refuses, or the coded `ExecutionError` the
# source-read choke point turns them into (`arrow_to_frame`; the diagnosis matches it by text). A built-in
# `TypeError` is eligible for the profile walk only (an unhashable nested value
# fails `nunique`); `pa.ArrowTypeError` is eligible everywhere.
_CONVERSION_ERRORS: tuple[type[BaseException], ...] = (pa.ArrowInvalid, pa.ArrowTypeError)


def _conversion_errors() -> tuple[type[BaseException], ...]:
    from pandas.errors import OutOfBoundsDatetime

    return (*_CONVERSION_ERRORS, ValueError, OverflowError, OutOfBoundsDatetime, ExecutionError)


def is_stock_adapter(adapter: Any) -> bool:
    """Carrying is enabled only for the engine-owned pandas adapter, exactly: a custom
    or subclass adapter receives the whole source table and may read any column."""
    from decoy_engine.execution._pandas_adapter import PandasExecutionAdapter

    return adapter is None or type(adapter) is PandasExecutionAdapter


def _nfkc(value: str) -> str:
    return unicodedata.normalize("NFKC", value)


def read_set(
    columns: Iterable[Mapping[str, Any]], passthrough: Iterable[str], registry: Any
) -> frozenset[str]:
    """The passthrough columns pandas code may read or write (rule R2).

    The union of every configured entry's `column_access` declaration (`when:` predicate
    names, sibling-reference fields, composite outputs; see `plan.column_access`), the entry's
    own `name` excluded. A written column counts as read: carrying it would let
    `CarryPlan.reattach` overwrite the handler's output with the source value. If any
    declaration cannot be computed, every passthrough column is read."""
    candidates = frozenset(passthrough)
    if not candidates:
        return frozenset()
    touched = touched_columns(columns, registry)
    if touched is None:
        return candidates
    return frozenset(c for c in candidates if c in touched or _nfkc(c) in touched)


@dataclass(frozen=True)
class CarryPlan:
    """Which passthrough columns of one table are carried and which pandas reads."""

    stock: bool
    carried: frozenset[str]
    read: tuple[str, ...]  # sorted; every passthrough column when `stock` is False

    def adapter_input(self, chunk: pa.Table) -> pa.Table:
        """The chunk the adapter ingests: carried columns as all-null placeholders."""
        from decoy_engine.execution._chunked_profile import profile_input

        return profile_input(chunk, self.carried)

    def reattach(self, produced: pa.Table, source: pa.Table) -> pa.Table:
        """Put the real source column back for every carried column `produced` holds."""
        for name in self.carried:
            if name in produced.column_names and name in source.column_names:
                index = produced.schema.get_field_index(name)
                produced = produced.set_column(
                    index, source.schema.field(name), source.column(name)
                )
        return produced

    def diagnose_profile(self, exc: Exception, supplied: pa.Table, *, table: str) -> None:
        """After the chunk-0 profile walk failed on `supplied`: raise the coded error when
        the first column (source order) whose one-column profile reproduces `exc` is a
        read passthrough column; otherwise return, and the caller re-raises `exc`."""
        from decoy_engine.execution._chunked_profile import walk_one_table

        if not self.stock or not isinstance(exc, (*_conversion_errors(), TypeError)):
            return
        for name in supplied.column_names:
            try:
                walk_one_table(supplied.select([name]), table_name=table)
            except Exception as again:
                if _same_failure(again, exc):
                    self._raise_if_read(name, exc, table=table, chunk_index=0)
                    return

    def diagnose_adapter(
        self,
        exc: Exception,
        chunk: pa.Table,
        *,
        table: str,
        chunk_index: int,
        fk_safe: Callable[[], Collection[str]],
    ) -> None:
        """After `adapter.run` failed on a chunk: same attribution as the profile, over the
        read passthrough columns only, each converted alone by the adapter's own call."""
        if not self.stock or not isinstance(exc, _conversion_errors()):
            return
        from decoy_engine.execution._fk_keys import to_pandas_fk_safe

        safe = set(fk_safe())
        for name in chunk.column_names:
            if name not in self.read:
                continue
            try:
                to_pandas_fk_safe(chunk.select([name]), {name} & safe, table_name=table)
            except Exception as again:
                if _same_failure(again, exc):
                    self._raise_if_read(name, exc, table=table, chunk_index=chunk_index)
                    return

    def _raise_if_read(self, name: str, exc: Exception, *, table: str, chunk_index: int) -> None:
        if name not in self.read:
            return
        # The pandas/Arrow error quotes the cell; `.column` names the column when it is approved.
        raise ExecutionError(
            code=PASSTHROUGH_UNREPRESENTABLE_CODE,
            column=name,
            message=(
                f"{name_repr(table)} chunk {chunk_index}: passthrough column {name_repr(name)} holds a value "
                "pandas cannot represent. A when: predicate or a sibling-reading strategy reads "
                "this column, so it must go through pandas; a passthrough column nothing reads "
                "is returned as the source holds it."
            ),
        ) from exc


def _same_failure(a: BaseException, b: BaseException) -> bool:
    if isinstance(a, ExecutionError) and isinstance(b, ExecutionError) and a.column is not None:
        return a.code == b.code and a.column == b.column
    return type(a) is type(b) and str(a) == str(b)


def passthrough_leaves_input() -> bool:
    """True when the registered passthrough handler declares its output is its input. The one
    place that rule is read: `passthrough_columns` and `untouched_columns` both ask it, so a
    handler that changes the column makes it touched on every route."""
    from decoy_engine.execution._strategies import output_declaration

    return output_declaration("passthrough", ()).is_input


def passthrough_columns(
    config: Mapping[str, Any], *, table: str, names: Sequence[str], registry: Any
) -> list[str]:
    """The schema rule's passthrough columns, in source order: configured passthrough
    without a `when:`, and unconfigured columns kept under the passthrough policy. A column
    some handler writes (a composite's bundle) is never one of them, whatever its entry
    says: carrying it would let the source value overwrite the generated one."""
    entries = _table_columns(config, table)
    written = handler_written_columns(entries, registry)
    if written is None:
        return []
    configured = {c["name"]: c for c in entries if isinstance(c.get("name"), str)}
    leaves_input = passthrough_leaves_input()
    return [
        n
        for n in names
        if n not in written
        and (
            n not in configured
            or (
                leaves_input
                and configured[n].get("strategy") == "passthrough"
                and not has_when(configured[n])
            )
        )
    ]


def untouched_columns(
    nodes: Iterable[Any],
    names: Sequence[str],
    registry: Any = None,
    fk_edges: Iterable[Any] = (),
    table: str | None = None,
) -> frozenset[str]:
    """The columns of a table no work node changes. The node-side twin of `passthrough_columns`
    for the full-frame and sequential adapters, which hold work nodes rather than the config.

    What a node writes comes from its resolved operation (`work_order.operations`), the one write
    authority ordering, snapshots and commits read too: a composite's canonical outputs, every
    column a joint mask lists, an FK child's key (the cascade rewrites it to follow its masked
    parent whatever its own strategy says). A passthrough node leaves its column as the source
    held it. A parent key is only read, so it is untouched when its own rule leaves it alone.
    `registry` is kept for the signature; the resolver reads the same declaration through it."""
    from decoy_engine.execution.work_order import resolve_operations
    from decoy_engine.relationships import RelationshipGraph

    edges = tuple(fk_edges)
    ops = resolve_operations(list(nodes), RelationshipGraph(edges=edges, ordering=()))
    touched: set[str] = set()
    for op in ops.values():
        if op.wildcard:  # a handler writes columns no declaration can name: nothing is untouched
            return frozenset()
        touched |= op.writes
    cascaded = {c for e in edges if e.child_table == table for c in e.child_columns}
    return frozenset(names) - touched - cascaded


def _table_columns(config: Mapping[str, Any], table: str) -> list[dict[str, Any]]:
    table_cfg = next(
        (t for t in config.get("tables") or [] if isinstance(t, dict) and t.get("name") == table),
        {},
    )
    return [c for c in table_cfg.get("columns") or [] if isinstance(c, dict)]


def carried_columns(
    config: Mapping[str, Any], *, table: str, names: Sequence[str], registry: Any
) -> frozenset[str]:
    """The columns of `table` the stock adapter never converts to pandas: the passthrough
    columns minus the read set. The planner's dtype gate and `plan_carry` both call this,
    so the auto route and the lane cannot disagree on which columns are carried."""
    if repeated_names(names):
        # Carrying addresses columns by name; with duplicates it carries nothing.
        return frozenset()
    passthrough = passthrough_columns(config, table=table, names=names, registry=registry)
    return frozenset(passthrough) - read_set(_table_columns(config, table), passthrough, registry)


def plan_carry(
    config: Mapping[str, Any], *, table: str, first_schema: pa.Schema, adapter: Any, registry: Any
) -> CarryPlan:
    """Decide the carried and read sets once, right after the first-chunk pull."""
    stock = is_stock_adapter(adapter)
    passthrough = passthrough_columns(
        config, table=table, names=first_schema.names, registry=registry
    )
    if not stock or repeated_names(first_schema.names):
        # Carrying addresses columns by name. With duplicate names it carries nothing,
        # so the profile walk raises its own duplicate-name refusal, as on the oracle.
        return CarryPlan(stock=False, carried=frozenset(), read=tuple(sorted(passthrough)))
    carried = carried_columns(config, table=table, names=first_schema.names, registry=registry)
    return CarryPlan(stock=True, carried=carried, read=tuple(sorted(set(passthrough) - carried)))


def adapter_fk_safe_columns(plan: Any, registry: Any, graph: Any, table: str) -> set[str]:
    """The columns the stock adapter ingests losslessly (the set it passes to
    `to_pandas_fk_safe`), so a diagnosis, the native `when:` mask and the Faker null mask convert a
    column exactly as the adapter did. It is `lossless_int_columns` itself, never a second union; a
    null-free `when:`-read integer is included too (a superset the adapter narrows by its data)."""
    from decoy_engine.execution._fk_keys import lossless_int_columns

    return lossless_int_columns(plan, registry, graph).for_table(table)


def frame_columns(
    config: Mapping[str, Any], table: str, names: Sequence[str], registry: Any
) -> tuple[str, ...]:
    """The columns the unified slice converts to pandas, in source order: every column a rule
    changes or reads (a node's target, a `group_by` sibling, a `when:` or `derived` read, a
    `joint_mask` `key_by`). The rest are passthrough columns nothing reads, so any Arrow type is
    fine for them and they are written from the source. It is the complement of the chunked
    lane's `carried_columns`, so both lanes agree on which columns pandas never sees; a node whose
    reads cannot be named puts every column in the frame."""
    carried = carried_columns(config, table=table, names=names, registry=registry)
    return tuple(name for name in names if name not in carried)


__all__ = [
    "PASSTHROUGH_UNREPRESENTABLE_CODE",
    "CarryPlan",
    "adapter_fk_safe_columns",
    "carried_columns",
    "frame_columns",
    "has_when",
    "is_stock_adapter",
    "passthrough_columns",
    "plan_carry",
    "read_set",
    "untouched_columns",
]
