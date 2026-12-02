"""Task 4.5 D3 (hardened, post-Codex-determination): the unified-slice
admission predicate, split out of `_unified_slice.py` to hold the ~600-LOC
orchestration cap (CLAUDE.md "Engineering best practices"; the same reason
`_pipeline_routing.py` / `_pipeline_routing_signals.py` are split).

Root cause of every prior finding here (exotic dtypes, dup names, metadata,
namespace): the legacy pandas route and the native/shadow-coordinator route
do not commute (Arrow<->pandas is lossy, dtype/index/metadata-dependent), and
a physical binding's own `input_schema` type is resolved from the PROFILE's
COARSE dtype label -- object/string/category all collapse to `pa.string()`
(`_shadow_bindings.py:98`, `native/_requirements.py:47-80`) -- never from the
real resident Arrow type. Treating profile-derived agreement as proof the
two pipelines are equivalent is the mistake; this module instead proves the
ACTUAL RESIDENT table, checked directly, belongs to one finite, reviewed
equivalence domain, for EVERY admitted node, not a blocklist of previously-
discovered edges.

Two stages, matching the plan:

- `cheap_admission`: everything decidable from `config` / the already-
  resolved routing facts / the resident source's own schema and data, with
  zero `execution.physical` import. Any doubt here declines before the lazy
  import in `_unified_slice._execute_admitted` ever runs. Also performs the
  ONE Arrow->pandas conversion this lane needs (source-shaped output
  assembly reuses it, `_unified_slice.py`'s own D2 comment) and validates
  that conversion carries no named/physical pandas index.
- `resident_contract_admission`: the facts only the REAL 4.3 compiler (and a
  companion/null-data check against the admitted source) can answer -- built
  from the compiled `PhysicalPlan`, never re-implemented by hand. This is
  the DOMINATING, all-node resident-contract gate: every node's resident
  Arrow type must equal its own compiled binding's input type EXACTLY *and*
  fall inside the fixed per-strategy admitted-type matrix below -- the first
  check alone is not enough, since a genuinely non-string column bound to
  redact/truncate (which the compiler gates on CONFIG only, never on input
  type) would still "match" its own compiled type.

This module makes NO ExecutionError/exception-boundary decisions of its own
(that is D8's job, owned by `_unified_slice.py`); it only decides admit vs.
decline.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

import pandas as pd
import pyarrow as pa

from decoy_engine._arrow_types import columns_equal
from decoy_engine._field_names import repeated_names
from decoy_engine.config import post_scan_model_setting
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._fk_keys import lossless_int_columns_from_config, to_pandas_fk_safe
from decoy_engine.execution._guards import (
    reject_gated_hash_on_integer,
    reject_null_bearing_int,
)
from decoy_engine.execution._operator_registry import OPERATORS
from decoy_engine.execution._runner import in_work_order
from decoy_engine.execution._unified_slice_resident_types import (
    _ADMITTED_RESIDENT_TYPES,
    _group_key_sibling_decline,
    designates_stored_index,
    deterministic_resident_types,
    frame_columns,
    positional_resident_types,
)
from decoy_engine.execution._unified_slice_when import when_columns_admitted
from decoy_engine.execution.native._companion_status import native_kernel_availability
from decoy_engine.execution.native._real_type_admission import STRING_SOURCE_STRATEGIES
from decoy_engine.execution.native._route_decline_codes import (
    RouteDeclineCode as Decline,
)
from decoy_engine.execution.native._route_decline_codes import (
    RouteDeclineRecord,
    column_decline,
    table_decline,
)
from decoy_engine.profile._readers import LazySource

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from decoy_engine.execution._transactional_sink import TransactionalSink
    from decoy_engine.execution.physical._plan import PhysicalPlan, PhysicalTable
    from decoy_engine.plan._types import Plan
    from decoy_engine.profile._types import Profile
    from decoy_engine.providers_v2 import ProviderRegistry
    from decoy_engine.relationships import RelationshipGraph

__all__ = [
    "ALLOWED_OPERATOR_IDS",
    "BACKEND_BY_OPERATOR_ID",
    "BUCKET_PERTURB_OPERATOR_ID",
    "CATEGORICAL_OPERATOR_ID",
    "DATE_SHIFT_OPERATOR_ID",
    "FAKER_OPERATOR_ID",
    "GROUP_KEY_OPERATOR_ID",
    "HASH_OPERATOR_ID",
    "CheapCandidate",
    "cheap_admission",
    "resident_contract_admission",
]

# Every table below is derived from the operator registry (`_operator_registry.OPERATORS`);
# edit the registry, not these. They keep their names so consumers do not change. The
# registry is a leaf module, so this cheap-admission surface still reaches no
# `execution.physical`. `HASH_OPERATOR_ID` and `FAKER_OPERATOR_ID` are read by
# `_unified_slice_evidence.py`'s positive-kernel-evidence check.
ALLOWED_OPERATOR_IDS = frozenset(spec.operator_id for spec in OPERATORS.values())
# The backend each admitted operator plans to run on, in the chunked route's vocabulary.
# A new operator names its backend in its registry entry, so it cannot be left out.
BACKEND_BY_OPERATOR_ID: Final[Mapping[str, str]] = MappingProxyType(
    {spec.operator_id: spec.planned_backend for spec in OPERATORS.values()}
)
HASH_OPERATOR_ID = OPERATORS["hash"].operator_id
# Phase 5 Track B / S-slate: like hash, categorical and bucket_perturb consume
# their namespace through the compiled index kernel at every batch invocation
# and need the native companion loadable at this host, so
# `resident_contract_admission` gates all three the same way (the
# `_COMPANION_DEPENDENT_OPERATOR_IDS` set below).
CATEGORICAL_OPERATOR_ID = OPERATORS["categorical"].operator_id
BUCKET_PERTURB_OPERATOR_ID = OPERATORS["bucket_perturb"].operator_id
GROUP_KEY_OPERATOR_ID = OPERATORS["group_key"].operator_id
DATE_SHIFT_OPERATOR_ID = OPERATORS["date_shift"].operator_id
FAKER_OPERATOR_ID = OPERATORS["faker"].operator_id

# The operators whose native execution needs a compiled kernel loadable at this host: hash
# (crypto), the index-kernel operators (categorical, bucket_perturb, date_shift, faker), and
# group_key (raw-hex). A table carrying any of these declines to the oracle when the
# companion is absent -- the CI `substrate(pandas)` leg. Derived from the operator registry
# (every operator that names a `required_kernel`); edit the registry.
_COMPANION_DEPENDENT_OPERATOR_IDS = frozenset(
    spec.operator_id for spec in OPERATORS.values() if spec.required_kernel is not None
)

# Which compiled kernel each companion-dependent operator actually loads, so the
# admission gate requires ONLY the kernel(s) this table's operators use (PER-
# OPERATOR, not the global `.ok`). hash -> the crypto `derive_batch`; categorical
# / bucket_perturb -> the index `derive_index_batch`; group_key -> the raw-hex
# `derive_hex_raw_batch`. A companion missing only the additive raw-hex symbol
# therefore keeps hash / categorical / bucket_perturb native and declines just
# group_key (matching `_group_key_ext`'s own hash-only-stays-native contract).
# Derived from the operator registry; edit the registry.
_OPERATOR_REQUIRED_KERNEL: dict[str, str] = {
    spec.operator_id: spec.required_kernel
    for spec in OPERATORS.values()
    if spec.required_kernel is not None
}

# The one diagnostic obligation the coordinator routes, per operator: the format_error row
# errors of date_shift and bucket_perturb, which the coordinator collects, rebases, and hands to
# `finalize_quarantine` (a non-empty set raises there and the
# unified slice reroutes the table to the oracle, which fails identically). Any
# other obligation (a warning reducer, a second trigger) or any other operator
# carrying one still declines: nothing else is routed. This is coordinator POLICY,
# read from each descriptor's `routed_diagnostics`; it must not be derived from the
# capability reducers, or the `obligations <= routed` gate below would always pass.
_ROUTED_DIAGNOSTIC_OBLIGATIONS: dict[str, frozenset[str]] = {
    spec.operator_id: spec.routed_diagnostics
    for spec in OPERATORS.values()
    if spec.routed_diagnostics
}

# Track A Option 2: the sanctioned single-file-source formats. Widened from
# parquet-only once compilation sources its types from the resident Arrow
# table rather than a separate descriptor-backed re-read (see the format
# check below); a non-file source (s3/gcs) stays out of scope.
_ADMITTED_SOURCE_FORMATS = frozenset({"parquet", "csv", "fixed_width"})

# The decline for a compiled kernel the host lacks, by the kernel the operator names.
_KERNEL_UNAVAILABLE: Final[Mapping[str, Decline]] = MappingProxyType(
    {
        "crypto": Decline.CRYPTO_EXT_UNAVAILABLE,
        "index": Decline.INDEX_EXT_UNAVAILABLE,
        "raw_hex": Decline.RAW_HEX_EXT_UNAVAILABLE,
        "fpe": Decline.FPE_EXT_UNAVAILABLE,
    }
)


def _find_table(config: Mapping[str, Any], table: str) -> dict[str, Any] | None:
    for tbl in config.get("tables") or ():
        if isinstance(tbl, dict) and tbl.get("name") == table:
            return tbl
    return None


@dataclass(frozen=True)
class CheapCandidate:
    """A job admitted through every check answerable without touching
    `execution.physical` or the source's actual masking behavior.

    `source_frame` is the ONE Arrow->pandas conversion of `source` this lane
    performs (`cheap_admission` builds and validates it); `_unified_slice.
    _execute_admitted` reuses it verbatim for source-shaped output assembly
    rather than converting a second time.

    `frame_columns` are the columns `source_frame` holds, in source order: the columns a rule
    changes or reads. Every other column is a passthrough nothing reads; it stays in `source`
    and is written from there, so its Arrow type is not limited to the masking domain. It is
    computed once here and carried, so admission and assembly cannot disagree on it.

    `boundary_conversion_ms` is the wall-clock cost of the two Arrow/pandas
    crossings `cheap_admission` pays (the `to_pandas_fk_safe` conversion and
    the admission-only round-trip `Table.from_pandas` consistency check).
    `_unified_slice._execute_admitted` adds its output bridge to it, so
    `ExecutionResult.boundary_conversion_ms` is the lane's boundary overhead
    outside the per-node timing scopes, disjoint from `timings`. It is not the
    same quantity as the pandas oracle's `conversion_ms` (the oracle has no
    consistency round-trip), and conversions inside a node's scope, such as
    passthrough assembly, are counted in that node's timing instead.
    """

    table: str
    source: pa.Table
    source_frame: pd.DataFrame
    frame_columns: tuple[str, ...]
    boundary_conversion_ms: float


def cheap_admission(
    *,
    route: str,
    route_chunked: bool,
    resolved_substrate: str,
    sink: TransactionalSink | None,
    source_loader: Callable[[str], pa.Table] | None,
    fidelity_report: bool,
    post_validation: bool = False,
    vault_writer: Any,
    config: Mapping[str, Any],
    profile: Profile,
    table_kinds: Mapping[str, str],
    caller_sources: Mapping[str, pa.Table | LazySource],
    registry: ProviderRegistry | None = None,
) -> CheapCandidate | RouteDeclineRecord | None:
    """D3's no-I/O admission half. On ANY doubt it returns the first failing check's
    `RouteDeclineRecord` and the caller falls through to the unchanged old route. `None` means
    the lane was not on offer: the routed lane is not full-frame, so that lane records its own
    evidence."""
    if route != "full_frame" or route_chunked:
        return None
    first_mask = next((name for name, kind in table_kinds.items() if kind == "mask"), "")
    if resolved_substrate != "pandas":
        # D3: this lane matches the PANDAS full-frame route only; another substrate would stamp
        # its own provenance telemetry. `run_pipeline` sets the one label, so this is a guard.
        return table_decline(Decline.NON_PANDAS_SUBSTRATE_REQUESTED, first_mask)
    if source_loader is not None:
        # A source_loader signals lazy/relationship loading (a different output
        # contract, `_isolated_worker._load_sources(lazy=True)`), outside this
        # slice's single-resident-table scope. Still a hard decline.
        return table_decline(Decline.SLICE_SOURCE_LOADER_PRESENT, first_mask)
    # `sink` is intentionally NOT a decline (route activation, 2026-09-20): the full-frame route
    # never consumes it, so an inert sink is behavior-preserving, and the only routes that write
    # one were declined by the route check above. This lets the platform worker, which always
    # attaches a ParquetTransactionalSink, reach the lane.
    # A1: post_validation forces the full pandas full-frame path (same as
    # fidelity_report) so the finalize seam runs the scan suite; the unified
    # slice returns early without it, so admitting an opted-in job would
    # silently skip post-validation while reporting success.
    if fidelity_report:
        return table_decline(Decline.FIDELITY_REPORT_REQUESTED, first_mask)
    if post_validation:
        return table_decline(Decline.POST_VALIDATION_REQUESTED, first_mask)
    if vault_writer is not None:
        return table_decline(Decline.VAULT_WRITER_REQUESTED, first_mask)
    if config.get("quarantine"):
        return table_decline(Decline.SLICE_QUARANTINE_PRESENT, first_mask)
    if post_scan_model_setting(config) is not None:
        return table_decline(Decline.POST_SCAN_MODELS_RESIDENT, first_mask)
    if profile.relationships:
        return table_decline(Decline.FK_RELATIONSHIP, first_mask)

    mask_tables = [name for name, kind in table_kinds.items() if kind == "mask"]
    if len(table_kinds) != 1 or len(mask_tables) != 1:
        return table_decline(Decline.SLICE_NOT_SINGLE_MASK_TABLE, first_mask)
    table = mask_tables[0]

    source_descriptor = (config.get("sources") or {}).get(table)
    if (
        not isinstance(source_descriptor, dict)
        or source_descriptor.get("type") != "file"
        or source_descriptor.get("format") not in _ADMITTED_SOURCE_FORMATS
    ):
        # Track A Option 2: parquet, csv, and fixed_width all admit here. The
        # divergence risk this check used to guard against -- a csv/fixed_width
        # source profiling under a different (often loosely-typed) reader than
        # the resident Arrow table this lane masks -- is closed by making
        # compilation source its column types from that SAME resident table
        # (`resolve_input_arrow_type`'s `resident_sources` argument, threaded
        # through `_shadow_bindings`/`native/_requirements`), not by excluding
        # the format. A non-file source (s3/gcs) is still out of scope.
        return table_decline(Decline.SLICE_SOURCE_NOT_ADMITTED_FILE, table)

    if set(caller_sources) != {table}:
        # D3: the legacy adapter echoes every resident source frame in
        # `outputs` (`_pipeline.py:588`'s own comment); a caller that loaded
        # an EXTRA table alongside the configured mask table would keep that
        # extra table (and a projection warning) in the old route's outputs
        # and lose it here, since this lane returns only the admitted table.
        return table_decline(Decline.SLICE_RESIDENT_SOURCES_MISMATCH, table)

    source = caller_sources.get(table)
    if not isinstance(source, pa.Table):
        # Excludes both "absent" and a `LazySource` kept lazy for the auto-chunk lane
        # (B6b): the unified slice's D5 single-open seam holds only for an already-
        # resident table. Any other lazy source was resolved to a table before this.
        return table_decline(Decline.SLICE_SOURCE_NOT_RESIDENT, table)
    if repeated_names(source.column_names):
        # Root-cause fix: the coordinator dispatches by NAME-keyed lookup
        # (`_shadow_coordinator.py:133-160`), so a duplicate resident field
        # name is unsafe regardless of config. Establishing this FIRST is
        # what makes every `set(...)`-based comparison below (config names
        # vs. resident names) a trustworthy 1:1 check rather than a set that
        # silently collapses a real cardinality mismatch.
        return table_decline(Decline.SLICE_DUPLICATE_RESIDENT_FIELD, table)

    table_cfg = _find_table(config, table)
    if table_cfg is None:
        return table_decline(Decline.SLICE_COLUMNS_MALFORMED, table)
    if table_cfg.get("transforms"):
        return table_decline(Decline.SLICE_TABLE_TRANSFORMS_PRESENT, table)

    columns_cfg = table_cfg.get("columns") or ()
    if not columns_cfg or not all(isinstance(col, dict) for col in columns_cfg):
        return table_decline(Decline.SLICE_COLUMNS_MALFORMED, table)
    names = [col.get("name") for col in columns_cfg]
    if any(name is None for name in names) or len(set(names)) != len(names):
        return table_decline(Decline.SLICE_COLUMNS_MALFORMED, table)
    if set(names) != set(source.column_names):
        # No duplicates/omissions/undeclared-passthrough columns (D3): the
        # configured surface must equal the source schema exactly.
        return table_decline(Decline.SLICE_CONFIG_NAMES_MISMATCH, table)
    vault_column = next((col["name"] for col in columns_cfg if col.get("vault", False)), None)
    if vault_column is not None:
        return column_decline(Decline.SLICE_VAULT_COLUMN_PRESENT, table, str(vault_column))
    # A `when:` column runs on this route only when the chunked route's per-column
    # verdict admits it (see `_unified_slice_when`); one miss sends the table to the oracle.
    when_decline = when_columns_admitted(columns_cfg, source, registry, table=table)
    if when_decline is not None:
        return when_decline

    try:
        source.validate(full=True)
    except pa.ArrowInvalid:
        # Root-cause fix: prove the ACTUAL resident table is well-formed
        # before anything downstream trusts its buffers, rather than
        # inheriting whatever `pa.Table.validate()`'s cheap default (schema-
        # only) would have missed.
        return table_decline(Decline.SLICE_SOURCE_MALFORMED, table)

    # This is the SAME Arrow->pandas conversion the legacy route performs on this table
    # (`_pandas_adapter.py`'s `to_pandas_fk_safe`), done once here and carried on
    # `CheapCandidate` so output assembly never re-converts. A group_key `group_by` SIBLING is in
    # the oracle's fk-safe set too: an integer sibling must be read through the lossless nullable
    # dtype (`int64`->`Int64`), or its output pandas metadata diverges from the oracle's.
    if designates_stored_index(source.schema, source.num_rows):
        return table_decline(Decline.SLICE_SOURCE_STORED_INDEX, table)
    if any(pa.types.is_null(field.type) for field in source.schema):
        # An untyped column (`null`, a wholly-empty CSV column) has no reviewed behavior on this
        # lane, whether a rule touches it or not, so it keeps the oracle.
        return table_decline(Decline.SLICE_SOURCE_NULL_TYPED_FIELD, table)
    # A declared lossless integer stays a frame column even if no rule reads it: the output's
    # pandas hint comes from the nullable-dtype read, which a carried column would not give.
    exact = lossless_int_columns_from_config(config, table, source)
    rule_columns = set(
        frame_columns(config, table, source.column_names, registry or _default_registry())
    )
    in_frame = tuple(name for name in source.column_names if name in rule_columns | exact)
    conversion_t0 = time.perf_counter()
    try:
        # Declared integers, group_key siblings and the columns a `when:` reads stay exact on the
        # oracle, so they must here too (one construction, shared with the adapter). Only the
        # frame columns are converted; pyarrow skips metadata entries for columns the selection
        # dropped, and a stored index was declined above.
        frame_source = source.select(list(in_frame))
        frame = (
            to_pandas_fk_safe(frame_source, exact, table_name=table)
            if in_frame
            else pd.DataFrame(index=pd.RangeIndex(source.num_rows))
        )
    except Exception:
        # Total-to-decline: any Arrow->pandas failure declines to the legacy
        # route rather than raising a different error than legacy's own coded
        # guards. Malformed `b"pandas"` schema metadata, for instance, can make
        # `to_pandas()` raise a JSONDecodeError here, where the legacy route
        # would instead reach its own reject-before-read guard (e.g.
        # `null_bearing_int_unsupported`). Declining preserves failure parity.
        return table_decline(Decline.SLICE_FRAME_CONVERSION_FAILED, table)
    boundary_conversion_ms = (time.perf_counter() - conversion_t0) * 1000.0
    if frame.index.name is not None or not frame.index.equals(pd.RangeIndex(len(frame))):
        # A named index (possibly reconstructed purely from the resident
        # table's own `b"pandas"` schema metadata, with no physical index
        # column at all) or a non-default range would become an extra
        # output column -- or shift row identity -- on the legacy route.
        return table_decline(Decline.SLICE_FRAME_INDEX_MISMATCH, table)
    if list(frame.columns) != list(in_frame):
        # A PHYSICAL named index: pyarrow's `to_pandas()` pulls a real index
        # column out of `frame.columns` and into `frame.index`, so the
        # column set no longer matches the resident schema.
        return table_decline(Decline.SLICE_FRAME_COLUMNS_MISMATCH, table)

    # The resident `b"pandas"` metadata can LIE about a column's logical type: an int64 array
    # carrying StringDtype metadata reconstructs to strings under `to_pandas()`, so the legacy
    # route would hash strings where the coordinator hashes integers. Require every frame
    # column's round trip to be type- AND value-identical to the resident input. (Schema
    # metadata is ignored: this is a physical-consistency gate.) A column outside the frame is
    # written from the source, so it has no pandas view to check.
    round_trip_t0 = time.perf_counter()
    try:
        round_trip = pa.Table.from_pandas(frame, preserve_index=False)
    except Exception:
        return table_decline(Decline.SLICE_FRAME_ROUND_TRIP_FAILED, table)
    boundary_conversion_ms += (time.perf_counter() - round_trip_t0) * 1000.0
    for name in in_frame:
        resident_col = source.column(name).combine_chunks()
        if resident_col.null_count == len(resident_col):
            # An all-null column masks to all-null on either route regardless of
            # how pandas reconstructs its (value-free) type, so it cannot diverge.
            # pandas collapses an all-null column to the object/null dtype, which
            # would otherwise trip the type check below with no real divergence.
            continue
        rt_col = round_trip.column(name).combine_chunks()
        if not columns_equal(rt_col, resident_col):
            return table_decline(Decline.SLICE_FRAME_ROUND_TRIP_MISMATCH, table)

    return CheapCandidate(
        table=table,
        source=source,
        source_frame=frame,
        frame_columns=in_frame,
        boundary_conversion_ms=boundary_conversion_ms,
    )


def resident_contract_admission(
    physical_plan: PhysicalPlan,
    *,
    table: str,
    source: pa.Table,
    plan: Plan,
    registry: ProviderRegistry,
    graph: RelationshipGraph,
    frame_names: Collection[str] | None = None,
) -> PhysicalTable | RouteDeclineRecord:
    """The dominating, ALL-NODE resident-contract gate: proves the compiled plan is shaped
    correctly (an admitted native binding on every node, an operator from the allowlist, no
    prepass, no diagnostic obligation beyond the routed set, complete 1:1 coverage of the
    source's columns) AND that the ACTUAL resident Arrow table, not the profile's coarse
    approximation of it, is inside the reviewed equivalence domain of every node's strategy.

    Each binding's `input_schema` is built from the same resident type, so only its shape
    (one field, correctly named) is checked; the per-strategy domain check stays load-bearing
    because the compiler gates redact/truncate on CONFIG only, never on input type.

    It also runs the checks that need real data or a host probe: the compiled companion kernel
    each operator names must be loadable here, a namespace must encode as strict UTF-8, and
    no hash/truncate column may carry a null-bearing integer (the oracle rejects it, so the
    slice must not hide that failure). A miss returns the `RouteDeclineRecord` of the first
    failing check, in the order below. Nodes are visited in work order, so the column a
    decline names is the same on every run.

    `frame_names` names the columns the lane converts to pandas (`CheapCandidate.frame_columns`).
    A passthrough node outside it is written from the source and nothing reads it, so its type
    is outside the domain check; `None` (every column in the frame) keeps the full check.
    """
    from decoy_engine.execution.physical._types import DriverId

    physical_table = next((t for t in physical_plan.tables if t.table == table), None)
    if physical_table is None or physical_table.driver != DriverId.FULL_FRAME:
        return table_decline(Decline.SLICE_TABLE_NOT_FULL_FRAME, table)
    nodes = physical_table.nodes
    if not nodes:
        return table_decline(Decline.SLICE_NODE_SET_INVALID, table)
    node_ids = [node.node_id for node in nodes]
    if len(set(node_ids)) != len(node_ids):
        return table_decline(Decline.SLICE_NODE_SET_INVALID, table)

    covered: list[str] = []
    required_kernels: set[str] = set()
    for node in in_work_order(table, nodes):
        binding = node.execution
        if binding is None:
            # The reason was decided where the node was compiled; admission only reads it.
            return _node_decline(node, table)
        if node.kind != "scalar" or len(node.columns) != 1:
            return _node_decline(node, table, Decline.SLICE_NODE_NOT_SCALAR)
        column = node.columns[0]
        if binding.operator_id not in ALLOWED_OPERATOR_IDS:
            return column_decline(Decline.SLICE_STRATEGY_NOT_BOUND, table, column)
        if binding.required_prepasses:
            return column_decline(Decline.SLICE_OPERATOR_OBLIGATION_NOT_ROUTED, table, column)
        routed = _ROUTED_DIAGNOSTIC_OBLIGATIONS.get(binding.operator_id, frozenset())
        if not set(binding.diagnostic_obligations) <= routed:
            return column_decline(Decline.SLICE_OPERATOR_OBLIGATION_NOT_ROUTED, table, column)
        if binding.operator_id == GROUP_KEY_OPERATOR_ID:
            # group_key keys on a SIBLING column, so its resident-type + residency
            # checks must run on that sibling BEFORE the target-name schema lookup
            # below (which would otherwise validate the wrong column, or raise for
            # a binding whose input_schema is keyed by the sibling, not the
            # target). A miss declines cleanly.
            sibling_decline = _group_key_sibling_decline(binding, physical_table, source, column)
            if sibling_decline is not None:
                return column_decline(sibling_decline, table, column)
            # group_key consumes its namespace through the compiled raw-hex kernel
            # at every batch, like the other companion-dependent operators.
            key_binding = binding.key_binding
            if key_binding is None:
                return column_decline(Decline.SLICE_KEY_BINDING_MISSING, table, column)
            try:
                key_binding.namespace.encode("utf-8")
            except UnicodeEncodeError:
                return column_decline(Decline.SLICE_NAMESPACE_NOT_UTF8, table, column)
            required_kernels.add(_OPERATOR_REQUIRED_KERNEL[GROUP_KEY_OPERATOR_ID])
            covered.append(column)
            continue
        resident_type = source.schema.field(column).type
        outside_frame = frame_names is not None and column not in frame_names
        # Structural shape only (see the docstring): the type-equality half of
        # this check is dropped as tautological now that `input_schema` is
        # itself built from `resident_type`.
        if len(binding.input_schema) != 1 or binding.input_schema.names != [column]:
            return column_decline(Decline.SLICE_NODE_COVERAGE_MISMATCH, table, column)
        # An untyped/all-null-inferred resident column (`pa.null()`, the type
        # pandas/Arrow give a wholly-null CSV column with no declared dtype)
        # is not in any strategy's admitted domain, so it declines here rather
        # than being treated as compatible with whatever the strategy expects.
        domain = positional_resident_types(node.strategy, binding.params)
        if domain is None:
            # C5c-ii: a deterministic (non-positional) Faker node keys from the source value, so
            # it admits bool/int/uint beside string; the `cheap_admission` round-trip guard above
            # already declined any column whose pandas conversion is not value-identical.
            domain = deterministic_resident_types(node.strategy, binding.params)
        if domain is None:
            domain = _ADMITTED_RESIDENT_TYPES.get(node.strategy, frozenset())
        if resident_type not in domain and not (outside_frame and node.strategy == "passthrough"):
            # The chunked lane's real-type check names a non-string source for these strategies.
            if node.strategy in STRING_SOURCE_STRATEGIES and resident_type != pa.string():
                return column_decline(Decline.SOURCE_TYPE_NOT_STRING, table, column)
            return column_decline(Decline.SLICE_RESIDENT_TYPE_NOT_ADMITTED, table, column)
        if binding.operator_id in _COMPANION_DEPENDENT_OPERATOR_IDS:
            # hash / categorical / bucket_perturb / date_shift / faker consume their namespace
            # through the compiled companion at every batch; a missing KeyBinding
            # or a non-UTF-8 namespace declines to the oracle (the compiled
            # kernel requires an encodable namespace).
            key_binding = binding.key_binding
            if key_binding is None:
                return column_decline(Decline.SLICE_KEY_BINDING_MISSING, table, column)
            try:
                key_binding.namespace.encode("utf-8")
            except UnicodeEncodeError:
                return column_decline(Decline.SLICE_NAMESPACE_NOT_UTF8, table, column)
            required_kernels.add(_OPERATOR_REQUIRED_KERNEL[binding.operator_id])
        covered.append(column)

    # 1:1 coverage across configured columns / physical nodes / resident
    # columns: `cheap_admission` already proved the resident names unique
    # and the configured columns match them 1:1, so cardinality-matching
    # `covered` against the resident schema here closes the loop across all
    # three sets (not merely a set-equality that would hide a duplicate
    # column claimed by two nodes).
    if len(covered) != len(set(covered)) or set(covered) != set(source.column_names):
        return table_decline(Decline.SLICE_NODE_COVERAGE_MISMATCH, table)

    # PER-OPERATOR companion gate: require only the kernel(s) this table's
    # operators use, so a companion missing an ADDITIVE symbol (e.g. raw-hex)
    # declines just the operators that need it, not every native operator.
    if required_kernels:
        availability = native_kernel_availability()
        for kernel in sorted(required_kernels):
            if not getattr(availability, kernel):
                return table_decline(_KERNEL_UNAVAILABLE[kernel], table)
    try:
        reject_null_bearing_int(plan, {table: source}, registry, graph)
        reject_gated_hash_on_integer(plan, {table: source.schema}, registry, graph)
    except ExecutionError:
        return table_decline(Decline.SLICE_NULL_BEARING_INTEGER, table)
    return physical_table


def _node_decline(node: Any, table: str, default: Decline | None = None) -> RouteDeclineRecord:
    """The record for a node with no binding: the code `_build_nodes` stored, else `default`
    (a hand-built node carries none). A node that names one column names it."""
    code = (
        Decline(node.decline_code)
        if node.decline_code
        else default or Decline.SLICE_STRATEGY_NOT_BOUND
    )
    if len(node.columns) == 1:
        return column_decline(code, table, node.columns[0])
    return table_decline(code, table)


def _default_registry() -> ProviderRegistry:
    from decoy_engine.providers_v2 import get_default_registry

    return get_default_registry()
