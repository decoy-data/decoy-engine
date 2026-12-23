"""Faker pool draw entries shared by the native routes.

Both routes select faker values from an already-built pool through the compiled index kernel:
`sample_faker_array` (source-keyed, deterministic reuse) and `sample_faker_array_positional`
(row-position-keyed, non-deterministic reuse). They live in the draw package so every caller
reaches one copy.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa

from decoy_engine import reasons
from decoy_engine.execution._positional_keys import row_positions
from decoy_engine.generation.pool import (
    GenerationError,
    keyed_slots,
    validated_index_array,
    value_set_of,
)

if TYPE_CHECKING:
    from decoy_engine.execution.native._index_ext import IndexDerivationKernel
    from decoy_engine.generation.pool import SelectableValues

__all__ = ["sample_faker_array", "sample_faker_array_positional"]


def sample_faker_array(
    source: pa.Array | pa.ChunkedArray,
    *,
    pool: SelectableValues,
    namespace: str,
    mask_key: bytes | None,
    index_kernel: IndexDerivationKernel,
    native_threads: int | None,
    kernel_calls: list[int] | None = None,
) -> pa.Array:
    """Select one batch's faker values from the already-built `pool` via the
    preflight-verified compiled index kernel (Task 2.3 Phase 3).

    Both routes reach this through `run_kernel_step`, so they run the
    IDENTICAL selection code -- never two independently-written copies that
    could drift. `namespace` is passed explicitly (rather than a `col_seed`
    object) since the unified side has only its resolved parameters, not a
    compiled `ColumnSeed`.

    Reproduces `FakerStrategyHandler.run`'s deterministic-reuse selection for the ONE
    JC-5-admitted variant (`faker_pool_precondition_met` proved `deterministic=True`,
    `cardinality_mode=reuse`, a namespace and a pool_size): `select_seed` is always `mask_key`
    (the DE-02 seam re-keys selection onto the keyed IKM; pool BUILD stays on job_seed,
    resolved once before the chunk loop by `_resolve_faker_pools`).
    `pool_size` is `pool.size`, the pool as actually BUILT, never the compiled config's own
    pool-size value (the build may differ).

    No row receives its own source value: the slots come from `keyed_slots`, which redraws a
    self-pick under `OWN_SUFFIX` over the allowed slots. A batch with no valid row draws nothing.

    `kernel_calls` is the one count of completed kernel invocations: each validated draw appends
    a 1, so a null-only batch adds none and a batch with a redraw adds two. Every caller books
    its `native_calls` and backend evidence from this list, never from a guess.

    One batch call derives every row's pool index; the gather is then a
    null-safe NumPy lookup into `pool.values`, never a per-row Python loop.
    Null handling is POSITIONAL: nulls in `source` restore to `None` at the
    exact same position, never label-aligned (an Arrow column carries no
    label index to misalign with in the first place).
    """
    try:
        if mask_key is None:  # pragma: no cover - require_mask_key never returns None
            raise AssertionError(
                "faker pool selection reached with mask_key=None; require_mask_key "
                "always resolves a concrete key before the native route dispatches."
            )
        col = source.combine_chunks() if isinstance(source, pa.ChunkedArray) else source
        valid = col.is_valid().to_numpy(zero_copy_only=False)
        slots = np.zeros(len(col), dtype=np.int64)
        if valid.any():
            nonnull = col.filter(col.is_valid())

            def _draw(pos: np.ndarray[Any, Any], suffix: str, size: int) -> np.ndarray[Any, Any]:
                raw = index_kernel.derive_index_batch(
                    nonnull.take(pa.array(pos, type=pa.int64())),
                    mask_key=mask_key,
                    namespace=namespace + suffix,
                    pool_size=size,
                    native_threads=native_threads,
                )
                checked = validated_index_array(raw, expected_len=len(pos), pool_size=size)
                if kernel_calls is not None:
                    kernel_calls.append(1)
                return checked.astype(np.int64)

            slots[valid] = keyed_slots(nonnull, value_set_of(pool), draw=_draw)
        return _gather_pool_values(pool, pa.array(slots.astype(np.uint64), type=pa.uint64()), valid)
    except BaseException:
        del mask_key
        raise


def sample_faker_array_positional(
    source: pa.Array | pa.ChunkedArray,
    *,
    pool: SelectableValues,
    row_offset: int,
    job_seed: bytes | None,
    namespace: str,
    index_kernel: IndexDerivationKernel,
    native_threads: int | None,
    site: str,
    missing_mask: pa.Array | None = None,
    gate_positions: np.ndarray[Any, Any] | None = None,
    code: str = reasons.runtime.FAKER_POSITION_OUT_OF_DOMAIN,
    kernel_calls: list[int] | None = None,
) -> pa.Array:
    """Select one batch's non-deterministic REUSE faker values by global row position.

    Row `i` draws `pool.values[prf(job_seed, namespace, site, row_offset + i) mod pool.size]`,
    the oracle's `positional_pool_indices`, so a chunk at any offset reproduces the whole-frame
    draw. `site` is the draw site's key in `POSITIONAL_SITES`. `namespace` is the SELECTION namespace; the pool was built from the
    configured one. The key is `job_seed`, never the secret-derived `mask_key`: this mode
    generates fresh values and does not re-identify a source value.

    Under a `when:` gate the masked step hands only the selected subset and its full-table
    positions as `gate_positions` (C8-iii-d-2), so the key of local row `i` is
    `row_offset + gate_positions[i]` -- that row's full-table number, equal to the d-1 oracle's.

    The keys are a dense `uint64` column, so the index null mask is none; nulls are restored
    from the SOURCE and still consume their ordinal, as the oracle's `na_mask` does.

    `missing_mask` is the oracle's own missingness (see `_faker_null_mask`): pandas decides it from
    the dtype it rebuilds, so it is not always Arrow validity. `None` means Arrow validity, the
    oracle's answer for a string source.

    `code` is the registered runtime code raised for a row number outside the unsigned
    64-bit domain; a computed draw passes its own, as `positional_pool_indices` does.

    `kernel_calls` takes one 1 for the completed, validated kernel invocation, as in
    `sample_faker_array`.
    """
    try:
        if job_seed is None:  # pragma: no cover - the chunked adapter always passes the job seed
            raise AssertionError("positional faker selection reached with job_seed=None.")
        col = source.combine_chunks() if isinstance(source, pa.ChunkedArray) else source
        n = len(col)
        keys = row_positions(row_offset, n, gate_positions, code=code)
        idx = _checked_batch(
            index_kernel.derive_position_index_batch(
                keys,
                root=job_seed,
                namespace=namespace,
                site=site,
                pool_size=pool.size,
                native_threads=native_threads,
            ),
            n=n,
        )
        if idx.null_count:
            # Dense uint64 keys have no nulls, so a null index is a malformed kernel, not data.
            raise GenerationError(
                code=reasons.runtime.INDEX_BATCH_NULL_MASK_MISMATCH,
                message="the positional kernel returned null indices for non-null positions",
            )
        # The whole result is validated, including the indices of rows restored to null below, so
        # a completed call is only counted for a result the pool could actually be indexed with.
        validated_index_array(idx, expected_len=n, pool_size=pool.size)
        if kernel_calls is not None:
            kernel_calls.append(1)
        if missing_mask is None:
            valid = col.is_valid().to_numpy(zero_copy_only=False)
        else:
            if len(missing_mask) != n:  # pragma: no cover - the routes build it from the same rows
                raise AssertionError("positional faker missing mask length differs from the batch")
            valid = ~missing_mask.to_numpy(zero_copy_only=False)
        return _gather_pool_values(pool, idx, valid)
    except BaseException:
        del job_seed
        raise


def _checked_batch(idx: object, *, n: int) -> pa.Array:
    """`idx` as the kernel's uint64 index array of length `n`, or a coded error.

    A malformed compiled (or stub, in tests) kernel must fail HERE, coded and fail-closed,
    never as an uncoded exception. The isinstance/type check comes FIRST: a non-`pa.Array`
    result (a bare list, None) has no `.type`/`.is_valid()`, so probing those (or `len`)
    before confirming the shape would leak an uncoded AttributeError instead of the coded
    error every other malformed shape gets."""
    if not isinstance(idx, pa.Array) or idx.type != pa.uint64():
        got = idx.type if isinstance(idx, pa.Array) else type(idx).__name__
        raise GenerationError(
            code=reasons.runtime.INDEX_BATCH_TYPE_MISMATCH,
            message=f"derive_index_batch returned {got}, expected a uint64 Arrow array",
        )
    if len(idx) != n:
        raise GenerationError(
            code=reasons.runtime.INDEX_BATCH_LENGTH_MISMATCH,
            message=f"derive_index_batch returned {len(idx)} indices for {n} input rows",
        )
    return idx


def _gather_pool_values(pool: SelectableValues, idx: pa.Array, valid: Any) -> pa.Array:
    """The pool values at `idx` where `valid`, null elsewhere.

    A null-safe NumPy gather (no dedup, raw pool order preserved -- pool.values may be gathered
    with repeats): valid selections scatter positionally, null positions stay None."""
    idx_np = idx.fill_null(0).to_numpy(zero_copy_only=False)
    if valid.any() and int(idx_np[valid].max()) >= pool.size:
        raise GenerationError(
            code=reasons.runtime.INDEX_BATCH_OUT_OF_BOUNDS,
            message=(
                f"derive_index_batch returned an index >= pool_size {pool.size}; "
                "refusing to gather from the pool with it"
            ),
        )
    out = np.empty(len(idx_np), dtype=object)
    out[valid] = pool.values[idx_np[valid]]
    out[~valid] = None
    return pa.array(out, type=pa.string())
