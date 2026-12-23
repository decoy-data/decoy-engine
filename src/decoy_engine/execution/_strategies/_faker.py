"""faker strategy (engine-v2 S9): pool-backed value generation.

Re-keyed onto S5 (NOT the legacy V1 derive_key/seed:int path). Determinism is
the pool path (S9 spec §8 path #2): build/fetch a `ValuePool` for the provider
via `PoolBuilder`, then select from it. Three selections exist:

- Deterministic: the VECTORIZED `PoolSampler.sample(...)` called ONCE for the whole
  column. Its deterministic branch does the per-row
  `derive_index(mask_key, namespace, _canonicalize_source(src), pool_size)` with null
  preservation internally. Calling it once (not `PoolAdapter.generate` per row) is what
  keeps the >=10x Faker performance gate reachable.
- Non-deterministic REUSE: position-keyed on `job_seed` (`_faker_positional`). Row `g`
  draws `pool.values[derive_index(job_seed, selection_namespace, encode_int(g), size)]`,
  where `g` is the row's ordinal in the frame this handler receives plus `ctx.row_offset`.
  The source value is ignored.
- Non-deterministic UNIQUE / MATCH / SCALE: `PoolSampler.sample` with `default_rng` off
  `job_seed`. These need whole-column state, so they stay one numpy stream per column.

The pool is built identically in every mode (the selection namespace never reaches the
build). Source nulls are preserved in all of them.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from decoy_engine._execution_error import source_column_unrepresentable
from decoy_engine._opaque import OpaqueBox
from decoy_engine.execution._adapter import (
    StrategyContext,
    StrategyOption,
    option,
    provider_config_to_dict,
)
from decoy_engine.execution._strategies._faker_positional import (
    computed_mask_draw,
    positional_pool_indices,
    resolve_selection_namespace,
)
from decoy_engine.generation.pool import (
    CardinalityMode,
    ComputedDrawSpec,
    DrawRefusal,
    PoolBuilder,
    PoolSampler,
    ValuePool,
    draw_kwargs,
    parse_computed_draw,
)
from decoy_engine.generation.pool._events import QualityWarning
from decoy_engine.generation.pool._identity import (
    DEFAULT_POOL_SCALE,
    pool_namespace,
    resolve_faker_pool_identity,
)
from decoy_engine.internal.exact_values import pool_picks, produced_array
from decoy_engine.internal.pandas_compat import arrow_to_series, exact_int_types_mapper
from decoy_engine.plan._types import ColumnSeed


def _computed_spec(
    ctx: StrategyContext, plan: ColumnSeed, cfg: dict[str, Any]
) -> ComputedDrawSpec | None:
    """The computed draw for this column, or None when its provider draws from a pool.

    Compile refuses out-of-contract arguments, so a refusal here is a hand-built plan."""
    if plan.provider is None:
        return None
    # Local import: the native package imports the strategy catalog (see `_run_computed`).
    from decoy_engine.execution.native._provider_class import resolve_faker_variant

    variant = resolve_faker_variant(plan.provider, cfg, ctx.registry)
    if variant.kind == "pool":
        return None
    if variant.spec is None:
        # A computed binding the engine has no descriptor for, or arguments outside its contract.
        found = parse_computed_draw("mask", plan.provider, draw_kwargs(cfg))
        reason = found.kind if isinstance(found, DrawRefusal) else "unknown"
        raise ValueError(f"computed draw arguments are outside the contract ({reason})")
    return variant.spec


def _arrow_to_column(drawn: pa.Array) -> Any:
    """The drawn Arrow values as a column array that keeps their type.

    An integer draw keeps its declared width: a NumPy array without a null, the nullable array of
    that width with one (an all-null draw is still an integer column). Another type with a null
    stays objects (a numpy column cannot hold None)."""
    if pa.types.is_integer(drawn.type):
        if not drawn.null_count:
            return produced_array(np.asarray(drawn.to_numpy(zero_copy_only=False)))
        series = arrow_to_series(
            drawn,
            on_unrepresentable=source_column_unrepresentable(),
            types_mapper=exact_int_types_mapper,
        )
        return produced_array(series)
    if drawn.null_count and not (pa.types.is_string(drawn.type)):
        return np.array(drawn.to_pylist(), dtype=object)
    return np.asarray(drawn.to_numpy(zero_copy_only=False))


class FakerStrategyHandler:
    """Pool-backed masking via PoolBuilder + the vectorized PoolSampler."""

    name: str = "faker"
    namespace_required: bool = True
    join_safe: bool = False
    wizard_options: tuple[StrategyOption, ...] = (
        option("provider", "str", "person_first_name", required=True, location="column"),
        option("deterministic", "bool", True, location="column"),
    )
    offer_in_wizard: bool = True

    def _run_computed(
        self,
        df: pd.DataFrame,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
        spec: ComputedDrawSpec,
        mode: CardinalityMode,
    ) -> pd.DataFrame:
        """A computed provider: no pool, the value is drawn from the key (see `computed_mask_draw`)."""
        if mode is not CardinalityMode.REUSE:
            raise ValueError(f"computed draw on column {column!r} needs cardinality_mode reuse")
        if plan.deterministic and plan.namespace is None:
            raise ValueError(f"deterministic computed draw on column {column!r} has no namespace")
        namespace = (
            plan.namespace
            if plan.deterministic and plan.namespace is not None
            else resolve_selection_namespace(ctx, column, plan.namespace)
        )
        # SEQ native seam: an admitted exact-string draw runs on the sequential kernels; every
        # computed column is offered so a declined one books the rows pandas draws.
        seq = getattr(ctx, "seq_native", None)
        if seq is not None:
            # Local import: the seam pulls in the native-ops/plan chain (see `_group_key`).
            from decoy_engine.execution.sequential import computed_faker_column

            picked = computed_faker_column(seq, ctx, df, column, plan, spec)
            if picked is not None:
                df[column] = picked
                return df
        drawn = computed_mask_draw(
            df[column],
            spec=spec,
            mode="deterministic" if plan.deterministic else "positional",
            seed=ctx.mask_key if plan.deterministic else ctx.job_seed,
            namespace=namespace,
            row_offset=ctx.row_offset,
            gate_positions=getattr(ctx, "gate_positions", None),
            table=getattr(ctx, "current_table", None) or None,
            column=column,
        )
        df[column] = _arrow_to_column(drawn)
        return df

    def run(
        self,
        df: pd.DataFrame,
        column: str,
        plan: ColumnSeed,
        ctx: StrategyContext,
    ) -> tuple[pd.DataFrame, list[QualityWarning]]:
        if plan.provider is None:
            # A faker strategy without a provider is an invalid plan that
            # validation should have rejected; guard so the type is concrete
            # and the failure is named rather than a None reaching PoolBuilder.
            raise ValueError(f"faker strategy on column {column!r} has no provider")
        source = df[column]
        n = len(source)
        cfg = provider_config_to_dict(plan.provider_config)
        scale = plan.scale if plan.scale is not None else DEFAULT_POOL_SCALE
        mode = CardinalityMode(plan.cardinality_mode)
        positional = not plan.deterministic and mode is CardinalityMode.REUSE
        computed = _computed_spec(ctx, plan, cfg)
        if computed is not None:
            return self._run_computed(df, column, plan, ctx, computed, mode), []
        # Fail before the pool build when the draw cannot be keyed.
        selection_namespace = (
            resolve_selection_namespace(ctx, column, plan.namespace) if positional else ""
        )

        # Consult ctx.pool_cache before building. Safe for byte parity:
        # the build is RNG-seeded by the identity's pool_seed (S5 F2), so
        # a cached pool and a rebuilt pool of the same identity are
        # value-identical (S5 F1 established the identity_for cheap
        # lookup for exactly this reason). Chunked execution pre-warms
        # the cache so every chunk reuses one pool instead of rebuilding.
        # `resolve_faker_pool_identity` (Phase 3 Task 3.1 HIGH 1) is the ONE
        # place this pool_size/locale/build_config split lives, shared with
        # the native chunked route so the two sides cannot compute different
        # identities for the same column.
        builder = PoolBuilder(ctx.registry)
        built_under = pool_namespace(plan.namespace, deterministic=plan.deterministic)
        pool_size, locale, build_config, identity, build_box = resolve_faker_pool_identity(
            builder=builder,
            provider=plan.provider,
            plan_pool_size=plan.pool_size,
            namespace=built_under,
            job_seed=ctx.job_seed,
            key_box=OpaqueBox(ctx.mask_key),
            deterministic=plan.deterministic,
            cfg=cfg,
        )
        cached = ctx.pool_cache.get(identity)
        pool = cached if isinstance(cached, ValuePool) else None
        if pool is None:
            pool = builder.build(
                provider=plan.provider,
                size=pool_size,
                job_seed=build_box.item(0),
                locale=locale,
                config=build_config,
                namespace=built_under,
            )
            ctx.pool_cache.put(pool)
        # Admission, not this call site, decides which legs are native (deterministic REUSE and
        # positional REUSE). Every column is still offered so a declined one books the rows
        # Python masks, and falls through to the assembly below with the pool already cached.
        seq = getattr(ctx, "seq_native", None)
        if seq is not None:
            picked = seq.faker_column(ctx, df, column, plan, pool)
            if picked is not None:
                df[column] = picked
                return df, []
        na_mask = source.isna().to_numpy()
        if positional:
            # Job-seed keyed: non-deterministic mode generates fresh synthetic values and
            # never re-identifies a source value, so it stays off the secret-derived key.
            idx = positional_pool_indices(
                n,
                row_offset=ctx.row_offset,
                job_seed=ctx.job_seed,
                namespace=selection_namespace,
                pool_size=pool.size,
                site="mask.faker_nondeterministic",
                gate_positions=getattr(ctx, "gate_positions", None),
            )
            df[column] = pool_picks(pool.values, lambda values: values[idx], na_mask)
            return df, []

        # Pool BUILD seed: `build_box` (the mask key for a value-keyed rule, `job_seed`
        # otherwise). The deterministic SELECTION from a real source value keys on mask_key. The whole-column non-deterministic modes ignore `source` values
        # for the draw and generate off job_seed (generation, not a re-identification
        # surface).
        select_seed = ctx.mask_key if plan.deterministic else ctx.job_seed

        def draw(values: np.ndarray[Any, Any]) -> pd.Series:
            # An integer pool is sampled in the form its picks stay exact in (see `pool_picks`);
            # the Arrow form is dropped so no gather reads the original cells instead.
            view = pool
            if values is not pool.values:
                view = replace(pool, values=values, arrow=None)
                # The view holds the same integers in the same slots, so the pool's prepared
                # own-value set is exact for it. No general `replace` may assume that.
                object.__setattr__(view, "own_value_set", pool.own_value_set)
            return PoolSampler().sample(
                view,
                n,
                mode=mode,
                seed=select_seed,
                source=source,
                namespace=plan.namespace,
                deterministic=plan.deterministic,
                scale=scale,
                table=getattr(ctx, "current_table", None) or None,
                column=column,
            )

        df[column] = pool_picks(pool.values, draw, na_mask)
        return df, []
