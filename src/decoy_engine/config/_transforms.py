"""TransformOp: discriminated union of the V2 narrow transform surface.

S17-TX-NARROW (Endpoint A, locked 2026-05-30): V2 grows a narrow,
auditable transform surface that runs between source-read and the
strategy loop. Six ops: filter, sort, limit, dedupe, derive,
drop_column. These are the 80/20 of customer pipelines that the V1
graph runner's expansive transform palette covered; the remaining nine
ops (sql_run, sub_pipeline, iterate_*, if_router, flag_gate, join,
select_column, convert_file_type, and the old profile op) are retired, power-user,
or platform-owned and stay on the V1 graph runner (S22-CL-V1GRAPHRUNNER
removes that runner once its dependencies clear).

Per-op design:

- ``FilterOp``: row-predicate via pandas ``DataFrame.eval`` (the same
  expression engine V1's filter_op used; auditable, sandboxed at the
  pandas/NumPy boundary).
- ``SortOp``: stable sort by one or more columns; ``ascending`` is a
  per-column list (broadcast to a single value if one is provided).
- ``LimitOp``: head() cap; ``n`` must be non-negative.
- ``DedupeOp``: ``drop_duplicates(subset=columns)``; ``columns=None``
  dedupes on all columns.
- ``DeriveOp``: compute a new column via pandas ``DataFrame.eval``; the
  derived column must not already exist (compile-time check).
- ``DropColumnOp``: drop one or more columns by name.

Source patterns drawn from the V1 reference implementations in
``decoy_engine.graph.ops.{filter_op,sort,limit,dedupe,derive,drop_column}``
(intentionally NOT copied; the V2 shape is leaner + the union is the
audit boundary, not a per-op file).

ISO/IEC 25010 §5.2.5 (security via safe boundary): pandas eval / safe_eval
is the security boundary, not Python eval. NIST SP 800-188 §4 +
ISO/IEC 20889 (de-identification): filter + derive are recognized
transformation primitives in the standards' taxonomy.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class FilterOp(BaseModel):
    """Drop rows where the predicate is False.

    ``expression`` runs through pandas ``DataFrame.eval`` against the
    table's columns. Reference rows by their column name; arithmetic
    + comparison + logical operators are supported. Example:
    ``age >= 18 and country == 'US'``.
    """

    model_config = ConfigDict(extra="forbid")

    op: Literal["filter"]
    expression: str = Field(..., min_length=1)


class SortOp(BaseModel):
    """Sort rows by one or more columns.

    ``ascending`` is per-column; if a single bool is provided it
    applies to all ``by`` entries. Default is True for all columns.
    Sort is stable -- equal-key rows retain their input order.

    `sort` runs before masking, so the row order follows the original values.
    """

    model_config = ConfigDict(extra="forbid")

    op: Literal["sort"]
    by: list[str] = Field(..., min_length=1)
    ascending: list[bool] | bool = True


class LimitOp(BaseModel):
    """Cap the row count via ``df.head(n)``; rows after position ``n`` are dropped."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["limit"]
    n: int = Field(..., ge=0)


class DedupeOp(BaseModel):
    """Drop duplicate rows.

    ``columns=None`` -- dedupe on ALL columns (a "fully equal" row).
    ``columns=['a','b']`` -- dedupe on the named subset; the first row
    of each subset-equal group is kept.
    """

    model_config = ConfigDict(extra="forbid")

    op: Literal["dedupe"]
    columns: list[str] | None = None


class DeriveOp(BaseModel):
    """Compute a new column from an expression.

    ``column`` is the name of the new column; it must not already exist
    on the table at the point this op runs (compile-time check). The
    ``expression`` evaluates through pandas ``DataFrame.eval`` against
    the existing columns. Example: ``revenue / users`` produces a
    per-row ARPU column.

    A new column needs its own entry under `columns` when it is made from a column that Decoy
    changes or removes. Give it a rule, or `passthrough` to keep the values as made.
    """

    model_config = ConfigDict(extra="forbid")

    op: Literal["derive"]
    column: str = Field(..., min_length=1)
    expression: str = Field(..., min_length=1)


class DropColumnOp(BaseModel):
    """Drop one or more columns by name."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["drop_column"]
    columns: list[str] = Field(..., min_length=1)


TransformOp = Annotated[
    FilterOp | SortOp | LimitOp | DedupeOp | DeriveOp | DropColumnOp,
    Field(discriminator="op"),
]


_OPS_ADAPTER: TypeAdapter[list[TransformOp]] = TypeAdapter(list[TransformOp])


def parse_ops(raw: Sequence[Any]) -> list[TransformOp]:
    """Validate raw transform dicts into typed ops, the input `final_bindings` takes."""
    return _OPS_ADAPTER.validate_python(list(raw))


SOURCE_ORIGIN = "source"
DERIVED_ORIGIN = "derived"


def final_bindings(
    frame_columns: Sequence[Any], ops: Sequence[TransformOp]
) -> list[tuple[str, str]]:
    """`(name, origin)` per output column after the ordered ops.

    The one transform-lineage rule: a dropped-then-derived name is a new `derived` binding,
    never the old source column.
    """
    bindings = [(str(c), SOURCE_ORIGIN) for c in frame_columns]
    for op in ops:
        if isinstance(op, DropColumnOp):
            dropped = set(op.columns)
            bindings = [b for b in bindings if b[0] not in dropped]
        elif isinstance(op, DeriveOp):
            bindings.append((op.column, DERIVED_ORIGIN))
    return bindings


def typed_source_columns(
    table: Mapping[str, Any], frame_columns: Sequence[Any], ops: Sequence[TransformOp]
) -> frozenset[str]:
    """The source columns that the transforms read by their declared type.

    A `logical_type` belongs to the column that is left after the last op (`final_bindings`): when a
    `derive` makes a dropped name again, the declaration is that of the new column, and the source
    column is read as the source holds it, also before the drop."""
    declared = {
        c.get("name")
        for c in table.get("columns") or ()
        if isinstance(c, Mapping) and c.get("logical_type") is not None
    }
    kept = dict(final_bindings(frame_columns, ops))
    return frozenset(n for n, origin in kept.items() if origin == SOURCE_ORIGIN and n in declared)
