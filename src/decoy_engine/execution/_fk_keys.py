"""Canonical FK match keys, and the lossless FK-integer-typing contract.

The match-key helpers (`fk_key_value`, `fk_join_key*`) define equality for
relationship joins. They are deliberately separate from derive-input
canonicalization, whose output bytes are part of the seed protocol and reject
floats.

The dtype helpers below (`FK_KEY_DTYPE_UNSUPPORTED_CODE`,
`lossless_fk_int_values`, `fk_nullable_int_array`, `fk_columns_for_table`,
`to_pandas_fk_safe`) are the DE-10 lossless-typing contract: the ONE place
that decides whether an FK integer key survives a pandas round trip exactly
or the run fails closed, shared by the full-frame, sequential, and chunked
routes (all three run through `PandasExecutionAdapter`) and referenced by the
out-of-core route's existing `out_of_core_fk_key_dtype_unsupported` rejection
so every route raises the identical code for the identical shape (see module
docstring section "Root cause" in this file's git history / DE-10 report).

Root cause: pandas has no lossless way to store an integer column that
contains a null next to numpy's fixed-width integer types -- `to_pandas()`
and a raw Python-list column assignment both fall back to float64 (NaN for
the null), and float64 cannot exactly hold an integer beyond 2**53. The
out-of-core route never touches pandas for its relational data (Arrow arrays
ride through as-is; see `out_of_core/_relation.py::_cast_masked_array`), so it
does not have this failure mode by construction, and already fails closed
(`out_of_core_fk_key_dtype_unsupported`) on the one shape it truly cannot
resolve (a fractional value sharing a column with an integer beyond exact
float precision). This contract brings the pandas-backed routes to the same
standard: exact when a lossless representation exists, and the SAME typed
error when it does not.

The lossless representation is EACH integer type's OWN nullable pandas
extension dtype (`Int8`/`Int16`/`Int32`/`Int64`/`UInt8`/`UInt16`/`UInt32`/
`UInt64`), not a single blanket signed `Int64` cast. An unconditional Int64
cast (the DE-10 rework's initial cut) has two failure modes of its own: it
WIDENS a narrower key (e.g. a source `int32` auto-increment PK) to `int64` in
the output, changing the output schema for a job that never needed lossless
typing; and it cannot hold an unsigned key in `[2**63, 2**64)` (unsigned
snowflake/bigserial IDs) at all, raising an uncoded `pyarrow.lib.ArrowInvalid`
on the pandas routes while the out-of-core route raised the coded rejection
for the equivalent shape -- itself a route-dependent divergence of the exact
kind this contract exists to close. Mapping each Arrow integer type to its
own same-width, same-signedness pandas dtype preserves width (no widening)
and preserves the full unsigned range (no unsigned overflow), so this
contract now covers signed, unsigned, and narrower-than-int64 FK keys, not
"int64 only".
"""

from __future__ import annotations

import numbers
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, NoReturn

import pandas as pd
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._execution_error import full_frame_unrepresentable, name_repr, name_text
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.internal.arrow_widening import null_bearing_int_fields
from decoy_engine.internal.exact_values import (
    IntRangeError,
    NotRepresentableError,
    exact_int_array,
)
from decoy_engine.internal.fk_tokens import (  # noqa: F401  re-exported for every FK route
    NULL_FK_KEY,
    _decimal_join_token,
    fk_child_keys,
    fk_join_key,
    fk_join_key_tuple,
    fk_key_value,
)
from decoy_engine.internal.pandas_compat import (
    exact_int_types_mapper,
    table_to_pandas_exact_ints,
)
from decoy_engine.internal.remap_pairing import (
    RemapPairing,
    remap_key_classes,
    remap_pairing_of,
)

if TYPE_CHECKING:
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.plan._types import Plan
    from decoy_engine.providers_v2 import ProviderRegistry
    from decoy_engine.relationships._graph import RelationshipEdge

# The SAME stable code every route raises for "no dtype can hold this FK
# output column losslessly": originally minted by the out-of-core route
# (`out_of_core/_join.py::cast_fk_chunk` / `_append_output_batch`,
# `out_of_core/_batch_join.py`) for the one shape it cannot resolve from
# Arrow types alone. DE-10 reuses the identical string (not a new code) so a
# caller branching on `ExecutionError.code` sees one contract regardless of
# which route ran the job; the name keeps its historical `out_of_core_`
# prefix to avoid rewriting the out-of-core route's own pinned tests/docs
# (tests/parity/SEMANTIC_DIFFERENCES.md, test_out_of_core_fk_parity.py) for a
# cosmetic rename.
FK_KEY_DTYPE_UNSUPPORTED_CODE: Final = reasons.runtime.OUT_OF_CORE_FK_KEY_DTYPE_UNSUPPORTED


# pyarrow's safe cast rejects (and this module's own round-trip check treats
# as lossy) any int64 -> float64 conversion for a magnitude outside this
# range, even a value that happens to be exactly representable -- IEEE 754
# double precision has a 53-bit mantissa, so 2**53 is the largest magnitude
# every integer up to and including it can round-trip through float64 exactly.
_EXACT_FLOAT_INT_BOUND: Final = 2**53


def _is_exactly_float_representable(value: int) -> bool:
    return -_EXACT_FLOAT_INT_BOUND <= value <= _EXACT_FLOAT_INT_BOUND


# The per-Arrow-integer-type nullable dtype map lives in `internal.pandas_compat` (generation
# needs the same conversion). Kept under this name so the route's patch point stays here.
# See this module's docstring "The lossless representation..." paragraph for why it is per-type.
_exact_fk_types_mapper = exact_int_types_mapper


def lossless_fk_int_values(values: Sequence[object]) -> list[int | None] | None:
    """Classify one resolved FK output column for lossless construction.

    `values` is one column's worth of already-resolved per-row values (e.g.
    `PandasExecutionAdapter._resolve_fk_node`'s per-row masked/preserved/
    remapped key components for one child FK column) -- `None` marks a null
    slot (a null source FK, or a cascaded quarantine row).

    Classification is by each value's OWN Python type, not by folding a
    whole-valued float to its equal int (`fk_key_value` does that folding for
    JOIN-KEY equality, a different question from "what dtype can this
    OUTPUT column use without corrupting anything"). A `float` value stays in
    the float bucket here even when it is whole-valued (e.g. `1.0`), because
    it carries a REAL float dtype from its source (typically a matched FK
    parent column that is itself float-typed) -- the out-of-core route's
    matched branch (`_join.py::_append_output_batch`) preserves that same
    parent value verbatim, undoing only its own orphan branch's
    `fk_key_value` fold. Matching that split here (fold only where
    out-of-core folds) is what keeps the two routes agreeing on exactly
    which shapes are lossless vs. must reject -- folding a matched float to
    int here would make the pandas route accept a mixed float/big-int column
    the out-of-core route still rejects (see the two tests this mirrors:
    `test_large_whole_float_orphan_int_parent_matches_oracle`, parity, and
    `test_matched_float_and_int_orphan_beyond_precision_fails_closed`, both
    routes reject).

    Returns a list of `int | None` when every non-null value is a genuine
    integer (`numbers.Integral`, excluding `bool`): the caller should build
    the output column from this list via `fk_nullable_int_array` (which picks
    the narrowest of pandas' nullable `Int64`/`UInt64` extension dtypes that
    holds every value exactly) instead of a raw list assignment, so a
    null-bearing integer column never falls back to numpy's float64 (which
    cannot exactly hold an integer beyond 2**53). `Int64` round-trips to plain
    Arrow `int64` and `UInt64` to plain Arrow `uint64` on
    `pa.Table.from_pandas`, so this changes the pandas-internal dtype only,
    not the eventual Arrow/Parquet output type for an integer FK column that
    was already null-free.

    Returns `None` when the column is not a pure integer-with-null shape (it
    holds strings/bools, or mixes a genuine float with integers that are ALL
    within exactly-representable float range) -- the caller's existing
    construction already has no precision to lose for that shape and should
    proceed unchanged.

    Raises `ExecutionError(code=FK_KEY_DTYPE_UNSUPPORTED_CODE)` when the
    column mixes a float value with an integer beyond exact float64
    precision (> 2**53): no single dtype (int64 truncates the fraction;
    float64 rounds the integer) can hold both without corrupting one of
    them. This is the exact shape the out-of-core route already rejects in
    `cast_fk_chunk`/`_append_output_batch` -- see
    tests/parity/SEMANTIC_DIFFERENCES.md, "Pandas FK oracle is NOT
    authoritative for an int key past float precision" -- so this raises the
    SAME code rather than silently picking a lossy dtype.
    """
    normalized: list[int | None] = []
    saw_non_int = False
    saw_unrepresentable_int = False
    for value in values:
        # `pd.isna` (not a bare `value is None` check) catches every pandas
        # missing sentinel a resolved key component can carry here: plain
        # `None` (the common case, an unmatched/null FK), `pd.NA` (a masked
        # value read back off a nullable `Int64` parent column -- see
        # `to_pandas_fk_safe`), and float `NaN`.
        if value is None:
            normalized.append(None)
            continue
        try:
            is_null = bool(pd.isna(value))
        except (TypeError, ValueError):
            # `pd.isna` returns an array (not a scalar bool) for an
            # array-like value, and `bool()` on that raises ValueError
            # ("truth value of an array is ambiguous"). Not reachable from
            # any scalar FK key component this engine resolves today (every
            # `_resolve_fk_node` caller passes one masked/preserved/remapped
            # scalar per row), but defensive: fall through to the "not a
            # pure int" bucket below instead of crashing, matching what the
            # pre-DE-10 bare list/array assignment did for this shape.
            is_null = False
        if is_null:
            normalized.append(None)
            continue
        # bool is a numbers.Integral subtype (True == 1); kept out of the
        # int bucket deliberately, matching the out-of-core route's own
        # "bool/int64 stays in the can't-merge bucket" rule
        # (`_join.py::_concat_fk_chunks`).
        if not isinstance(value, bool) and isinstance(value, numbers.Integral):
            int_value = int(value)
            if not _is_exactly_float_representable(int_value):
                saw_unrepresentable_int = True
            normalized.append(int_value)
            continue
        saw_non_int = True
        normalized.append(None)  # placeholder; discarded below (not int-pure)
    if not saw_non_int:
        return normalized
    if saw_unrepresentable_int:
        raise ExecutionError(
            code=FK_KEY_DTYPE_UNSUPPORTED_CODE,
            message=(
                "FK output column mixes a float value with an integer key "
                "beyond exactly-representable float64 precision (> 2**53); "
                "int64 would truncate the fraction and float64 would round the "
                "integer, so neither dtype can hold both without corrupting "
                "one of them."
            ),
        )
    return None


def fk_nullable_int_array(
    values: Sequence[int | None], *, table: str | None = None, column: str | None = None
) -> pd.api.extensions.ExtensionArray:
    """Build the pandas array for one resolved FK write-back column from
    `lossless_fk_int_values`'s classified `int | None` output.

    Chooses the narrowest of pandas' nullable `Int64`/`UInt64` extension
    dtypes that can hold every value exactly: `Int64` (signed, the prior
    hardcoded choice -- unchanged for the overwhelmingly common case) unless
    a value exceeds `Int64`'s range, in which case `UInt64` is used so a
    genuine unsigned key in `[2**63, 2**64)` (e.g. a preserved orphan read
    off a source `uint64` FK column -- the same shape `to_pandas_fk_safe` now
    ingests exactly) round-trips instead of raising a raw, uncoded
    `OverflowError` building a signed `Int64` array that cannot hold it. A
    value that fits in NEITHER (below `Int64`'s minimum, or above `UInt64`'s
    maximum -- not reachable from any FK source dtype this engine supports,
    but checked so a future one fails closed instead of corrupting) raises
    `FK_KEY_DTYPE_UNSUPPORTED_CODE`, the SAME code every other genuinely
    unrepresentable FK key shape raises, rather than surfacing pandas' raw
    construction error. Every message is fixed text naming `table`.`column`
    only: a resolved key is a real (or masked) value and never reaches it.

    Deliberately does NOT attempt to reproduce a NARROWER width (int8/16/32)
    than `Int64`/`UInt64`: this is the WRITE-BACK path for a RESOLVED key
    (masked, remapped, or preserved), which may legitimately differ in value
    from the child's own source width (e.g. a `hash`-remapped orphan), so
    there is no single "original width" to reproduce here the way ingestion
    reproduces the source column's own Arrow type. That is a pure schema
    (not correctness) question tracked separately; this function's job is
    exactness and never crashing uncoded, matching `to_pandas_fk_safe`'s
    ingestion-side crash fix for the same unsigned-past-`Int64` shape.
    """
    # The range rule is `internal.exact_values.exact_int_array`, the one source of it. Its errors
    # carry a reason token and never a key, so the coded error is raised outside the handler with
    # neither cause nor context.
    reason = _FK_RANGE_REASONS["no_shared_domain"]
    try:
        return exact_int_array(values)
    except IntRangeError as exc:
        reason = _FK_RANGE_REASONS[exc.reason]
    except NotRepresentableError:
        pass
    _raise_fk_range(table, column, reason)


_FK_RANGE_REASONS: Final = {
    "above_uint64": "exceeds the UInt64 range",
    "below_int64": "is below the Int64 range",
    "no_shared_domain": "cannot share one lossless nullable UInt64 array",
}


def _raise_fk_range(table: str | None, column: str | None, reason: str) -> NoReturn:
    where = f" {name_text(table)}.{name_text(column)}" if table and column else ""
    raise ExecutionError(
        code=FK_KEY_DTYPE_UNSUPPORTED_CODE,
        message=f"FK output column{where}: a resolved key {reason}.",
    )


def fk_all_null_array(length: int, source_dtype: object) -> pd.api.extensions.ExtensionArray:
    """Build the pandas array for an all-null RESOLVED FK write-back column
    (DE-10 reland: `_pandas_adapter.py::_resolve_fk_node`).

    An all-null resolved column (every row cascaded/orphaned to null) has no
    integer value to lose precision on, so there is no correctness reason to
    force it through `fk_nullable_int_array`'s `Int64` default -- that would
    retype a null-bearing string/uint32/etc. SOURCE column to `Int64` in the
    output. `source_dtype` is the column's own pre-resolution dtype (already
    the exact per-Arrow-type nullable dtype for a `to_pandas_fk_safe`-
    protected column, e.g. `UInt32`, or pandas' own object/float64 default
    otherwise); this preserves it instead. Falls back to the `Int64` default
    only when `source_dtype` genuinely cannot hold an all-null column (a
    plain, non-nullable numpy dtype with no null representation)."""
    try:
        return pd.array([None] * length, dtype=source_dtype)
    except (TypeError, ValueError):
        return fk_nullable_int_array([None] * length)


def fk_columns_for_table(edges: Iterable[RelationshipEdge], table: str) -> set[str]:
    """Every column on `table` that is a relationship edge's parent or child
    key -- the set `to_pandas_fk_safe` must protect from float64-on-null
    widening. A table can be a parent, a child, or both (self-referential FK)."""
    cols: set[str] = set()
    for edge in edges:
        if edge.parent_table == table:
            cols.update(edge.parent_columns)
        if edge.child_table == table:
            cols.update(edge.child_columns)
    return cols


@dataclass(frozen=True)
class LosslessInts:
    """The columns that must ingest as exact nullable integers, per table.

    `exact` columns always do (FK keys, source anchors, `top_code`, `group_key` siblings, declared
    integers). `when_read` columns are the ones a `when:` predicate reads plus the columns a
    `when:`-gated write targets (secondary outputs included), so the retained rows of a gated
    write are never rounded before the guard sees them: a null-free integer
    column is already exact in NumPy, so converting it would change how a strategy may write to it
    (an integer redacted to `0.5` fails on a nullable `Int64`). Only a column that holds a null
    needs the exact dtype, and only the table in hand can say which.
    """

    exact: Mapping[str, frozenset[str]]
    when_read: Mapping[str, frozenset[str]]
    value_keyed: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def _selected(self, names: Iterable[str], source: pa.Table) -> set[str]:
        """The integer columns among `names` that hold a null in `source`."""
        schema = source.schema
        return {
            n
            for n in names
            if n in schema.names
            and pa.types.is_integer(schema.field(n).type)
            and source.column(n).null_count > 0
        }

    def for_table(self, table: str, source: pa.Table | None = None) -> set[str]:
        """The columns of `table` to pass to `to_pandas_fk_safe`. Without `source` every
        `when:`-read and value-keyed column is included (a superset: naming a non-integer
        column is harmless).

        `value_keyed` columns are the ones a deterministic Faker, an ungated hash or a composite
        keys by value. Like `when_read`, only one that holds a null needs the exact dtype.
        """
        if source is None:
            return (
                set(self.exact.get(table, ()))
                | set(self.when_read.get(table, frozenset()))
                | set(self.value_keyed.get(table, frozenset()))
            )
        cols = set(self.exact.get(table, ()))
        cols |= self._selected(self.when_read.get(table, frozenset()), source)
        return cols | self._selected(self.value_keyed.get(table, frozenset()), source)

    def keyed_only(self, table: str, source: pa.Table) -> set[str]:
        """The columns only value keying protects: they ingested as float64 before the keyed
        strategies read the source value, so non-keyed readers still see that legacy float view."""
        protected = set(self.exact.get(table, ()))
        protected |= self._selected(self.when_read.get(table, frozenset()), source)
        return self._selected(self.value_keyed.get(table, frozenset()), source) - protected


def value_read_refs(strategy: Any, options: Mapping[str, Any]) -> frozenset[str]:
    """The columns a strategy calculates with by value: what a `derived` expression reads and the
    source of a `derived_aggregate`. None for an expression that does not compile (the strategy
    refuses it later with its own error)."""
    from decoy_engine.errors import ValidationError
    from decoy_engine.expressions import column_refs, compile_expr

    if strategy == "derived_aggregate":
        return frozenset({str(options["column"])}) if options.get("column") else frozenset()
    if strategy != "derived" or not options.get("expression"):
        return frozenset()
    try:
        return column_refs(compile_expr(str(options["expression"])))
    except (ValidationError, ValueError):
        return frozenset()


def lossless_int_columns(
    plan: Plan,
    registry: ProviderRegistry,
    graph: Any,
    work: Iterable[WorkNode] | None = None,
) -> LosslessInts:
    """Every column that must ingest as an exact nullable integer, per table.

    The ONE construction of the set every Arrow-to-pandas ingestion site passes to
    `to_pandas_fk_safe`: FK parent and child keys, `date_shift`/`joint_mask` source anchors,
    `top_code` columns, `group_key` `group_by` siblings, declared integers, and the columns a
    `when:` predicate reads (see `LosslessInts` for how those are narrowed). A column that is not
    Arrow-integer-typed is left alone by the conversion, so naming a string column is harmless.
    """
    from decoy_engine.declared_casting._boundary import declared_integer_columns
    from decoy_engine.execution._exact_int_sources import keys_on_source_value
    from decoy_engine.execution._runner import (
        _nodes,
        _writer_output_columns,
        group_key_group_by_columns,
        source_anchor_columns,
        top_code_columns,
    )
    from decoy_engine.execution.sequential._when_reads import when_read_columns
    from decoy_engine.plan._types import ColumnSeed

    nodes = list(_nodes(plan, registry, work))
    exact: dict[str, set[str]] = {}
    for edge in graph.edges:
        for table in (edge.parent_table, edge.child_table):
            exact[table] = exact.get(table, set()) | fk_columns_for_table(graph.edges, table)
    for source in (
        source_anchor_columns(plan, registry, nodes),
        top_code_columns(plan, registry, nodes),
        group_key_group_by_columns(plan, registry, nodes),
        declared_integer_columns(plan),
    ):
        for table, cols in source.items():
            exact[table] = exact.get(table, set()) | set(cols)
    when_read = {t: set(c) for t, c in when_read_columns(plan).items()}
    keyed: dict[str, set[str]] = {}
    for node in nodes:
        seed = node.plan_slice
        if isinstance(seed, ColumnSeed):
            # An integer calculated with must arrive exact: float64 rounds past 2**53.
            refs = value_read_refs(seed.strategy, dict(seed.provider_config))
            exact[node.table] = exact.get(node.table, set()) | refs
        if isinstance(seed, ColumnSeed) and isinstance(seed.when, str):
            read = when_read.setdefault(node.table, set())
            read |= set(_writer_output_columns(node))
        if keys_on_source_value(node):
            keyed[node.table] = keyed.get(node.table, set()) | set(node.columns)
    return LosslessInts(
        {t: frozenset(c) for t, c in exact.items()},
        {t: frozenset(c) for t, c in when_read.items()},
        {t: frozenset(c) for t, c in keyed.items()},
    )


def lossless_int_columns_from_config(
    config: Mapping[str, Any],
    table: str,
    source: pa.Table,
    registry: ProviderRegistry | None = None,
) -> set[str]:
    """`lossless_int_columns(...).for_table(table, source)` from the validated config, for a
    caller that has no compiled plan (unified admission). It covers what that route admits:
    declared integers, `top_code` columns, `group_key` `group_by` siblings, and the columns a
    `when:` reads. Relationships are declined upstream and `date_shift` never reaches it."""
    from decoy_engine._lexeme import integer_columns_by_table
    from decoy_engine.execution._runner import top_code_exact_columns
    from decoy_engine.execution.sequential._when_reads import when_columns_of
    from decoy_engine.plan.column_access import group_by_sibling, handler_written_columns
    from decoy_engine.providers_v2 import get_default_registry

    exact: set[str] = set(integer_columns_by_table(config).get(table, ()))
    entries = next(
        (t.get("columns") or () for t in config.get("tables") or () if t.get("name") == table), ()
    )
    exact |= top_code_exact_columns(
        (table, e.get("strategy"), (e["name"],)) for e in entries if "name" in e
    ).get(table, set())
    for entry in entries:
        group_by = group_by_sibling(entry.get("provider_config"))
        if entry.get("strategy") == "group_key" and group_by is not None:
            exact.add(group_by)
    for entry in entries:
        exact |= value_read_refs(entry.get("strategy"), entry.get("provider_config") or {})
    when_read = set(when_columns_of(e.get("when") for e in entries))
    for entry in entries:
        if isinstance(entry.get("when"), str) and "name" in entry:
            written = handler_written_columns([entry], registry or get_default_registry())
            # An entry whose outputs cannot be named may write any column: guard them all.
            when_read |= set(source.column_names if written is None else written)
            when_read.add(entry["name"])
    return LosslessInts({table: frozenset(exact)}, {table: frozenset(when_read)}).for_table(
        table, source
    )


_FULL_FRAME_NOTE = (
    " The full-frame pandas route converts every column to pandas; the default native (Rust) "
    "route keeps columns in Arrow and does not hit this limit."
)


def exact_read_columns(table: pa.Table, fk_columns: Collection[str]) -> list[str]:
    """The named FK columns plus every null-bearing integer field, each once, in table order.

    The union is taken from the table in hand, so it holds when no column is named. A null-free
    integer that is not named keeps pandas' own int64 read, with no second pass over it. The
    conversion and the memory pricing of it both take this selection."""
    wanted = {col for col in fk_columns if col in table.column_names}
    wanted |= set(null_bearing_int_fields(table))
    return [name for name in table.column_names if name in wanted]


def to_pandas_fk_safe(
    table: pa.Table,
    fk_columns: Collection[str],
    *,
    table_name: str | None = None,
    widened: set[str] | None = None,
) -> pd.DataFrame:
    """Convert one Arrow table to pandas, keeping every FK-relevant integer
    column exact.

    `table.to_pandas()` widens an Arrow integer column with ANY null to numpy
    float64 (there is no lossless numpy integer-with-null representation),
    which rounds any value beyond 2**53 before a single strategy has run --
    the pandas-route ingestion half of the DE-10 finding (the write-back half
    is `lossless_fk_int_values` / `fk_nullable_int_array`, applied where a
    resolved FK column is assigned back into the frame).

    `fk_columns` (from `fk_columns_for_table`) names every column on this
    table that is a relationship edge's parent or child key. Each one that is
    Arrow-integer-typed is re-read through pyarrow's `types_mapper` hook (the
    supported way to opt a column into one of pandas' nullable integer
    extension dtypes instead of the float64-on-null default -- see the
    pyarrow `to_pandas` / "Nullable Types" documentation) using
    `_exact_fk_types_mapper`, which maps EACH Arrow integer type to its OWN
    same-width, same-signedness nullable dtype (`int32` -> `Int32`, `uint64`
    -> `UInt64`, etc.) rather than a single blanket signed `Int64`. This keeps
    a null-bearing integer column exact (including a `uint64` key in
    `[2**63, 2**64)`, which a blanket `Int64` cast cannot hold at all) AND
    preserves its original width (a narrower key, e.g. an `int32`
    auto-increment PK, no longer widens to `int64` in the output) -- each
    dtype round-trips to its OWN matching plain Arrow type on the way back
    out (`pa.Table.from_pandas`).

    Every scalar integer column that holds a null is re-read the same way,
    named or not (EXACT-PRODUCED-INTS E8): plain `to_pandas()` would make it
    float64 and round it past 2**53 before any expression reads it. A
    null-free integer column that is not named, and every non-integer column,
    keep the pyarrow default.

    A `pyarrow.lib.ArrowInvalid` or `OverflowError` from the cast itself (a
    value that genuinely does not fit even its own Arrow type's matching
    nullable dtype -- not reachable from a well-formed Arrow table, but a
    fail-closed backstop rather than an assumption) is re-raised as
    `ExecutionError(code=FK_KEY_DTYPE_UNSUPPORTED_CODE)`, the SAME code every
    other route raises for a genuinely unrepresentable FK key, instead of
    surfacing an uncoded crash unique to this route.
    """

    def unsupported(col: str) -> NoReturn:
        raise ExecutionError(
            code=FK_KEY_DTYPE_UNSUPPORTED_CODE,
            message=f"FK column {name_repr(col)} could not be ingested as a lossless nullable integer.",
        )

    return table_to_pandas_exact_ints(
        table,
        exact_read_columns(table, fk_columns),
        types_mapper=_exact_fk_types_mapper,
        on_unconvertible=unsupported,
        on_unrepresentable=full_frame_unrepresentable(table_name, _FULL_FRAME_NOTE),
        widened=widened,
    )


__all__ = [
    "FK_KEY_DTYPE_UNSUPPORTED_CODE",
    "NULL_FK_KEY",
    "LosslessInts",
    "RemapPairing",
    "exact_read_columns",
    "fk_all_null_array",
    "fk_child_keys",
    "fk_columns_for_table",
    "fk_join_key",
    "fk_join_key_tuple",
    "fk_key_value",
    "fk_nullable_int_array",
    "lossless_fk_int_values",
    "lossless_int_columns",
    "lossless_int_columns_from_config",
    "remap_key_classes",
    "remap_pairing_of",
    "to_pandas_fk_safe",
]
