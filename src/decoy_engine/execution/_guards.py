"""Execution-time ingest guards (engine-v2 S13).

`reject_null_bearing_int` is the B1 backstop for the `no_profile` path. The
plan-compile check `null_bearing_int_unsupported` rejects integer + null-bearing
columns under truncate/categorical when a profile is present; under
`no_profile=True` that check lands in `checks_skipped` because dtype/null_count
are unavailable at compile time. This guard re-checks at ingest, on the
`pa.Table` sources BEFORE the `to_pandas` conversion (so the integer type is
still intact, not yet widened to float), and raises the typed error before any
adapter runs. The rejection is loud and identical regardless of route.

PO-settled 2026-05-28 (S13 spec section 1.5); consistent with the S5
float-canonicalization hard error. This rejects loudly + identically; it is not a
silent downgrade.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._field_names import duplicate_names_message
from decoy_engine._pandas_meta._columns import stored_index_fields
from decoy_engine._pandas_meta._source_meta import decode_pandas_blob
from decoy_engine.execution._chunked_input import INPUT_BUFFER_BYTES
from decoy_engine.execution._errors import (
    ExecutionError,
    declared_table_dropped,
    loader_table_undeclared,
)
from decoy_engine.execution._runner import build_work_list
from decoy_engine.execution._transforms import TransformError
from decoy_engine.io.source_dates import (
    bind_date_read,
    check_source_dates,
    check_source_schema,
    date_scan_fields,
)
from decoy_engine.plan._checks import _INT_NULL_REJECTED_STRATEGIES
from decoy_engine.plan.column_access import config_date_reads, created_columns, plan_date_reads
from decoy_engine.profile import (
    DeclarationRequest,
    PreparedDeclaredSources,
    prepare_declared_sources,
)
from decoy_engine.profile._readers import LazySource

_DATE_SCAN_ROWS = 65_536  # the lazy scan's batch size; it only bounds peak memory

if TYPE_CHECKING:
    from decoy_engine.execution._runner import WorkNode
    from decoy_engine.fileaccess import FileAccess
    from decoy_engine.plan._types import Plan
    from decoy_engine.providers_v2 import ProviderRegistry
    from decoy_engine.relationships import RelationshipGraph


def refuse_duplicate_field_names(table: str, names: Iterable[str]) -> None:
    """Refuse a source whose field names repeat, before anything looks a column up by name.

    The one implementation every entry, ingest guard and handler calls. It reads names only,
    so it cannot itself fail on the duplicate. The message carries the table (a config key)
    and a count, never the names: a header is producer-controlled text. The owner stays
    `TransformError`, the pinned owner of this reason identity.
    """
    message = duplicate_names_message(table, names)
    if message is not None:
        raise TransformError(code=reasons.runtime.DUPLICATE_SOURCE_FIELD_NAMES, message=message)


def label_field_mismatch(schema: pa.Schema) -> bool:
    """Whether the stored pandas metadata names a column something other than its field name.

    Decided from the metadata alone: no conversion runs, so no column type can make the answer
    fail open. A data column's stored `name` is the `str()` form of its pandas label, so it
    equals the field name unless the field was relabelled or two fields were swapped (an integer
    label 1 or a tuple label stored for field "1" or "('a', 'x')" agree). A stored index whose
    own name is that of a data field is refused too. Metadata that does not decode, or whose
    columns are not entries, counts as a mismatch. A schema with no pandas metadata agrees."""
    if (schema.metadata or {}).get(b"pandas") is None:
        return False
    blob = decode_pandas_blob(schema)
    columns = blob.get("columns") if isinstance(blob, dict) else None
    if not isinstance(columns, list) or not all(isinstance(entry, dict) for entry in columns):
        return True
    stored = stored_index_fields(schema)
    present = set(schema.names)
    data_fields: set[str] = set()
    index_names: list[Any] = []
    for entry in columns:
        field = entry.get("field_name")
        if not isinstance(field, str) or field not in present:
            continue
        if field in stored:
            index_names.append(entry.get("name"))
        elif entry.get("name") != field:
            return True
        else:
            data_fields.add(field)
    return any(isinstance(n, str) and n in data_fields for n in index_names)


def refuse_label_field_mismatch(table: str, schema: pa.Schema) -> None:
    """Refuse a source whose pandas labels are not its field names, before anything reads a column.

    Masking reads `df["name"]` with the plan's names and output assembly writes by field, so a
    relabelled field would be masked, read by a `when:` predicate or carried under the wrong
    column. The fix for the producer is to drop the stale pandas metadata. The message carries
    the table (a config key) and a count, never a name."""
    if label_field_mismatch(schema):
        summary = reasons.get("runtime", reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH).summary
        raise ExecutionError(
            code=reasons.runtime.OUTPUT_ASSEMBLY_COLUMNS_MISMATCH,
            message=(
                f"{summary} Table {table!r} has stored pandas labels that differ from its "
                f"{len(schema.names)} fields."
            ),
        )


def refused_per_chunk(chunks: Iterator[pa.Table], *, table: str) -> Iterator[pa.Table]:
    """Refuse each later chunk as it is pulled; installed innermost, so it runs before every
    wrapper and drift validator a chunked entry adds around the iterator."""
    for chunk in chunks:
        refuse_duplicate_field_names(table, chunk.schema.names)
        yield chunk


# Readers that cannot present a duplicate name to the engine: pandas renames a repeated CSV
# header (`a`, `a.1`) and config validation refuses repeated headerless or fixed-width names.
# A deny-list, so a descriptor format added later is checked by default.
_NO_DUPLICATE_FORMATS = frozenset({"csv", "fixed_width"})


def refuse_duplicate_run_sources(
    config: Mapping[str, Any], caller_sources: Mapping[str, Any]
) -> None:
    """`run_pipeline`'s entry check: every caller table or `LazySource` footer, then every
    declared descriptor whose reader keeps duplicates, before profiling or routing reads any
    column by name. A source whose stored pandas labels differ from its field names is refused
    here too, so no route (full-frame, sequential, unified, chunked, out-of-core) is reached with
    one. Metadata only: a footer for Parquet, nothing for a resident table."""
    for name, source in caller_sources.items():
        refuse_duplicate_field_names(name, source.schema.names)
        refuse_label_field_mismatch(name, source.schema)
    from decoy_engine.profile import build_declared_source

    for name, descriptor in (config.get("sources") or {}).items():
        if descriptor.get("format") in _NO_DUPLICATE_FORMATS:
            continue
        declared = build_declared_source(name, descriptor).schema()
        refuse_duplicate_field_names(name, declared.names)
        refuse_label_field_mismatch(name, declared)


def refuse_undeclared_loader_tables(
    table_kinds: Mapping[str, str],
    config: Mapping[str, Any],
    caller_sources: Mapping[str, Any],
    loader_schemas: Mapping[str, Any] | None,
) -> None:
    """Refuse a mask table the run could only reach through the loader and never declared.

    Profiling reads descriptors and caller tables, so such a table profiles as nothing, the plan
    holds no work for it and the adapter would echo its rows. Metadata only, before the loader runs.
    """
    declared = config.get("sources") or {}
    via_loader = loader_schemas or {}
    for name, kind in table_kinds.items():
        if kind != "mask":
            continue
        if name in via_loader and name not in declared and name not in caller_sources:
            raise loader_table_undeclared(name)


def refuse_dropped_declared_tables(
    table_kinds: Mapping[str, str], plan: Plan, supplied: Iterable[str]
) -> None:
    """Construction guard: every supplied mask table has a plan entry.

    A declared table nobody supplies is not an input of this run and stays out of scope.
    """
    planned = {name for name, _ in plan.seed_envelope.per_table}
    present = set(supplied)
    for name, kind in table_kinds.items():
        if kind == "mask" and name in present and name not in planned:
            raise declared_table_dropped(name)


def refusing_source_loader(
    loader: Callable[[str], pa.Table] | None, plan: Plan, registry: ProviderRegistry
) -> Callable[[str], pa.Table] | None:
    """A loader table is known only when it is loaded, so that call is its earliest point."""
    if loader is None:
        return None

    def load(name: str) -> pa.Table:
        table = loader(name)
        refuse_duplicate_field_names(name, table.schema.names)
        check_ingest_dates(plan, {name: table}, registry)
        return table

    return load


def null_bearing_int_candidates(
    work: Iterable[WorkNode],
    relationship_graph: RelationshipGraph,
    strategies: frozenset[str] = _INT_NULL_REJECTED_STRATEGIES,
) -> Iterator[WorkNode]:
    """Scalar nodes whose strategy is in `strategies` (default: the int+null reject set) and
    that are masked. The out-of-core code_set source guard passes `{"code_set"}` so the FK
    exemption stays in this one place.

    FK-child columns are EXEMPT: they are resolved through the relationship edge
    (not masked by the strategy), and an FK job runs via the pandas oracle on both
    substrates, so the int+null divergence cannot arise for them. Shared by every
    route's guard so the predicate cannot drift between resident and lazy sources.
    """
    for node in work:
        if node.kind != "scalar" or node.strategy not in strategies:
            continue
        if relationship_graph.parents_of(node.table, node.columns):
            continue  # FK child: resolved via the edge, not masked; no divergence
        yield node


def null_bearing_int_error(node: WorkNode) -> ExecutionError:
    """The one typed rejection every route raises for an integer column with nulls."""
    return ExecutionError(
        code=reasons.runtime.NULL_BEARING_INT_UNSUPPORTED,
        message=(
            f"Column {node.table}.{node.columns[0]} is an integer column with nulls "
            f"masked under {node.strategy!r}. Integer-with-null is not supported "
            "under truncate/categorical (the masked value is ambiguous "
            "across execution substrates); stringify or bin the column upstream."
        ),
    )


def reject_null_bearing_int(
    plan: Plan,
    sources: Mapping[str, pa.Table],
    registry: ProviderRegistry,
    relationship_graph: RelationshipGraph,
) -> None:
    """Raise ExecutionError if a truncate/categorical node masks an integer
    source column that contains a null. Substrate-agnostic: operates on the Arrow
    sources before conversion, so both adapters reject the same input identically.
    """
    work = build_work_list(plan, registry)
    for node in null_bearing_int_candidates(work, relationship_graph):
        table = sources.get(node.table)
        if table is None:
            continue
        column = node.columns[0]
        if column not in table.column_names:
            continue
        if pa.types.is_integer(table.schema.field(column).type) and (
            table.column(column).null_count > 0
        ):
            raise null_bearing_int_error(node)


def reject_gated_hash_on_integer(
    plan: Plan,
    schemas: Mapping[str, pa.Schema],
    registry: ProviderRegistry,
    relationship_graph: RelationshipGraph,
) -> None:
    """Raise if a `when:`-gated hash node masks an integer source column.

    Keyed on the Arrow schema, so it fires with or without nulls and independent of the
    profile or chunk partition. A gated hash would write string tokens into an integer
    frame column and crash late on the first chunk that happens to carry a null. A table
    absent from `schemas` is skipped; the map is by table so a same-named column of
    another type is not confused. FK children are exempt (resolved through the edge).
    """
    for node in build_work_list(plan, registry):
        gate = getattr(node.plan_slice, "when", None)
        if node.kind != "scalar" or node.strategy != "hash" or gate is None:
            continue
        schema = schemas.get(node.table)
        column = node.columns[0]
        if schema is None or column not in schema.names:
            continue
        if not pa.types.is_integer(schema.field(column).type):
            continue
        if relationship_graph.parents_of(node.table, node.columns):
            continue
        raise ExecutionError(
            code=reasons.runtime.GATED_HASH_ON_INTEGER_UNSUPPORTED,
            message=(
                f"Column {node.table}.{column} is an integer column hashed under a "
                "`when:` condition. Conditional hashing of an integer column is not "
                "supported yet; hash the whole column, or stringify it upstream."
            ),
        )


def prepare_declared_execution_sources(
    request: DeclarationRequest,
    *,
    file_access: FileAccess | None = None,
    registry: ProviderRegistry | None = None,
) -> PreparedDeclaredSources:
    """The one pre-read boundary every execution route calls instead of `prepare_declared_sources`.

    It adds the execution layer's rule for columns the config creates itself (from
    `SURFACE_DECLARATIONS`) and for the columns a date strategy reads, which `profile` cannot
    import; the second makes every schema the capability names pass the source date schema
    rules (Door 1). Execution routes build the
    capability here and nowhere else. `registry` is the one the run resolves, so a created
    column is classified as the runtime classifies it; the default registry applies when a
    route has no caller registry.
    """
    from decoy_engine.providers_v2 import get_default_registry

    registry = registry if registry is not None else get_default_registry()
    return prepare_declared_sources(
        request,
        file_access=file_access,
        created_targets=lambda entry, columns: created_columns(entry, columns, registry),
        date_reads=lambda entry: config_date_reads(entry, registry),
    )


def check_ingest_dates(
    plan: Plan, sources: Mapping[str, pa.Table | LazySource], registry: ProviderRegistry
) -> None:
    """Door 2: judge the source dates of every table by the checked-read rules, on Arrow data,
    before any pandas conversion or native kernel.

    A table is judged whole. A `LazySource` is judged on its footer, then by a column-only scan
    that reads each top-level plain date field, so no table is loaded. The key of `sources`
    names the table in a refusal."""
    for table, source in sources.items():
        read = bind_date_read(source.schema, plan_date_reads(plan, table, registry))
        if not isinstance(source, LazySource):
            check_source_dates(source, table=table, date_read=read)
            continue
        check_source_schema(source.schema, table=table, date_read=read)
        scan = date_scan_fields(source.schema, read)
        if scan:
            # The chunked route's bounded read settings: PyArrow 25 pre-buffers by default and
            # can then hold a whole file's compressed column data during this scan.
            opened = source.open_batches(
                _DATE_SCAN_ROWS,
                pre_buffer=False,
                buffer_size=INPUT_BUFFER_BYTES,
                use_threads=False,
                columns=scan,
            )
            try:
                for batch in opened.batches:
                    check_source_dates(batch, table=table, date_read=read)
            finally:
                opened.close()


def resident_ingest_admits(
    plan: Plan,
    sources: Mapping[str, pa.Table],
    registry: ProviderRegistry,
    relationship_graph: RelationshipGraph,
) -> bool:
    """Whether the resident tables pass the integer guards. The unified slice declines to the
    oracle on False, where the same guards then refuse with their typed error."""
    try:
        reject_null_bearing_int(plan, sources, registry, relationship_graph)
        reject_gated_hash_on_integer(
            plan,
            {name: tbl.schema for name, tbl in sources.items()},
            registry,
            relationship_graph,
        )
    except ExecutionError:
        return False
    return True


def run_chunk_ingest_guards(
    plan: Plan,
    sources: Mapping[str, pa.Table],
    registry: ProviderRegistry,
    relationship_graph: RelationshipGraph,
) -> None:
    """Every per-chunk ingest guard that runs on the Arrow sources before masking.

    The one place both chunked routes call: the pandas adapter at the top of
    `run`, and the native chunk loop before it masks, so an input one route
    refuses is refused by the other with the same error. A new ingest guard is
    added here and reaches both. The duplicate-name refusal runs first: the guards after
    it look fields up by name and would raise an uncoded `KeyError` on a repeated one. The
    source date check comes first of all: it judges the raw Arrow input before any guard or
    conversion touches it.
    """
    check_ingest_dates(plan, sources, registry)
    for name, tbl in sources.items():
        refuse_duplicate_field_names(name, tbl.schema.names)
        refuse_label_field_mismatch(name, tbl.schema)
    reject_null_bearing_int(plan, sources, registry, relationship_graph)
    reject_gated_hash_on_integer(
        plan, {name: tbl.schema for name, tbl in sources.items()}, registry, relationship_graph
    )


__all__ = [
    "check_ingest_dates",
    "label_field_mismatch",
    "null_bearing_int_candidates",
    "null_bearing_int_error",
    "prepare_declared_execution_sources",
    "refuse_dropped_declared_tables",
    "refuse_duplicate_field_names",
    "refuse_duplicate_run_sources",
    "refuse_label_field_mismatch",
    "refuse_undeclared_loader_tables",
    "refused_per_chunk",
    "refusing_source_loader",
    "reject_gated_hash_on_integer",
    "reject_null_bearing_int",
    "resident_ingest_admits",
    "run_chunk_ingest_guards",
]
