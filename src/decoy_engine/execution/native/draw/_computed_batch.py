"""One batch of a deterministic computed Faker draw, shared by the sequential and out-of-core routes.

A computed draw (`uuid`, exact-string `random_choice`) has no pool. Its value is the keyed
kernel's output for the source value: the key namespace is the column's plus the provider, a
choice gathers from the element table through the index kernel, and a uuid takes 32 hex digits
from the keyed hash and lays them out as an RFC 9562 version 4 string. The routes differ only in
how they bind their kernels and where their keys come from, so the choice of namespace, the
uuid-or-choice branch and the hash width live here and nowhere else.

`hash_kernel` is the bound compiled hash kernel, or None to use the reference hash, which is
byte-identical (the keyed-derivation known-answer vectors). A route that must not run a
reference declines at admission before it reaches this module.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc

from decoy_engine import reasons
from decoy_engine._opaque import OpaqueBox
from decoy_engine.execution._positional_keys import positional_key_array
from decoy_engine.execution.native._operator_params import ComputedDrawSource, FakerParams
from decoy_engine.execution.native.draw._faker_array import (
    sample_faker_array,
    sample_faker_array_positional,
)
from decoy_engine.generation.pool import (
    ComputedDrawSpec,
    computed_selection_namespace,
    uuid_from_hex,
)
from decoy_engine.kernel import hash_array
from decoy_engine.providers_v2 import FAMILY_UUID

if TYPE_CHECKING:
    from decoy_engine.execution.native._crypto_ext import KeyedDerivationKernel
    from decoy_engine.execution.native._index_ext import IndexDerivationKernel

__all__ = [
    "UUID_HEX_DIGITS",
    "computed_draw_array",
    "computed_faker_step",
    "deterministic_computed_array",
    "keyed_uuid_array",
]

UUID_HEX_DIGITS = 32
_POSITION_CODE = reasons.runtime.COMPUTED_DRAW_POSITION_OUT_OF_DOMAIN


def keyed_uuid_array(
    values: pa.Array | pa.ChunkedArray,
    *,
    key: OpaqueBox,
    namespace: str,
    hash_kernel: KeyedDerivationKernel | None,
    native_threads: int | None,
    kernel_calls: list[int] | None = None,
) -> pa.Array:
    """UUID strings from `values` keyed under the boxed `key` and the selection `namespace`.

    The key arrives in an `OpaqueBox` and is unpacked only inside the call that consumes it, so
    no frame of this function holds the bytes. A null value stays null. `kernel_calls` takes one
    1 for the batch call, as the index draws do."""
    if hash_kernel is None:
        digits = hash_array(values, seed=key.item(0), namespace=namespace, truncate=UUID_HEX_DIGITS)
    else:
        digits = hash_kernel.derive_batch(
            values,
            mask_key=key.item(0),
            namespace=namespace,
            truncate=UUID_HEX_DIGITS,
            native_threads=native_threads,
        )
    # The call counts only once its tokens decode: a malformed token is a kernel fault, not a call.
    uuids = uuid_from_hex(digits)
    if kernel_calls is not None:
        kernel_calls.append(1)
    return uuids


def deterministic_computed_array(
    values: pa.Array | pa.ChunkedArray,
    spec: ComputedDrawSpec,
    *,
    column_namespace: str,
    mask_key: OpaqueBox,
    index_kernel: IndexDerivationKernel,
    hash_kernel: KeyedDerivationKernel | None,
    native_threads: int | None,
    kernel_calls: list[int] | None = None,
) -> pa.Array:
    """The exact-string computed values of one batch, each source value keyed under the boxed key.

    `kernel_calls` collects the completed kernel invocations (see `sample_faker_array`)."""
    namespace = computed_selection_namespace(column_namespace, spec.provider)
    if spec.family == FAMILY_UUID:
        return keyed_uuid_array(
            values,
            key=mask_key,
            namespace=namespace,
            hash_kernel=hash_kernel,
            native_threads=native_threads,
            kernel_calls=kernel_calls,
        )
    return sample_faker_array(
        values,
        pool=spec,
        namespace=namespace,
        mask_key=mask_key.item(0),
        index_kernel=index_kernel,
        native_threads=native_threads,
        kernel_calls=kernel_calls,
    )


def computed_draw_array(
    values: pa.Array | pa.ChunkedArray,
    spec: ComputedDrawSpec,
    *,
    deterministic: bool,
    column_namespace: str,
    selection_namespace: str,
    keys: OpaqueBox,
    row_offset: int,
    gate_positions: np.ndarray[Any, Any] | None,
    index_kernel: IndexDerivationKernel,
    hash_kernel: KeyedDerivationKernel | None,
    native_threads: int | None,
    kernel_calls: list[int] | None = None,
) -> pa.Array:
    """One batch's exact-string computed values, for every route that draws them natively.

    `kernel_calls` collects the completed kernel invocations of the batch (none for an empty one).

    `keys` boxes `(mask_key, job_seed)`; each is unpacked only where it is consumed.

    Deterministic keys each source value under the mask key and `column_namespace` (the draw
    shared with the out-of-core route; the provider wrap happens inside). Positional keys each
    row's full-table number under the job seed; `selection_namespace` arrives already wrapped
    with the provider (`computed_selection_namespace`), because a caller owns the table and
    column defaults that it starts from. A null source stays null; in positional mode a null
    row still consumes its row number. An empty batch returns an empty `string` array and makes
    no kernel call."""
    if len(values) == 0:
        return pa.array([], pa.string())
    if deterministic:
        if keys.item(0) is None:  # pragma: no cover - require_mask_key always resolves a key
            raise AssertionError("deterministic computed draw reached with mask_key=None.")
        return deterministic_computed_array(
            values,
            spec,
            column_namespace=column_namespace,
            mask_key=OpaqueBox(keys.item(0)),
            index_kernel=index_kernel,
            hash_kernel=hash_kernel,
            native_threads=native_threads,
            kernel_calls=kernel_calls,
        )
    if keys.item(1) is None:  # pragma: no cover - the chunked adapter always passes the job seed
        raise AssertionError("positional computed draw reached with job_seed=None.")
    if spec.family != FAMILY_UUID:
        return sample_faker_array_positional(
            values,
            pool=spec,
            row_offset=row_offset,
            job_seed=keys.item(1),
            namespace=selection_namespace,
            index_kernel=index_kernel,
            native_threads=native_threads,
            missing_mask=None,
            gate_positions=gate_positions,
            site="mask.faker_computed_position",
            code=_POSITION_CODE,
            kernel_calls=kernel_calls,
        )
    drawn = keyed_uuid_array(
        positional_key_array(
            row_offset, len(values), code=_POSITION_CODE, gate_positions=gate_positions
        ),
        key=OpaqueBox(keys.item(1)),
        namespace=selection_namespace,
        hash_kernel=hash_kernel,
        native_threads=native_threads,
        kernel_calls=kernel_calls,
    )
    valid = pc.is_valid(values)  # type: ignore[attr-defined, unused-ignore]
    return pc.if_else(valid, drawn, pa.scalar(None, pa.string()))  # type: ignore[attr-defined, unused-ignore]


def computed_faker_step(
    params: FakerParams,
    source: pa.Array | pa.ChunkedArray,
    drawn_from: ComputedDrawSource,
    *,
    keys: OpaqueBox,
    row_offset: int,
    gate_positions: np.ndarray[Any, Any] | None,
    index_kernel: IndexDerivationKernel,
    native_threads: int | None,
    kernel_calls: list[int] | None = None,
) -> pa.Array:
    """`computed_draw_array` for a chunked faker column, with the key namespaces its params give.

    A deterministic column keys on its configured namespace; a position-keyed one keys on its
    selection namespace, wrapped with the provider as every route does."""
    return computed_draw_array(
        source,
        drawn_from.spec,
        deterministic=not params.positional,
        column_namespace=str(params.namespace),
        selection_namespace=computed_selection_namespace(
            params.selection_namespace or "", drawn_from.spec.provider
        ),
        keys=keys,
        row_offset=row_offset,
        gate_positions=gate_positions,
        index_kernel=index_kernel,
        hash_kernel=drawn_from.hash_kernel,
        native_threads=native_threads,
        kernel_calls=kernel_calls,
    )
