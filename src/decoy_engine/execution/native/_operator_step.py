"""The one kernel step per native operator, shared by both routes.

Given an operator's resolved parameters and a source, `run_kernel_step` calls the compiled
kernel and reports whether one ran. The unified full-frame route (`physical/_shadow_operators`)
and the chunked route (`_chunk_masking`) both call it, so kernel-argument assembly, the
`namespace or ""` rule and the `derive_calls` reduction exist once. Route contracts stay in the
adapters: evidence flags, companion-unavailable handling, row-error shaping and null casts.

The step never catches `CryptoExtensionUnavailableError`, never touches evidence and never
checks a route precondition. Its index-kernel guards are defensive duplicates of the adapters'.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine._arrow_types import array_chunks, combine_text, join_text_parts, scatter_text
from decoy_engine._opaque import OpaqueBox
from decoy_engine.execution._operator_registry import (
    RUST_COMPANION,
    RUST_POOL_SELECT,
)
from decoy_engine.execution.keys import step_is_keyed, strategy_key
from decoy_engine.execution.native._bucket_perturb_ext import native_bucket_perturb
from decoy_engine.execution.native._categorical_ext import (
    native_categorical,
    native_categorical_positional,
)
from decoy_engine.execution.native._date_shift_ext import native_date_shift, partition_of_source
from decoy_engine.execution.native._fpe_ext import native_fpe
from decoy_engine.execution.native._fpe_route import fpe_config_from_params
from decoy_engine.execution.native._group_key_kernel import native_group_key
from decoy_engine.execution.native._kernels_keyed import native_keyed_hash
from decoy_engine.execution.native._kernels_scalar import (
    native_bucketize,
    native_passthrough,
    native_redact,
    native_text_mask,
    native_top_code,
    native_truncate,
    splice_text_redact,
)
from decoy_engine.execution.native._operator_params import (
    BucketizeParams,
    BucketPerturbParams,
    CategoricalParams,
    ComputedDrawSource,
    DateShiftParams,
    FakerParams,
    FpeParams,
    GroupKeyParams,
    HashParams,
    OperatorParams,
    PassthroughParams,
    RedactParams,
    StepResult,
    TextMaskParams,
    TextRedactParams,
    TopCodeParams,
    TruncateParams,
    arrow_backend,
    derive_result,
    text_backend,
)
from decoy_engine.execution.native.draw import _faker_array
from decoy_engine.kernel import SparseLabels
from decoy_engine.providers_v2 import FAMILY_UUID

if TYPE_CHECKING:
    from decoy_engine.execution.native._group_key_ext import RawHexDerivationKernel
    from decoy_engine.execution.native._index_ext import IndexDerivationKernel
    from decoy_engine.generation.pool import ValuePool

__all__ = [
    "StepResult",
    "run_kernel_step",
    "run_kernel_step_masked",
]


def _index_kernel_for(
    params: OperatorParams, index_kernel: IndexDerivationKernel | None
) -> IndexDerivationKernel:
    if index_kernel is None:  # pragma: no cover - admission implies a loaded kernel
        raise AssertionError(
            f"{type(params).__name__} reached the kernel step with no index_kernel; "
            "preflight's index probe should have loaded one for any admitted node."
        )
    return index_kernel


def _draw_owed(source: pa.Array | pa.ChunkedArray, *, always: bool) -> bool:
    """Whether a faker draw owes a kernel call for the input it was handed.

    The input is what reached the draw after any `when` selection. A position-keyed draw and a
    computed uuid hash every row, null or not, so each owes a call for any nonempty input. A
    source-keyed pool or choice draw owes one only when the input has a valid row."""
    if len(source) == 0:
        return False
    return always or source.null_count < len(source)


def _faker_result(
    out: pa.Array,
    calls: list[int],
    backend: str,
    *,
    pool_selected: bool,
    source: pa.Array | pa.ChunkedArray,
    always: bool,
) -> StepResult:
    """A faker step's result, booked from the kernel invocations the draw itself completed.

    No completed call is an idle step, and it is valid only when the batch owed none (see
    `_draw_owed`): it names no backend and counts as no selection, so it never erases what an
    earlier chunk observed. An owed draw that completed no call is a skipped draw, and it fails
    closed here at the kernel boundary, batch by batch, so a later skip cannot hide behind an
    earlier good call."""
    if calls:
        return StepResult(out, backend, pool_selected=pool_selected)
    if _draw_owed(source, always=always):
        raise AssertionError(
            "a faker draw owed a kernel call for its input and completed none; "
            "the draw was skipped."
        )
    return StepResult(out, None, idle=True, nothing_owed=True)


# The strategy each operator's parameters belong to: the name its key is chosen by.
_STRATEGY_OF: dict[type, str] = {
    PassthroughParams: "passthrough",
    RedactParams: "redact",
    TruncateParams: "truncate",
    TextRedactParams: "text_redact",
    TextMaskParams: "text_mask",
    HashParams: "hash",
    FakerParams: "faker",
    CategoricalParams: "categorical",
    BucketPerturbParams: "bucket_perturb",
    GroupKeyParams: "group_key",
    DateShiftParams: "date_shift",
    FpeParams: "fpe",
    BucketizeParams: "bucketize",
    TopCodeParams: "top_code",
}


def run_kernel_step(
    params: OperatorParams,
    source: pa.Array | pa.ChunkedArray,
    *,
    mask_key: bytes | None,
    native_threads: int | None,
    index_kernel: IndexDerivationKernel | None = None,
    raw_hex_kernel: RawHexDerivationKernel | None = None,
    pool: ValuePool | ComputedDrawSource | None = None,
    sibling: pa.Table | None = None,
    row_offset: int = 0,
    job_seed: bytes | None = None,
    missing_mask: pa.Array | None = None,
    gate_positions: np.ndarray[Any, Any] | None = None,
    table: str = "",
    column: str = "",
    nan_labels: SparseLabels | None = None,
    fixed_text: bool = False,
) -> StepResult:
    """Run one operator's compiled kernel over `source` and name the backend that ran.

    `fixed_text` is set only by the masked step for a gated categorical: its labels come back as
    `string` pieces that each fit 32-bit offsets (a `ChunkedArray` when they do not fit one).

    `table` and `column` name the source for a date refusal (date_shift, bucket_perturb).
    `sibling` is group_key's input (the single-column slice of its group_by column) and
    `source` is ignored for it. `row_offset` only matters to the position-keyed categorical and
    the position-keyed faker, which also keys on `job_seed` (never `mask_key`) and reads
    `missing_mask` for which rows are null. `gate_positions` is set only by the masked step
    (`run_kernel_step_masked`) for a `when:` gate: the selected subset's full-table positions,
    which the two positional kernels key on so a selected row reproduces the d-1 oracle's draw.
    `raw_hex_kernel=None` lets group_key load its own, which the unified route relies on as
    its one companion probe. The backend for bucket_perturb, group_key and date_shift is each
    kernel's own `derive_calls` total, and those kernels disagree on purpose: group_key counts
    any non-empty sibling (a null cell is stringified and hashed), date_shift and
    bucket_perturb only chunks with a parseable value.
    """
    try:
        if mask_key is not None:
            name = _STRATEGY_OF[type(params)]
            keyed = step_is_keyed(name, positional=getattr(params, "positional", False))
            # The namespace the config bound; group_key's own draw namespace is built here.
            configured = getattr(params, "configured_namespace", getattr(params, "namespace", None))
            mask_key = strategy_key(mask_key, name, keyed=keyed, namespace=configured)
        if isinstance(params, PassthroughParams):
            return StepResult(native_passthrough(source), None)
        if isinstance(params, BucketizeParams):
            b = native_bucketize(source, params, nan_labels)
            return StepResult(b.labels, arrow_backend(source), tuple(b.exit_positions.to_pylist()))
        if isinstance(params, TopCodeParams):
            t = native_top_code(source, params, nan_labels)
            return StepResult(
                t.labels,
                arrow_backend(source),
                top_code_counts=(t.over_count, t.under_count),
            )
        if isinstance(params, RedactParams):
            return StepResult(
                native_redact(source, redact_with=params.redact_with), arrow_backend(source)
            )
        if isinstance(params, TruncateParams):
            out = native_truncate(
                source, length=params.length, keep=params.keep, mask_char=params.mask_char
            )
            return StepResult(out, arrow_backend(source))
        if isinstance(params, TextRedactParams):
            out, spliced = splice_text_redact(
                source,
                detectors=params.detectors,
                token=params.token,
                label_token=params.label_token,
            )
            return StepResult(out, text_backend(source, spliced))
        if isinstance(params, TextMaskParams):
            out, notices, spliced = native_text_mask(
                source,
                mask_key=mask_key,
                column=params.column,
                detectors=params.detectors,
                per_detector_strategy=dict(params.per_detector_strategy),
                unmatched_span_policy=params.unmatched_span_policy,
                token=params.token,
                date_shift_bounds=params.date_shift_bounds,
                sub_floor_span_policy=params.sub_floor_span_policy,
            )
            return StepResult(out, text_backend(source, spliced), text_mask_notices=notices)
        if isinstance(params, HashParams):
            # native_keyed_hash never falls back to the pure-Python reference
            # (see _kernels_keyed.py); a successful call IS the compiled kernel.
            out = native_keyed_hash(
                source,
                mask_key=mask_key,
                namespace=params.namespace,
                truncate=params.truncate,
                native_threads=native_threads,
            )
            return StepResult(out, RUST_COMPANION)
        if isinstance(params, FpeParams):
            # native_fpe loads its own compiled FF1 kernel (fail-closed), like native_keyed_hash;
            # a successful call IS the compiled kernel. The per-row errors ride the StepResult's own
            # fpe channel, and each route maps a non-empty set to the fail-closed StrategyError kill.
            result = native_fpe(
                source,
                mask_key=mask_key,
                namespace=params.namespace,
                tweak_column=params.tweak_column,
                config=fpe_config_from_params(params),
                forward=True,
                native_threads=native_threads,
            )
            return StepResult(result.values, RUST_COMPANION, fpe_errors=result.errors)
        if isinstance(pool, ComputedDrawSource):
            if not isinstance(params, FakerParams):  # pragma: no cover - only faker has a source
                raise AssertionError("a computed draw source reached a non-faker operator.")
            from decoy_engine.execution.native.draw import computed_faker_step  # cycle

            calls: list[int] = []
            out = computed_faker_step(
                params,
                source,
                pool,
                keys=OpaqueBox(mask_key, job_seed),
                row_offset=row_offset,
                gate_positions=gate_positions,
                index_kernel=_index_kernel_for(params, index_kernel),
                native_threads=native_threads,
                kernel_calls=calls,
            )
            return _faker_result(
                out,
                calls,
                RUST_COMPANION,
                pool_selected=False,
                source=source,
                always=params.positional or pool.spec.family == FAMILY_UUID,
            )
        if isinstance(params, FakerParams) and params.positional:
            if pool is None or job_seed is None or params.selection_namespace is None:
                # The unified route never builds positional params, and the chunked adapter passes
                # the pool and the job seed for every admitted column.
                raise AssertionError(
                    "positional FakerParams reached the kernel step with no pool, job_seed or "
                    "selection namespace."
                )
            if len(source) == 0:
                return StepResult(pa.array([], pa.string()), None, idle=True, nothing_owed=True)
            calls = []
            out = _faker_array.sample_faker_array_positional(
                source,
                pool=pool,
                row_offset=row_offset,
                job_seed=job_seed,
                namespace=params.selection_namespace,
                index_kernel=_index_kernel_for(params, index_kernel),
                native_threads=native_threads,
                missing_mask=missing_mask,
                gate_positions=gate_positions,
                site="mask.faker_nondeterministic",
                kernel_calls=calls,
            )
            # The index kernel is the companion's; the draw is also a pool selection.
            return _faker_result(
                out, calls, RUST_COMPANION, pool_selected=True, source=source, always=True
            )
        if isinstance(params, FakerParams):
            if (
                params.namespace is None or pool is None
            ):  # pragma: no cover - admission requires both
                raise AssertionError(
                    "FakerParams reached the kernel step with no namespace or pool."
                )
            calls = []
            out = _faker_array.sample_faker_array(
                source,
                pool=pool,
                namespace=params.namespace,
                mask_key=mask_key,
                index_kernel=_index_kernel_for(params, index_kernel),
                native_threads=native_threads,
                kernel_calls=calls,
            )
            return _faker_result(
                out, calls, RUST_POOL_SELECT, pool_selected=True, source=source, always=False
            )
        if isinstance(params, CategoricalParams):
            kernel = _index_kernel_for(params, index_kernel)
            prepared = params.prepared
            # Only a gated call names the width contract, so an ungated call passes what it always did.
            gated_width: dict[str, Any] = {"fixed_text": True} if fixed_text else {}
            if not prepared.positional:
                out = native_categorical(
                    source,
                    categories=prepared.categories,
                    cdf=prepared.cdf,
                    mask_key=mask_key,
                    namespace=params.namespace or "",
                    index_kernel=kernel,
                    native_threads=native_threads,
                    **gated_width,
                )
                return StepResult(out, RUST_COMPANION)
            if len(source) == 0:
                return StepResult(pa.array([], pa.string()), None, idle=True)
            out = native_categorical_positional(
                source,
                row_offset=row_offset,
                categories=prepared.categories,
                cdf=prepared.cdf,
                mask_key=mask_key,
                namespace=params.namespace or "",
                index_kernel=kernel,
                native_threads=native_threads,
                gate_positions=gate_positions,
                **gated_width,
            )
            return StepResult(out, RUST_COMPANION)
        derive_calls: list[int] = []
        if isinstance(params, BucketPerturbParams):
            partition = partition_of_source(params.domain, source, table=table, column=column)
            out, positions = native_bucket_perturb(
                partition=partition,
                mask_key=mask_key,
                namespace=params.namespace or "",
                index_kernel=_index_kernel_for(params, index_kernel),
                native_threads=native_threads,
                derive_calls=derive_calls,
            )
            return derive_result(
                out, derive_calls, positions, preserved_rows=partition.sentinel_count
            )
        if isinstance(params, GroupKeyParams):
            if sibling is None:  # pragma: no cover - the caller slices the sibling for group_key
                raise AssertionError("GroupKeyParams reached the kernel step with no sibling.")
            out = native_group_key(
                sibling,
                length=params.length,
                prefix=params.prefix,
                mask_key=mask_key,
                namespace=params.namespace,
                native_threads=native_threads,
                raw_hex_kernel=raw_hex_kernel,
                derive_calls=derive_calls,
            )
            return derive_result(out, derive_calls)
        if not isinstance(params, DateShiftParams):
            raise AssertionError(f"no native kernel step for {type(params).__name__}")
        partition = partition_of_source(params.domain, source, table=table, column=column)
        out, positions = native_date_shift(
            partition=partition,
            mask_key=mask_key,
            namespace=params.namespace or "",
            index_kernel=_index_kernel_for(params, index_kernel),
            native_threads=native_threads,
            derive_calls=derive_calls,
        )
        return derive_result(out, derive_calls, positions, preserved_rows=partition.sentinel_count)
    except BaseException:
        del job_seed, mask_key
        raise


def _single_array(source: pa.Array | pa.ChunkedArray) -> pa.Array:
    return source.combine_chunks() if isinstance(source, pa.ChunkedArray) else source


def run_kernel_step_masked(
    params: OperatorParams,
    source: pa.Array | pa.ChunkedArray,
    mask: pa.Array,
    *,
    mask_key: bytes | None,
    native_threads: int | None,
    index_kernel: IndexDerivationKernel | None = None,
    pool: ValuePool | ComputedDrawSource | None = None,
    row_offset: int = 0,
    job_seed: bytes | None = None,
    missing_mask: pa.Array | None = None,
    table: str = "",
    column: str = "",
) -> StepResult:
    """`run_kernel_step` for a `when:` column: only the rows `mask` selects take the masked value.

    `mask` is a non-null boolean array over `source`. With no selected row the kernel is not
    called and `source` comes back unchanged with no backend, so the adapter counts nothing
    and credits no compiled backend for the chunk. Otherwise the kernel runs over the selected
    rows only and their outputs are scattered back into place, so the cost follows selectivity.
    For the value-keyed operators over a string source (hash, redact, truncate, deterministic
    categorical, text_redact, bucket_perturb, date_shift) that equals the oracle's run on the
    selected subset plus its write-back, row by row, because each row's output depends only on
    that row's value and the config. Unselected rows, nulls included, keep their source value.

    For the two position-keyed operators (seeded categorical, non-deterministic REUSE faker over
    a string source) `selected = flatnonzero(mask)` is the one array that is both the format-error
    rebase and the gate positions (C8-iii-d-2): the key of selected local row `i` is
    `row_offset + selected[i]`, that row's full-table number, so a selected row's draw equals the
    d-1 full-frame oracle's. `pool`, `job_seed` and the filtered `missing_mask` are threaded only
    for the faker; every value-keyed call passes `gate_positions=selected` harmlessly (its kernels
    ignore it). `missing_mask` is the batch's full missing mask, filtered to the subset here so the
    kernel sees the selected rows' missingness.
    """
    try:
        # text_redact and a categorical keep the source chunks: combining them could pass the
        # 32-bit offset limit that the scatter below respects.
        categorical = isinstance(params, CategoricalParams)
        text = isinstance(params, TextRedactParams) or categorical
        plain = source if text else _single_array(source)
        if not (pc.sum(mask).as_py() or 0):  # type: ignore[attr-defined, unused-ignore]
            # One array when the text fits, so the output layout is what it was.
            return StepResult(
                combine_text(plain) if text else plain, None, selected=False, idle=True
            )
        # One kernel call over the whole column, or for a categorical one per source chunk that
        # holds a selected row: the index kernel takes a single array, and a chunk boundary is
        # where a narrow source stops being one array. `first` is the chunk's row in the column,
        # so a positional draw keeps its full-table number.
        spans: list[tuple[pa.Array | pa.ChunkedArray, pa.Array, int]] = [(plain, mask, 0)]
        if categorical:
            spans = []
            first = 0
            for chunk in array_chunks(plain):
                part_mask = mask.slice(first, len(chunk))
                if pc.sum(part_mask).as_py():  # type: ignore[attr-defined, unused-ignore]
                    spans.append((chunk, part_mask, first))
                first += len(chunk)
        results: list[StepResult] = []
        positions: tuple[int, ...] = ()
        for part, part_mask, first in spans:
            selected = np.flatnonzero(part_mask.to_numpy(zero_copy_only=False)) + first
            result = run_kernel_step(
                params,
                pc.filter(part, part_mask),  # type: ignore[attr-defined, unused-ignore]
                mask_key=mask_key,
                native_threads=native_threads,
                index_kernel=index_kernel,
                pool=pool,
                row_offset=row_offset,
                job_seed=job_seed,
                missing_mask=(
                    pc.filter(missing_mask.slice(first, len(part_mask)), part_mask)  # type: ignore[attr-defined, unused-ignore]
                    if missing_mask is not None
                    else None
                ),
                gate_positions=selected,
                table=table,
                column=column,
                fixed_text=categorical,
            )
            # The kernel numbered its errors within the selected subset; callers need chunk positions.
            positions += tuple(int(selected[p]) for p in result.format_error_positions)
            results.append(result)
        result = results[0]
        replacement = join_text_parts([r.out for r in results]) if len(results) > 1 else result.out
        merged = (
            scatter_text(plain, mask, replacement)
            if text
            else pc.replace_with_mask(plain, mask, replacement)  # type: ignore[attr-defined, unused-ignore]
        )
        return StepResult(
            merged,
            result.backend,
            positions,
            preserved_rows=result.preserved_rows,
            idle=result.idle,
            pool_selected=result.pool_selected,
        )
    except BaseException:
        del job_seed, mask_key
        raise
