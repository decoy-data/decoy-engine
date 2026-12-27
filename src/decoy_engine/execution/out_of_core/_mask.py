"""Shared per-column masking for the out-of-core route.

One masking kernel, never re-lowered per consumer: the strategy dispatch here
is the single lowering of the admitted out-of-core strategies (hash, redact,
truncate, passthrough) onto the backend-neutral kernel arrays
(kernel/_scalar.py), the same single-kernel principle the out-of-core design
doc mandates (docs/relationships-out-of-core-sprints.md §0.1). Because every
kernel array is per-value deterministic, masking a row-slice equals the same
rows of a whole-column mask, which is what lets `mask_batch` process one
RecordBatch at a time byte-identically to the whole-table `mask_table` path.

Known caveat for streaming consumers: `redact_array` infers its output type
from the values, so an all-null batch yields a null-typed column where a batch
with values yields the `redact_with` type. A fixed-schema writer over batch
streams must account for that (the FK columns already do, via the batch join's
up-front type resolution).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import TYPE_CHECKING

import pyarrow as pa

from decoy_engine import reasons
from decoy_engine._arrow_types import TextWidthState, narrow_passthrough
from decoy_engine.execution._adapter import provider_config_to_dict
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies import redact_output_type, truncate_params
from decoy_engine.execution._strategies._geo_generalize import geo_generalize_warnings
from decoy_engine.execution._strategies._text_mask import text_mask_sub_floor_warning
from decoy_engine.execution.keys import seed_is_keyed, strategy_key
from decoy_engine.execution.native._provider_class import computed_mask_spec
from decoy_engine.execution.out_of_core._categorical_native import native_categorical_array
from decoy_engine.execution.out_of_core._faker_native import NativeFaker, native_faker_array
from decoy_engine.execution.out_of_core._fpe_native import native_fpe_array
from decoy_engine.execution.out_of_core._hash_native import BoundHashKernel, native_hash_array
from decoy_engine.execution.out_of_core._mask_group_b import (
    GROUP_B_STRATEGIES,
    categorical_array,
    fpe_array,
    group_b_output_type,
    text_redact_array,
)
from decoy_engine.execution.out_of_core._mask_group_c import (
    GROUP_C_STRATEGIES,
    group_c_array,
    group_c_output_type,
)
from decoy_engine.execution.out_of_core._text_redact_native import native_text_redact_array
from decoy_engine.kernel import hash_array, passthrough_array, redact_array, truncate_array
from decoy_engine.safe_output import attach_output_metadata

if TYPE_CHECKING:
    from decoy_engine.execution.out_of_core._bucket_native import NativeBucket
    from decoy_engine.execution.out_of_core._categorical_native import NativeCategorical
    from decoy_engine.execution.out_of_core._fpe_native import NativeFpe
    from decoy_engine.execution.out_of_core._hash_run import TableHashPlan
    from decoy_engine.execution.out_of_core._text_mask_native import NativeTextMask
    from decoy_engine.execution.out_of_core._text_redact_native import NativeTextRedact
    from decoy_engine.generation.pool._events import QualityWarning
    from decoy_engine.plan._types import ColumnSeed, Plan, TableSeed
    from decoy_engine.transforms._codeset_loader import _CorpusRecord

# Strategies whose kernel adds to the per-column counter, for one warning over the stream.
_COUNTING_STRATEGIES = frozenset({"text_mask", "geo_generalize"})


def table_seed(plan: Plan, table_name: str) -> TableSeed | None:
    """Return the plan's TableSeed for one table, or None when unplanned."""
    for candidate_name, candidate_seed in plan.seed_envelope.per_table:
        if candidate_name == table_name:
            return candidate_seed
    return None


def mask_column(
    values: pa.Array | pa.ChunkedArray,
    seed: ColumnSeed,
    mask_key: bytes,
    *,
    column: str | None = None,
    corpus_record: _CorpusRecord | None = None,
    sub_floor_notices: dict[str, int] | None = None,
    hash_kernel: BoundHashKernel | None = None,
    categorical_native: NativeCategorical | None = None,
    bucket_native: NativeBucket | None = None,
    fpe_native: NativeFpe | None = None,
    text_redact_native: NativeTextRedact | None = None,
    text_mask_native: NativeTextMask | None = None,
    faker_native: NativeFaker | None = None,
    text_width: TextWidthState | None = None,
    table: str = "",
) -> pa.Array | pa.ChunkedArray:
    """Apply one admitted strategy to one column (or column slice).

    `mask_key` is the DE-02 keyed-mask IKM fed at the one substituted slot: the
    8-byte `job_seed` when no secret is present (byte-identical to pre-DE-02) or a
    32-byte KeyProvider mask root under a secret. Every keyed leaf below
    (fpe/categorical/hash/group_c) receives it in its `job_seed`-named IKM slot.

    `column` carries the column name for strategies whose output depends on it
    (fpe's per-column tweak). It is None only on the FK parent-key / remap call
    paths, which the compat gate restricts to the column-independent strategies
    (hash/redact/truncate/passthrough), so a None column never reaches a
    strategy that needs it.

    `corpus_record` (the remediation for masking/evidence version
    divergence) is forwarded to the `code_set` Group (c) kernel only -- see
    `_mask_group_c._code_set_array`'s docstring. `sub_floor_notices`
    is forwarded to the `text_mask` Group (c) kernel only -- see
    `_mask_group_c._text_mask_array`'s docstring. Every other strategy
    ignores both.

    `hash_kernel` is set only by `mask_batch`, for a hash column its table plan decided
    to run on the compiled companion. The FK remap sites never pass it and keep the Python hash.
    `categorical_native` is its categorical counterpart; `categorical_array` stays the reference
    and the path every declined column takes. `bucket_native` is the bucket_perturb counterpart,
    taken inside the Group (c) seam once its own validation has run. `fpe_native` is the fpe
    counterpart; `fpe_array` stays the reference and the path every declined column takes.
    `text_redact_native` is the text_redact counterpart; `text_redact_array` stays the reference
    and the declined path.
    """
    try:
        # A column of no rows draws nothing: the zero-row emission masks one without the key.
        keyed = len(values) > 0 and seed_is_keyed(seed)
        mask_key = strategy_key(
            mask_key,
            seed.strategy,
            keyed=keyed,
            namespace=seed.namespace,
            column=column,
        )
        cfg = provider_config_to_dict(seed.provider_config)
        if seed.strategy in GROUP_B_STRATEGIES:
            if seed.strategy == "fpe":
                if fpe_native is not None and seed.namespace is not None and column is not None:
                    return native_fpe_array(
                        values,
                        native=fpe_native,
                        mask_key=mask_key,
                        namespace=seed.namespace,
                        column=column,
                    )
                return fpe_array(
                    values, job_seed=mask_key, namespace=seed.namespace, column=column, cfg=cfg
                )
            if seed.strategy == "text_redact":
                if text_redact_native is not None:
                    return native_text_redact_array(values, native=text_redact_native)
                return text_redact_array(values, plan=seed, column=column)
            if categorical_native is not None and seed.namespace is not None:
                return native_categorical_array(
                    values, native=categorical_native, mask_key=mask_key, namespace=seed.namespace
                )
            return categorical_array(
                values,
                job_seed=mask_key,
                namespace=seed.namespace,
                deterministic=seed.deterministic,
                cfg=cfg,
            )
        if seed.strategy in GROUP_C_STRATEGIES:
            return group_c_array(
                values,
                seed,
                mask_key,
                column=column,
                cfg=cfg,
                corpus_record=corpus_record,
                sub_floor_notices=sub_floor_notices,
                bucket_native=bucket_native,
                text_mask_native=text_mask_native,
                table=table,
            )
        if seed.strategy == "faker":
            # faker has no in-route Python reference (a pool must be built from the
            # provider registry), so it runs ONLY through the per-table context the
            # run-scoped plan prepared. A faker column that reaches here without that
            # handle is a routing/preflight gap, not a column to pass through raw:
            # fail closed rather than leak the source value.
            if faker_native is None or seed.namespace is None:
                raise ExecutionError(
                    code=reasons.runtime.OUT_OF_CORE_FAKER_POOL_UNSUPPORTED,
                    message=(
                        "faker reached the out-of-core mask without a prepared pool; the route "
                        "admits only the deterministic-REUSE native shape, decided per table."
                    ),
                )
            return native_faker_array(
                values, native=faker_native, mask_key=mask_key, namespace=seed.namespace
            )
        if seed.strategy == "passthrough":
            passed = passthrough_array(values)
            return passed if text_width is None else narrow_passthrough(passed, text_width)
        if seed.strategy == "redact":
            return redact_array(values, redact_with=cfg.get("redact_with", "REDACTED"))
        if seed.strategy == "truncate":
            # Fail-closed: truncate_params raises on an invalid config rather than
            # letting the raw column pass through unmasked.
            length, keep, mask_char = truncate_params(cfg)
            return truncate_array(values, length=length, keep=keep, mask_char=mask_char)
        if seed.strategy == "hash":
            if seed.namespace is None:
                raise ExecutionError(
                    code=reasons.runtime.HASH_REQUIRES_NAMESPACE,
                    message="hash strategy requires a namespace.",
                )
            raw_truncate = cfg.get("truncate")
            truncate = raw_truncate if isinstance(raw_truncate, int) and raw_truncate > 0 else None
            if hash_kernel is not None:
                return native_hash_array(
                    values,
                    bound=hash_kernel,
                    mask_key=mask_key,
                    namespace=seed.namespace,
                    truncate=truncate,
                )
            return hash_array(values, seed=mask_key, namespace=seed.namespace, truncate=truncate)
        raise ExecutionError(
            code=reasons.runtime.OUT_OF_CORE_STRATEGY_UNSUPPORTED,
            message=f"strategy {seed.strategy!r} is not supported by the out-of-core runner.",
        )
    except BaseException:
        del mask_key
        raise


def masked_output_type(seed: ColumnSeed, source_type: pa.DataType | None = None) -> pa.DataType:
    """The Arrow type `mask_column` emits for a column of `source_type`.

    Resolved from the plan alone so a streaming consumer can fix an output
    schema before any data is seen. `redact` is typed from the constant
    replacement scalar with the same inference `redact_array` uses, so the
    analytic type matches the data-derived one whenever the column carries at
    least one non-null value (an entirely-null column infers null-typed
    instead; per-batch consumers reconcile that with a cast). `source_type`
    may be None only for strategies whose output type does not depend on it.
    """
    cfg = provider_config_to_dict(seed.provider_config)
    if seed.strategy in GROUP_B_STRATEGIES:
        return group_b_output_type(seed, cfg, source_type)
    if seed.strategy in GROUP_C_STRATEGIES:
        return group_c_output_type(seed, cfg)
    if seed.strategy == "hash":
        return pa.string()
    if seed.strategy == "faker":
        # The native allowlist holds only providers whose pools are string
        # values, so the admitted faker payload always emits string (nulls
        # preserved). A computed draw states its own output type in its spec, the one
        # reader every route shares. A schema-less consumer can pin this before any batch.
        spec = computed_mask_spec(seed.provider, cfg)
        return pa.string() if spec is None else spec.output_type
    if seed.strategy == "truncate":
        # Validate fail-closed (raises on an invalid config, exactly as the
        # mask would); a valid truncate always emits string.
        truncate_params(cfg)
        return pa.string()
    if seed.strategy == "redact":
        return redact_output_type(cfg.get("redact_with", "REDACTED"))
    if seed.strategy == "passthrough":
        return _required_source_type(source_type, seed.strategy)
    raise ExecutionError(
        code=reasons.runtime.OUT_OF_CORE_STRATEGY_UNSUPPORTED,
        message=f"strategy {seed.strategy!r} is not supported by the out-of-core runner.",
    )


def _required_source_type(source_type: pa.DataType | None, strategy: str) -> pa.DataType:
    if source_type is None:
        raise ExecutionError(
            code=reasons.runtime.OUT_OF_CORE_SOURCE_SCHEMA_REQUIRED,
            message=(
                f"strategy {strategy!r} passes the source column type through, "
                "which a schema-less batch stream cannot provide up front."
            ),
        )
    return source_type


def counted_warnings(
    plan: Plan, table_name: str, totals: Mapping[str, dict[str, int]]
) -> list[QualityWarning]:
    """The warnings of the columns that count, from the totals of the whole stream."""
    seed = table_seed(plan, table_name)
    warnings: list[QualityWarning] = []
    for column, column_seed in seed.per_column if seed is not None else ():
        counts = totals.get(column)
        if not counts:
            continue
        if column_seed.strategy == "geo_generalize":
            warnings.extend(geo_generalize_warnings(counts, table=table_name, column=column))
            continue
        policy = provider_config_to_dict(column_seed.provider_config).get("sub_floor_span")
        warnings.append(
            text_mask_sub_floor_warning(
                counts, policy=None if policy is None else str(policy), column=column
            )
        )
    return warnings


def mask_table(
    plan: Plan,
    table_name: str,
    table: pa.Table,
    *,
    skip_columns: frozenset[str],
    mask_key: bytes | None = None,
    code_set_corpus_records: dict[str, _CorpusRecord] | None = None,
    sub_floor_totals: dict[str, dict[str, int]] | None = None,
) -> pa.Table:
    """Whole-table, whole-column masking.

    The runner masks per batch (`mask_batch`); this is the single-shot
    lowering it must reproduce, retained as the executable definition the
    parity suites pin the streaming path against.

    `mask_key` (DE-02) is the keyed-mask IKM. None means the job seed, which serves `hash` and
    unkeyed columns only: any other keyed column is refused with `KeyedStrategyRequiresSecret`.

    `code_set_corpus_records` (the remediation for masking/evidence version
    divergence), keyed by column name: the pinned `_CorpusRecord`
    a `code_set` column should mask off, resolved once by the caller. `None`
    (the default) falls back to a fresh per-value resolve, matching pre-fix
    behavior -- this whole-table entry point runs the values of one column in
    one shot, so it has no cross-call divergence surface of its own; the
    parameter exists so a caller that already pinned records for `mask_batch`
    can pass the SAME dict here too (e.g. a parity test comparing both).

    `sub_floor_totals`, keyed by column name: a mutable
    `{detector_id: count}` accumulator per `text_mask` column, reused across
    every call the caller makes so a multi-batch stream aggregates into ONE
    dict per column (see `_mask_group_c.text_mask_sub_floor_warning`, which
    the caller emits from this after the whole table/stream is masked).
    `None` (the default) means the caller does not want the warning (this
    single-shot whole-table path resolves the whole column in one call, so it
    has no cross-call aggregation need of its own).
    """
    try:
        seed = table_seed(plan, table_name)
        if seed is None:
            return table
        mask_key = mask_key if mask_key is not None else plan.seed_envelope.job_seed
        records = code_set_corpus_records or {}
        out = table
        for column, column_seed in seed.per_column:
            if column in skip_columns:
                continue
            if column not in out.column_names:
                continue
            notices = (
                sub_floor_totals.setdefault(column, {})
                if sub_floor_totals is not None and column_seed.strategy in _COUNTING_STRATEGIES
                else None
            )
            masked = mask_column(
                out.column(column),
                column_seed,
                mask_key,
                column=column,
                corpus_record=records.get(column),
                sub_floor_notices=notices,
                table=table_name,
            )
            out = out.set_column(out.schema.get_field_index(column), column, masked)
        return out
    except BaseException:
        del mask_key
        raise


def _single(column: pa.Array | pa.ChunkedArray) -> pa.Array | None:
    """The one array behind `column`, or None when it holds several pieces."""
    if isinstance(column, pa.Array):
        return column
    if column.num_chunks == 1:
        return column.chunk(0)
    return pa.array([], column.type) if column.num_chunks == 0 else None


def _assemble(
    arrays: list[pa.Array | pa.ChunkedArray],
    fields: list[pa.Field],
    source_meta: Mapping[bytes, bytes] | None,
    carried: Collection[str],
) -> pa.RecordBatch | pa.Table:
    """One batch when every column is one array, else a table whose chunks are the pieces.

    The output schema is built here, through the one metadata choke point."""
    schema = attach_output_metadata(pa.schema(fields), source_meta, carried=carried)
    singles = [_single(column) for column in arrays]
    if all(single is not None for single in singles):
        return pa.record_batch(singles, schema=schema)
    return pa.Table.from_arrays(arrays, schema=schema)


def _empty_piece(schema: pa.Schema) -> pa.RecordBatch:
    """One zero-row batch on `schema`, an already-built output schema (all its fields carried)."""
    out = attach_output_metadata(
        pa.schema(list(schema)), schema.metadata, carried=[f.name for f in schema]
    )
    return pa.record_batch([pa.array([], f.type) for f in out], schema=out)


def aligned_pieces(
    raw: pa.RecordBatch, masked: pa.RecordBatch | pa.Table
) -> list[tuple[pa.RecordBatch, pa.RecordBatch]]:
    """Pair each masked piece with the raw rows at the same offset and length.

    The FK staging, vault pairing and key joins read the raw child rows next to the masked ones,
    so they take the pieces as separate batches. An empty input keeps one empty batch."""
    if isinstance(masked, pa.RecordBatch):
        return [(raw, masked)]
    pieces = masked.to_batches() or [_empty_piece(masked.schema)]
    pairs: list[tuple[pa.RecordBatch, pa.RecordBatch]] = []
    start = 0
    for piece in pieces:
        pairs.append((raw.slice(start, piece.num_rows), piece))
        start += piece.num_rows
    return pairs


def _narrow_unmasked(
    batch: pa.RecordBatch,
    arrays: list[pa.Array | pa.ChunkedArray],
    fields: list[pa.Field],
    touched: Iterable[str],
    widths: dict[str, TextWidthState],
    fixed_schema: bool = False,
) -> pa.RecordBatch | pa.Table:
    """Narrow the `large_string` columns the plan does not mask, then rebuild the batch."""
    skip = set(touched)
    for idx, field in enumerate(batch.schema):
        if field.name in skip or not pa.types.is_large_string(field.type):
            continue
        state = widths.setdefault(field.name, TextWidthState(fixed=fixed_schema))
        # An untouched column is still the batch's own array.
        narrowed = narrow_passthrough(batch.column(idx), state)
        arrays[idx] = narrowed
        fields[idx] = field.with_type(narrowed.type)
    carried = [f.name for f in batch.schema if f.name not in skip]
    return _assemble(arrays, fields, batch.schema.metadata, carried)


def mask_batch(
    plan: Plan,
    table_name: str,
    batch: pa.RecordBatch,
    *,
    skip_columns: frozenset[str] = frozenset(),
    mask_key: bytes | None = None,
    code_set_corpus_records: dict[str, _CorpusRecord] | None = None,
    sub_floor_totals: dict[str, dict[str, int]] | None = None,
    hash_plan: TableHashPlan | None = None,
    text_widths: dict[str, TextWidthState] | None = None,
    fixed_schema: bool = False,
) -> pa.RecordBatch | pa.Table:
    """Mask one RecordBatch's non-FK columns per the plan.

    The result is a RecordBatch while every masked column is one array. A text column that came
    back in several pieces gives a Table of the same rows, whose batches (`aligned_pieces`) are
    the aligned pieces; no piece is combined into one 32-bit-offset array.

    Byte-identical to the corresponding row-slice of the whole-table mask (the
    kernels are per-value deterministic), with one exception: an all-null
    batch under a redact strategy emits a null-typed column where the
    whole-table slice carries the `redact_with` type. A fixed-schema consumer
    then fails loudly (ArrowInvalid) rather than corrupts; reconciling that
    schema is the streaming runner's job, per the module docstring.
    `skip_columns` carries the FK child columns whose replacement belongs to
    the join, not the mask.

    `mask_key` is as for `mask_table`: None means the job seed, for `hash` and unkeyed columns
    only, and any other keyed column is refused with `KeyedStrategyRequiresSecret`.

    `code_set_corpus_records` (the remediation for masking/evidence version
    divergence), keyed by column name: the pinned `_CorpusRecord`
    a `code_set` column should mask off. The runner resolves this ONCE per
    table, before the first batch streams, and passes the SAME dict to every
    `mask_batch` call for that table -- without it, a customer corpus file
    replaced mid-stream could make a later batch mask off a different corpus
    version than an earlier one, or than the evidence stamped once per table.
    `None` (the default) falls back to a fresh per-value resolve per batch,
    matching pre-fix behavior.

    `sub_floor_totals`: same accumulator as `mask_table`
    above, but here the whole point is cross-BATCH aggregation -- the runner
    creates ONE dict per table, passes it to every `mask_batch` call for that
    table, and emits the aggregate warning once the whole stream is consumed.

    `hash_plan` carries the table's per-column hash decisions (resolved once before
    the first batch); `None` leaves every hash column on the Python kernel unrecorded.

    `text_widths` holds the table's width state per pass-through text column, shared by every
    batch of the table so a later unsplittable value promotes the column (no state: each call
    narrows on its own). A `large_string` column no strategy touches is narrowed the same way.
    `fixed_schema` is a sink that fixes its schema first: no column narrows, so none needs a split.
    """
    try:
        widths = text_widths if text_widths is not None else {}
        seed = table_seed(plan, table_name)
        if seed is None:
            if not any(pa.types.is_large_string(f.type) for f in batch.schema):
                return batch
            return _narrow_unmasked(
                batch, list(batch.columns), list(batch.schema), (), widths, fixed_schema
            )
        mask_key = mask_key if mask_key is not None else plan.seed_envelope.job_seed
        records = code_set_corpus_records or {}
        fields = list(batch.schema)
        arrays: list[pa.Array | pa.ChunkedArray] = list(batch.columns)
        for column, column_seed in seed.per_column:
            if column in skip_columns:
                continue
            hash_kernel = (
                hash_plan.kernel_for(column, batch)
                if hash_plan is not None and column_seed.strategy == "hash"
                else None
            )
            categorical_native = (
                hash_plan.categorical_for(column, batch)
                if hash_plan is not None and column_seed.strategy == "categorical"
                else None
            )
            bucket_native = (
                hash_plan.bucket_for(column, batch)
                if hash_plan is not None and column_seed.strategy == "bucket_perturb"
                else None
            )
            fpe_native = (
                hash_plan.fpe_for(column, batch)
                if hash_plan is not None and column_seed.strategy == "fpe"
                else None
            )
            text_redact_native = (
                hash_plan.text_redact_for(column, batch)
                if hash_plan is not None and column_seed.strategy == "text_redact"
                else None
            )
            text_mask_native = (
                hash_plan.text_mask_for(column, batch)
                if hash_plan is not None and column_seed.strategy == "text_mask"
                else None
            )
            faker_native = (
                hash_plan.faker_for(column, batch)
                if hash_plan is not None and column_seed.strategy == "faker"
                else None
            )
            idx = batch.schema.get_field_index(column)
            if idx < 0:
                continue
            notices = (
                sub_floor_totals.setdefault(column, {})
                if sub_floor_totals is not None and column_seed.strategy in _COUNTING_STRATEGIES
                else None
            )
            masked = mask_column(
                arrays[idx],
                column_seed,
                mask_key,
                column=column,
                corpus_record=records.get(column),
                sub_floor_notices=notices,
                hash_kernel=hash_kernel,
                categorical_native=categorical_native,
                bucket_native=bucket_native,
                fpe_native=fpe_native,
                text_redact_native=text_redact_native,
                text_mask_native=text_mask_native,
                faker_native=faker_native,
                text_width=(
                    widths.setdefault(column, TextWidthState(fixed=fixed_schema))
                    if column_seed.strategy == "passthrough"
                    else None
                ),
                table=table_name,
            )
            arrays[idx] = masked
            # Same field semantics as Table.set_column with a bare name: the field
            # type follows the masked array, prior field metadata is not carried.
            fields[idx] = pa.field(column, masked.type)
        touched = {column for column, _ in seed.per_column} | set(skip_columns)
        return _narrow_unmasked(batch, arrays, fields, touched, widths, fixed_schema)
    except BaseException:
        del mask_key
        raise


__all__ = [
    "aligned_pieces",
    "mask_batch",
    "mask_column",
    "mask_table",
    "masked_output_type",
    "table_seed",
    "truncate_params",
]
