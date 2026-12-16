"""Chunked-entry helpers split out of `_chunked_entry` to hold its 700-LOC ceiling.

`resolve_admitted_pools` resolves every faker column's pool before a route is committed;
`prepared_categoricals` prepares the native-admissible categorical columns once per run.
"""

from __future__ import annotations

from typing import Any

from decoy_engine.execution._adapter import provider_config_to_dict
from decoy_engine.execution.native._categorical_prepared import (
    PreparedCategorical,
    prepare_chunked_categoricals,
)
from decoy_engine.execution.native._chunk_masking import (
    _resolve_faker_pools,
    pool_values_are_strings,
    state_key_box,
)
from decoy_engine.execution.native._crypto_ext import (
    CryptoExtensionUnavailableError,
    load_compiled_crypto_kernel,
)
from decoy_engine.execution.native._dispatch import (
    NativePreflight,
    NativeRouteEvidence,
    _downgrade_to_oracle,
)
from decoy_engine.execution.native._operator_params import ComputedDrawSource
from decoy_engine.execution.native._provider_class import resolve_faker_variant
from decoy_engine.execution.native._route_decline_codes import (
    RouteDeclineCode,
    column_decline,
    table_decline,
)
from decoy_engine.execution.native.draw import BoundFakerKernel
from decoy_engine.generation.pool import ValuePool


def resolve_admitted_pools(
    state: Any, preflight: NativePreflight, *, table: str
) -> tuple[NativeRouteEvidence, dict[str, ValuePool | ComputedDrawSource]]:
    """Resolve every faker column's pool once, from the caller's registry, before
    the route is committed; the native loop then uses these same pools.

    A provider whose non-null output is not string-compatible cannot go through
    the string pool the native sampler gathers from, so the table reroutes to the
    oracle with a coded reason instead of failing after admission. The pools stay
    in `state.pool_cache`, so the oracle route's own warm-up is a cache hit.

    A computed draw (uuid, exact-string choice) has no pool: its column gets a
    `ComputedDrawSource` instead, holding the compiled hash kernel when the variant needs one.
    No compiled hash kernel downgrades the table to the oracle, which draws the same bytes.
    """
    decision = preflight.evidence
    plan = state.plan
    table_seed = next((ts for (name, ts) in plan.seed_envelope.per_table if name == table), None)
    if table_seed is None:  # pragma: no cover - admission implies a seed envelope
        raise AssertionError(
            f"native route admitted {table!r} but the compiled plan has no seed envelope for it."
        )
    col_seed_by_name = dict(table_seed.per_column)
    pools = _resolve_faker_pools(
        col_seed_by_name,
        job_seed=plan.seed_envelope.job_seed,
        key_box=state_key_box(state),
        pool_cache=state.pool_cache,
        registry=state.registry,
    )
    sources: dict[str, ValuePool | ComputedDrawSource] = dict(pools)
    # With the index kernel bound, `ready` is False only for a variant that needs the hash kernel.
    bound = BoundFakerKernel.bind(preflight.index_kernel, None)
    for column, seed in col_seed_by_name.items():
        if seed.strategy != "faker":
            continue
        variant = resolve_faker_variant(
            seed.provider, provider_config_to_dict(seed.provider_config), state.registry
        )
        if variant.kind != "computed" or variant.spec is None:
            continue
        hash_kernel = None
        if not bound.ready(variant.spec):
            try:
                hash_kernel = load_compiled_crypto_kernel()
            except CryptoExtensionUnavailableError:
                return (
                    _downgrade_to_oracle(
                        decision,
                        "crypto_extension_unavailable",
                        table_decline(RouteDeclineCode.CRYPTO_EXT_UNAVAILABLE, table),
                    ),
                    {},
                )
        sources[column] = ComputedDrawSource(variant.spec, hash_kernel)
    for column, pool in pools.items():
        if not pool_values_are_strings(pool):
            provider = col_seed_by_name[column].provider
            return (
                _downgrade_to_oracle(
                    decision,
                    f"faker_provider_output_not_string:{column}:{provider}",
                    column_decline(
                        RouteDeclineCode.FAKER_PROVIDER_OUTPUT_NOT_STRING, table, column
                    ),
                ),
                {},
            )
    return decision, sources


def prepared_categoricals(state: Any, *, table: str) -> dict[str, PreparedCategorical]:
    """The native-admissible categorical columns of `table`, prepared once for the run.

    Config-admissible AND a string first-chunk source, whichever route the table takes:
    the output-type pin and the native chunk call read this one result."""
    table_seed = next(
        (ts for (name, ts) in state.plan.seed_envelope.per_table if name == table), None
    )
    if table_seed is None:  # pragma: no cover - a validated mask table always has a seed envelope
        return {}
    return prepare_chunked_categoricals(dict(table_seed.per_column), state.first.schema)
