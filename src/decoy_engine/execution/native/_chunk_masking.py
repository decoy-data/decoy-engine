"""Per-chunk native masking (compiled kernels + faker pool selection).

Split out of `_dispatch.py` (module-size ratchet, native-throughput program):
`_mask_chunk_native` is the chunked route's adapter around the shared kernel step
(`_operator_step.run_kernel_step`) once a table has already been admitted to the native
route, while `_dispatch` owns the PREFLIGHT route decision (admission, evidence, the
oracle/native fork). The dependency is one-directional -- `_dispatch` imports these functions
back -- so this module must never import `_dispatch` at runtime (that would be a cycle); the
`NativeRouteEvidence` type whose counters it mutates is imported only under `TYPE_CHECKING`
for annotations, and mutated here via plain attribute access.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._opaque import OpaqueBox
from decoy_engine.contracts.column_shape import ColumnShape
from decoy_engine.execution._adapter import provider_config_to_dict
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._operator_registry import NATIVE_OPERATORS
from decoy_engine.execution._runner import work_order_key
from decoy_engine.execution._strategies import top_code_warning
from decoy_engine.execution.native._chunked_row_errors import AttributedPositions
from decoy_engine.execution.native._chunked_schema_rule import keep_null_typed_columns
from decoy_engine.execution.native._fpe_route import (
    fpe_config_from_params,
    fpe_fail_closed_error,
    fpe_residual_warnings,
)
from decoy_engine.execution.native._kernels_scalar import raw_nan_labels
from decoy_engine.execution.native._operator_params import (
    BucketizeParams,
    BucketPerturbParams,
    CategoricalParams,
    ComputedDrawSource,
    DateShiftParams,
    FakerParams,
    FpeParams,
    GroupKeyParams,
    OperatorParams,
    TextMaskParams,
    TextRedactParams,
    TopCodeParams,
    is_positional_faker_seed,
)
from decoy_engine.execution.native._operator_step import run_kernel_step, run_kernel_step_masked
from decoy_engine.execution.native._provider_class import resolve_faker_variant
from decoy_engine.execution.native._text_mask_route import text_mask_sub_floor_warning
from decoy_engine.generation.pool import PoolBuilder, PoolCache, ValuePool
from decoy_engine.generation.pool._identity import pool_namespace, resolve_faker_pool_identity
from decoy_engine.keyprovider import require_mask_key
from decoy_engine.providers_v2 import get_default_registry

if TYPE_CHECKING:
    from decoy_engine.execution.native._dispatch import NativeRouteEvidence
    from decoy_engine.execution.native._group_key_ext import RawHexDerivationKernel
    from decoy_engine.execution.native._index_ext import IndexDerivationKernel

# The operators whose zero-row or all-null chunk the oracle types as Arrow `null`. An explicit list,
# not the registry's `null_on_empty`: text_redact and text_mask carry that flag but yield `string`.
_NULL_TYPED_WHEN_NO_VALUE = (BucketPerturbParams, BucketizeParams, TopCodeParams)

NONSTRING_POOL_CODE = reasons.runtime.CHUNKED_FAKER_NONDETERMINISTIC_POOL_NOT_STRING
DETERMINISTIC_NONSTRING_POOL_CODE = reasons.runtime.CHUNKED_FAKER_DETERMINISTIC_POOL_NOT_STRING


def _mask_chunk_native(
    chunk: pa.Table,
    *,
    col_seed_by_name: dict[str, Any],
    mask_key: bytes | None,
    evidence: NativeRouteEvidence,
    pool_by_column: dict[str, ValuePool | ComputedDrawSource],
    native_threads: int | None = None,
    index_kernel: IndexDerivationKernel | None = None,
    column_elapsed_s: dict[str, float] | None = None,
    unconfigured: frozenset[str] = frozenset(),
    stored_index: frozenset[str] = frozenset(),
    params_by_column: dict[str, OperatorParams] | None = None,
    kernel_idle: set[str] | None = None,
    row_offset: int = 0,
    format_errors: dict[str, AttributedPositions] | None = None,
    operator_warnings: list[Any] | None = None,
    raw_chunk: pa.Table | None = None,
    raw_hex_kernel: RawHexDerivationKernel | None = None,
    job_seed: bytes | None = None,
    when_masks: Mapping[str, pa.Array] | None = None,
    faker_missing: Mapping[str, pa.Array] | None = None,
    table: str = "",
    preserved_rows: dict[str, int] | None = None,
) -> pa.Table:
    """Mask one chunk column-by-column through the admitted native kernels.

    A column named in `unconfigured` has no plan node: it is passed through as the source
    column, with no kernel, no timing and no seed lookup (the caller applies the
    unconfigured-column policy and its warning).

    A column named in `stored_index` (a pandas index field the oracle route consumes as the
    index) is left out of the result, as the oracle route leaves it out.

    `column_elapsed_s`, when given, receives each column's kernel time for this
    chunk, from the same timer that feeds the per-strategy aggregate (one clock
    read pair per column, nothing sampled beyond it).

    Every column name in `chunk` is guaranteed present in `col_seed_by_name` or
    `unconfigured` by the caller's admission precondition (preflight rejects a table
    with an uncovered column unless it is admitted as unconfigured passthrough), so a
    missing lookup here is a precondition violation, not a data-shape surprise.
    `pool_by_column` is populated once, before the chunk loop, for every admitted faker
    column (Task 3.1 Step 2); a faker column always has an entry by the same
    precondition. `index_kernel` is the preflight-verified compiled index
    kernel (Task 2.3): non-`None` whenever the admitted table has a faker,
    categorical, bucket_perturb or date_shift column, since preflight's index probe already ran
    before this ever executes. `params_by_column` holds each admitted column's resolved operator
    parameters (categorical categories and CDF included), built once per table and reused by
    every chunk.

    `kernel_idle`, when given, receives each column that ran its strategy branch but no
    compiled kernel this chunk (a bucket_perturb or date_shift chunk with no parseable row, an
    empty group_key chunk, or a zero-row chunk of the seeded categorical), so the chunk's route
    evidence does not credit the companion for work it did not do.

    `format_errors`, when given, receives each row-erroring column's operator ID and chunk-local
    positions: date_shift and bucket_perturb values that did not parse, bucketize range exits. The oracle chunked leg records `row_index` within its
    chunk and never adds the chunk's global offset, so these are not rebased either. A date_shift
    column that has such positions with no `format_errors` to carry them raises: dropping them
    would let the raw value reach the output with the job succeeding.

    `operator_warnings`, when given, receives every operator warning for THIS chunk as ONE ordered
    stream, interleaved by node in canonical work order (not grouped by strategy): each fpe column's
    residual-risk warnings (computed in Python from the chunk's ORIGINAL pre-mask values at the
    oracle's per-chunk scope, C6a plan §3e) and each text_mask column's one aggregate sub-floor
    warning (built by the handler outside `mask_cell`, so from the masking the kernel actually did,
    at the oracle's per-chunk scope, C6b-i). The caller rides them on the chunk's
    `ExecutionResult.warnings` ahead of the projection warnings, never on the output, which is the
    oracle's order (operator/node warnings first, projection warnings last). An fpe column that
    produces a per-row failure raises the fail-closed `StrategyError` here; a text_mask column with a
    fail-closed span raises its `StrategyError` inside `native_text_mask` before reaching here. Both
    raises happen in work-order iteration, so the first failing column matches the oracle's.

    `raw_chunk` is the chunk as the source produced it, before null-typed columns were cast to
    the first chunk's types; only a group_key column reads it (for its sibling), every other
    branch masks `chunk`. It defaults to `chunk`, which is the same table when nothing was cast.
    The oracle stringifies the raw chunk (a null-typed later chunk's null is "None" there, "<NA>"
    once cast to the first chunk's integer type), and `cast_null_columns` drops the schema
    metadata that decides a nullable string or boolean sibling's dtype, so the cast table would
    key a null differently. `raw_hex_kernel` is the preflight-verified raw-hex kernel group_key
    derives with.

    `when_masks` holds the row mask of each admitted `when:` column for this chunk (see
    `_when_mask`); such a column goes through `run_kernel_step_masked`, and a chunk where the
    predicate selects no row is idle and uncounted, like an empty positional chunk.

    `faker_missing` holds each positional Faker column's missing mask for this chunk, taken from
    the oracle's conversion of the raw chunk (see `_faker_null_mask`).

    `preserved_rows`, when given, receives the sentinel rows each D1c `preserve_values` column
    passed through this chunk (a count per opted-in column, no values).

    `row_offset` is the global position of the chunk's first row; only the seeded
    non-deterministic categorical and the position-keyed faker key on it (the faker also on
    `job_seed`). A zero-row chunk of either makes no compiled call (idle, uncounted, typed empty
    `string`); an all-null non-empty one does run it.
    """
    try:
        arrays: dict[str, pa.Array | pa.ChunkedArray] = {}
        typed = [
            n
            for n, p in (params_by_column or {}).items()
            if isinstance(p, DateShiftParams) and p.domain.shape is ColumnShape.DATE
        ]
        # Columns with no plan node carry unchanged (unconfigured) or drop (stored_index); neither
        # raises nor warns, so their visit order is immaterial and they stay out of the work loop.
        for name in chunk.schema.names:
            if name not in stored_index and name in unconfigured:
                arrays[name] = chunk.column(name)
        # The plan-node columns are visited in canonical WORK ORDER (`_runner.work_order_key`), not
        # source-schema order, so a fail-closed strategy raises for the SAME column the oracle would
        # (the oracle processes nodes in `order_work` order) and the per-column operator warnings are
        # produced in that order. A native-admitted table has no FK edges and only scalar nodes, so the
        # key reduces to the sorted column name (mirrors `_chunked_row_errors`). The returned table is
        # rebuilt in source-schema order below, so this never changes the output's column order.
        configured = [
            name
            for name in chunk.schema.names
            if name not in stored_index and name not in unconfigured
        ]
        for name in sorted(configured, key=lambda n: work_order_key(table, (n,))):
            strategy = col_seed_by_name[name].strategy
            params = (params_by_column or {}).get(name)
            if params is None:  # pragma: no cover - admission implies parameters for every column
                raise AssertionError(
                    f"native route admitted column {name!r} with strategy {strategy!r} but no "
                    "resolved operator parameters; the preflight admission check should have "
                    "excluded this table, or `prepared_categoricals` should have prepared it."
                )
            source = chunk.column(name)
            t0 = time.perf_counter()
            sibling: pa.Table | None = None
            if isinstance(params, GroupKeyParams):
                sibling = (chunk if raw_chunk is None else raw_chunk).select([params.group_by])
                if raw_hex_kernel is None:  # pragma: no cover - admission implies a loaded kernel
                    raise AssertionError(
                        "native route admitted a group_key column with no raw_hex_kernel; "
                        "preflight's raw-hex probe should have loaded one for any admitted node."
                    )
            nan_labels = (
                raw_nan_labels(chunk if raw_chunk is None else raw_chunk, name, params)
                if isinstance(params, (BucketizeParams, TopCodeParams))
                else None
            )
            when_mask = (when_masks or {}).get(name)
            if when_mask is not None:
                result = run_kernel_step_masked(
                    params,
                    source,
                    when_mask,
                    mask_key=mask_key,
                    native_threads=native_threads,
                    index_kernel=index_kernel,
                    pool=pool_by_column[name] if isinstance(params, FakerParams) else None,
                    row_offset=row_offset,
                    job_seed=job_seed,
                    missing_mask=(faker_missing or {}).get(name),
                    table=table,
                    column=name,
                )
            else:
                result = run_kernel_step(
                    params,
                    source,
                    mask_key=mask_key,
                    native_threads=native_threads,
                    index_kernel=index_kernel,
                    raw_hex_kernel=raw_hex_kernel,
                    pool=pool_by_column[name] if isinstance(params, FakerParams) else None,
                    sibling=sibling,
                    row_offset=row_offset,
                    job_seed=job_seed,
                    missing_mask=(faker_missing or {}).get(name),
                    table=table,
                    column=name,
                    nan_labels=nan_labels,
                )
            out = result.out
            if preserved_rows is not None and getattr(params, "preserve", None) is not None:
                preserved_rows[name] = result.preserved_rows
            if isinstance(params, TextMaskParams):
                # native_text_mask always returns pa.string() (the schema rule pins the column), so no
                # degenerate type reconciliation is needed (unlike fpe/bucket_perturb). Only the one
                # per-chunk sub-floor warning rides out, at the oracle's per-chunk scope.
                if operator_warnings is not None and result.text_mask_notices:
                    operator_warnings.append(
                        text_mask_sub_floor_warning(
                            result.text_mask_notices,
                            policy=params.sub_floor_span_policy,
                            column=name,
                        )
                    )
            if result.top_code_counts is not None and operator_warnings is not None:
                # One warning per chunk, from the counts the kernel returned.
                top_code = top_code_warning(name, *result.top_code_counts)
                if top_code is not None:
                    operator_warnings.append(top_code)
            if isinstance(params, FpeParams):
                if result.fpe_errors:
                    # fpe fail-closed KILLS on the first bad value (unlike date_shift's survive), the
                    # same as the oracle's StrategyError during this chunk; raise before the warning,
                    # the offset advance, the sink append or the yield (C6a plan §3d).
                    raise fpe_fail_closed_error(result.fpe_errors, name)
                if operator_warnings is not None:
                    operator_warnings.extend(
                        fpe_residual_warnings(
                            source, config=fpe_config_from_params(params), column=name
                        )
                    )
                # The handler assigns a fresh list, so the oracle's per-chunk type is zero-row ->
                # double, all-null -> null, all-empty/normal -> string (C6a plan §3i); fpe stays out
                # of the string-pin set and reconciles here, like bucket_perturb (which, unlike fpe,
                # maps a zero-row chunk to null, not double).
                if len(out) == 0:
                    out = pa.array([], type=pa.float64())
                elif out.null_count == len(out):
                    out = pa.nulls(len(out))
            # The kernel always returns `pa.string()`, but the oracle chunked route gives Arrow `null`
            # for a zero-row or all-null chunk of these operators (promotable when the chunks are
            # joined) and `string` for any chunk holding a value, an all-unparseable one included.
            if isinstance(params, _NULL_TYPED_WHEN_NO_VALUE) and (
                len(out) == 0 or out.null_count == len(out)
            ):
                out = pa.nulls(len(out))
            if name in typed and len(out) == 0:
                out = pa.array([], type=pa.float64())  # the oracle leg's empty-chunk type
            arrays[name] = out
            counted = True
            if (
                isinstance(params, FakerParams)
                and result.ran
                and not isinstance(pool_by_column[name], ComputedDrawSource)
            ):
                evidence.pool_select_executed = True
                evidence.pool_select_calls += 1
            elif result.ran:
                evidence.compiled_kernel_executed = True
            elif result.ran is False:
                counted = when_mask is None and not isinstance(
                    params, (CategoricalParams, FakerParams)
                )
                if kernel_idle is not None:
                    kernel_idle.add(name)
            elif isinstance(params, (TextRedactParams, TextMaskParams)) and kernel_idle is not None:
                # The span kernel saw no batch (no companion, or a zero-row chunk): Python ran it.
                kernel_idle.add(name)
            if result.format_error_positions:
                if format_errors is None:
                    raise AssertionError(
                        f"date_shift column {name!r} has unparseable values but the caller "
                        "gave no format_errors channel to carry them."
                    )
                format_errors[name] = (
                    NATIVE_OPERATORS[strategy].operator_id,
                    result.format_error_positions,
                )
            elapsed = time.perf_counter() - t0
            if counted:
                evidence.kernel_calls[strategy] = evidence.kernel_calls.get(strategy, 0) + 1
            evidence.kernel_elapsed_s[strategy] = (
                evidence.kernel_elapsed_s.get(strategy, 0.0) + elapsed
            )
            if column_elapsed_s is not None:
                column_elapsed_s[name] = elapsed
        # Output column order is source-schema order (stored_index dropped), independent of the
        # work-order visit above: only the raise/warning order moves to work order, never the shape.
        masked = pa.table(
            {name: arrays[name] for name in chunk.schema.names if name not in stored_index}
        )
        return keep_null_typed_columns(
            (chunk if raw_chunk is None else raw_chunk).schema, masked, typed
        )
    except BaseException:
        del job_seed, mask_key
        raise


def pool_values_are_strings(pool: ValuePool) -> bool:
    """True when every non-null pool value is a string, the one output type the
    native sampler's string gather reproduces. The pool is fixed once built, so
    this runs once per pool at admission, never per chunk."""
    try:
        values = pa.array(pool.values)
    except (pa.ArrowInvalid, pa.ArrowTypeError, pa.ArrowNotImplementedError):
        return False
    return (
        pa.types.is_string(values.type)
        or pa.types.is_large_string(values.type)
        or pa.types.is_null(values.type)
    )


def reject_nonstring_positional_pools(state: Any, *, table: str) -> None:
    """Fail closed when a position-keyed faker column's pool holds non-string values.

    Runs eagerly on BOTH chunked legs, before any masking, normalization or write, whether or
    not the table is native-admitted: the column's output type is pinned to `string` on every
    chunk, so a custom provider registered under an allowlisted name that returns another type
    would silently change the column's type relative to the whole-frame run. The pools are
    cached in `state.pool_cache`, so the leg that runs reuses them.

    Raises:
        ExecutionError: ``code='chunked_faker_nondeterministic_pool_not_string'``.
    """
    envelope = state.plan.seed_envelope
    table_seed = next((ts for (name, ts) in envelope.per_table if name == table), None)
    if table_seed is None:  # pragma: no cover - a validated mask table always has a seed envelope
        return
    positional = {n: s for n, s in table_seed.per_column if is_positional_faker_seed(s)}
    pools = _resolve_faker_pools(
        positional,
        job_seed=envelope.job_seed,
        key_box=state_key_box(state),
        pool_cache=state.pool_cache,
        registry=state.registry,
    )
    for column, pool in pools.items():
        if not pool_values_are_strings(pool):
            raise ExecutionError(
                code=NONSTRING_POOL_CODE,
                message=(
                    f"column {column!r}: provider {positional[column].provider!r} returns "
                    "non-string values, but a non-deterministic faker column runs chunked with "
                    "a string output type on every chunk, which would change this column's type "
                    "relative to the whole-frame run. Disable auto-chunking for this job or "
                    "register the provider under a different name."
                ),
            )


def reject_nonstring_deterministic_pools(state: Any, *, config: dict[str, Any], table: str) -> None:
    """Fail closed when an admitted deterministic-Faker pin column's pool holds non-string values.

    The C5c-ii analogue of `reject_nonstring_positional_pools`. An admitted deterministic-Faker
    column over a bool/int/uint source pins its output type to `string` on every chunk (so the
    native leg and the degenerate oracle leg agree). A provider registered under an allowlisted
    name that returns another type would otherwise silently change the column's type relative to
    the whole-frame run, which keeps the natural type for value-bearing output. Runs eagerly on
    both chunked legs, before any masking or write, whether or not the table is native-admitted, so
    an arbitrary iterable cannot slip past the config-name pin; pools are cached in
    `state.pool_cache`.

    Raises:
        ExecutionError: ``code='chunked_faker_deterministic_pool_not_string'``.
    """
    from decoy_engine.execution._faker_degenerate_pin import deterministic_faker_pin_columns

    pin = deterministic_faker_pin_columns(config, table, state.first.schema, state.registry)
    if not pin:
        return
    envelope = state.plan.seed_envelope
    table_seed = next((ts for (name, ts) in envelope.per_table if name == table), None)
    if table_seed is None:  # pragma: no cover - a validated mask table always has a seed envelope
        return
    seeds = {n: s for n, s in table_seed.per_column if n in pin and s.strategy == "faker"}
    pools = _resolve_faker_pools(
        seeds,
        job_seed=envelope.job_seed,
        key_box=state_key_box(state),
        pool_cache=state.pool_cache,
        registry=state.registry,
    )
    for column, pool in pools.items():
        if not pool_values_are_strings(pool):
            raise ExecutionError(
                code=DETERMINISTIC_NONSTRING_POOL_CODE,
                message=(
                    f"column {column!r}: provider {seeds[column].provider!r} returns non-string "
                    "values, but an admitted deterministic faker column over a bool/int/uint "
                    "source pins its output type to string on every chunk, which would change "
                    "this column's type relative to the whole-frame run. Register the provider "
                    "under a different name or disable auto-chunking for this job."
                ),
            )


def state_key_box(state: Any) -> OpaqueBox:
    """The mask key of a preflight state, boxed (`_opaque`), for a pool build.

    The same gate the masking loop re-runs per table (`require_mask_key`), so a pool seed and
    the draw that reads it come from one key.
    """
    return OpaqueBox(require_mask_key(state.plan, state.key_provider))


def _resolve_faker_pools(
    col_seed_by_name: dict[str, Any],
    *,
    job_seed: bytes,
    key_box: OpaqueBox,
    pool_cache: PoolCache,
    registry: Any = None,
) -> dict[str, ValuePool]:
    """Build/fetch every admitted faker column's pool ONCE, before the chunk
    loop (Task 3.1 Step 2). Keyed by unique `PoolIdentity`, not by column: two
    columns sharing provider + locale + config + namespace share one pool and
    one `pool_cache` entry, matching `FakerStrategyHandler`'s own per-chunk
    cache consult on the oracle side. Uses the SAME
    `resolve_faker_pool_identity` the oracle handler uses (HIGH 1), so the
    two routes can never build different pools for what should be one
    identity. `registry` is the caller's provider registry; omitted, the default
    registry is used.
    """
    try:
        builder = PoolBuilder(registry if registry is not None else get_default_registry())
        pools_by_column: dict[str, ValuePool] = {}
        for name, col_seed in col_seed_by_name.items():
            if col_seed.strategy != "faker":
                continue
            provider = col_seed.provider
            cfg = provider_config_to_dict(col_seed.provider_config)
            if resolve_faker_variant(provider, cfg, registry).kind != "pool":
                # A computed draw has no pool to build or type-check; its string schema pin
                # stays with the caller.
                continue
            if provider is None:  # pragma: no cover - admission requires a provider
                raise AssertionError(
                    f"native route admitted faker column {name!r} with no provider; "
                    "admission should have excluded this."
                )
            built_under = pool_namespace(col_seed.namespace, deterministic=col_seed.deterministic)
            pool_size, locale, build_config, identity, build_box = resolve_faker_pool_identity(
                builder=builder,
                provider=provider,
                plan_pool_size=col_seed.pool_size,
                namespace=built_under,
                job_seed=job_seed,
                key_box=key_box,
                deterministic=col_seed.deterministic,
                cfg=cfg,
            )
            cached = pool_cache.get(identity)
            pool = cached if isinstance(cached, ValuePool) else None
            if pool is None:
                pool = builder.build(
                    provider=provider,
                    size=pool_size,
                    job_seed=build_box.open()[0],
                    locale=locale,
                    config=build_config,
                    namespace=built_under,
                )
                pool_cache.put(pool)
            pools_by_column[name] = pool
        return pools_by_column
    except BaseException:
        del job_seed
        raise
