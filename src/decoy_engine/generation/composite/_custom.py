"""composite_custom: arbitrary 1-4 column coherent bundle (engine-v2 MG-4).

Declared in YAML as:

    tables:
      t:
        columns:
          - name: a
            strategy: faker
            provider: composite_custom
            coherent_with: [b, c]
            provider_config:
              bundle:
                - {column: a, provider: person_first_name}
                - {column: b, provider: person_last_name}
                - {column: c, provider: person_email}
          - name: b
            strategy: faker
            provider: composite_custom
            coherent_with: [a, c]
            provider_config:
              bundle:
                - {column: a, provider: person_first_name}
                - {column: b, provider: person_last_name}
                - {column: c, provider: person_email}
          - name: c
            strategy: faker
            provider: composite_custom
            coherent_with: [a, b]
            provider_config:
              bundle: ...

The coherent group is the SET (a, b, c). For each source row a SINGLE
`derive(seed, coherent_namespace, frame)` call
returns 32 bytes. The bytes are sub-byte-sliced into 8-byte ranges
that index each slot's pool. ONE draw per row keeps the slots
coupled and re-run-stable.

Constraints:
- Bundle size: 1 to 4 outputs. The 32-byte derive ceiling caps the
  bundle at 4 outputs at 8 bytes each; a fifth would require a
  second `derive` call keyed on `coherent_namespace + "/ext"`.
  Operators needing more columns declare a second composite_custom
  block.
- No nested composites: a bundle item's `provider` must NOT begin
  with `composite_`. Locked at construction time + at plan-compile.
- Statistical independence within a row: the coherence is identity
  stability (same source -> same triple), NOT statistical
  (generating "Alice" does NOT bias toward "alice@email"). For
  shape-coherent outputs, use `composite_person`.

Methodology: mirrors the shared-latent pattern from
composite_name_email (SDV's HMA1-style per the engine-v2 S8 spec).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.determinism import (
    COMPOSITE_SEED_WIDTHS,
    resolve_generation_seed,
    seed_bytes_to_int,
)
from decoy_engine.generation.composite._backend import COMPOSITE_BACKEND
from decoy_engine.generation.composite._bundle_pool import BundlePool
from decoy_engine.generation.composite._errors import CompositeError
from decoy_engine.generation.composite._frames import (
    RowLatents,
    member_inputs_complete,
    member_slots,
)
from decoy_engine.providers_v2._adapter import ProviderSpec

if TYPE_CHECKING:
    from decoy_engine.providers_v2 import ProviderRegistry


_MAX_BUNDLE_SIZE = 4  # 32 bytes / 8 bytes per slot.
_MIN_BUNDLE_SIZE = 1
_POOL_SIZE_MAX = 2**56  # match derive_index's pool_size_overflow ceiling.


class BundleProblem(NamedTuple):
    """What is wrong with a bundle: the plan reason, and the index of the item if it is one item."""

    code: str
    item: int | None = None


BUNDLE_TEXT: Mapping[str, object] = {
    reasons.plan.COMPOSITE_CUSTOM_BUNDLE_SIZE: SafeText.const(
        "The bundle of composite_custom must have 1 to 4 items. Use a second group for more columns."
    ),
    reasons.plan.COMPOSITE_CUSTOM_BUNDLE_ITEM_SHAPE: SafeText.const(
        "An item of a composite_custom bundle must be a mapping, and its column and provider are text."
    ),
    reasons.plan.COMPOSITE_CUSTOM_BUNDLE_ITEM_MISSING_KEYS: SafeText.const(
        "An item of a composite_custom bundle must have a column and a provider."
    ),
    reasons.plan.COMPOSITE_CUSTOM_NO_NESTING: SafeText.const(
        "An item of a composite_custom bundle cannot use a composite provider. Give that composite "
        "a group of its own."
    ),
    reasons.plan.COMPOSITE_CUSTOM_DUPLICATE_COLUMNS: SafeText.const(
        "Two items of a composite_custom bundle write the same column. Give each item its own column."
    ),
}


def bundle_problem(bundle: Sequence[Any]) -> BundleProblem | None:
    """Why `composite_custom` cannot draw `bundle`, or None. The constructor and plan compile both
    ask here. Whether an item's provider exists and has a pool is the registry's answer."""
    if not _MIN_BUNDLE_SIZE <= len(bundle) <= _MAX_BUNDLE_SIZE:
        return BundleProblem(reasons.plan.COMPOSITE_CUSTOM_BUNDLE_SIZE)
    columns: set[str] = set()
    for index, item in enumerate(bundle):
        if not isinstance(item, Mapping):
            return BundleProblem(reasons.plan.COMPOSITE_CUSTOM_BUNDLE_ITEM_SHAPE, index)
        if "column" not in item or "provider" not in item:
            return BundleProblem(reasons.plan.COMPOSITE_CUSTOM_BUNDLE_ITEM_MISSING_KEYS, index)
        column, provider = item["column"], item["provider"]
        if not isinstance(column, str) or not isinstance(provider, str):
            return BundleProblem(reasons.plan.COMPOSITE_CUSTOM_BUNDLE_ITEM_SHAPE, index)
        if provider.startswith("composite_"):
            return BundleProblem(reasons.plan.COMPOSITE_CUSTOM_NO_NESTING, index)
        if column in columns:
            return BundleProblem(reasons.plan.COMPOSITE_CUSTOM_DUPLICATE_COLUMNS, index)
        columns.add(column)
    return None


class CompositeCustom:
    """CompositeGenerator for arbitrary 1-4 column coherent bundles.

    The `bundle` config carries `[{column, provider, config?}]` items.
    `output_columns` is the tuple of columns from the bundle, sorted
    so the wiring check at `_validate.py` matches the coherent group.
    """

    composite_name: str = "composite_custom"

    def __init__(
        self,
        *,
        coherent_namespace: str,
        bundle: list[dict[str, Any]],
        registry: ProviderRegistry | None = None,
        pool_size: int = 10_000,
    ) -> None:
        found = bundle_problem(bundle)
        if found is not None:
            raise CompositeError(
                code=reasons.plan.COMPOSITE_BUNDLE_REASONS[found.code],
                message=str(BUNDLE_TEXT[found.code]),
            )
        self.coherent_namespace = coherent_namespace
        self.bundle = bundle
        # Per-slot column lookup for the writeback step.
        self._slot_columns: tuple[str, ...] = tuple(item["column"] for item in bundle)
        # Output columns are sorted so they match the wiring-check
        # contract (sorted coherent group).
        self.output_columns: tuple[str, ...] = tuple(sorted(self._slot_columns))
        # Slot index for each output_columns position: BundlePool tuples
        # must be ordered to match output_columns (the sampler unpacks
        # tuple element j into output_columns[j]); the per-slot pools are
        # built in bundle order, so the tuple assembly reorders through
        # this map.
        self._slot_for_output: tuple[int, ...] = tuple(
            self._slot_columns.index(c) for c in self.output_columns
        )
        self._registry = registry
        self._pool_size = pool_size

    def _check_pool_size(self, size: int) -> None:
        if size > _POOL_SIZE_MAX:
            raise CompositeError(
                code=reasons.plan.POOL_SIZE_OVERFLOW,
                message=(
                    f"bundle pool size {size} exceeds {_POOL_SIZE_MAX}; the "
                    "sub-byte modulo-bias bound (matching derive_index) "
                    "requires <= 2**56."
                ),
            )

    def _build_pools(self, spec: ProviderSpec) -> list[np.ndarray]:
        """Build per-slot pools, reproducibly from the seed. Nothing is memoized: a
        later call sees the slot config as it is then (determinism, MASK-VALUE-KEYED S1).

        One pool per bundle item, each drawn from its declared provider.
        Pool draws are keyed by `coherent_namespace#<slot>` so two
        bundles with the same providers in different orders produce
        different pools (correct: ordering is significant for the
        sub-byte slicing).
        """
        assert spec.seed is not None  # noqa: S101 -- resolved by the entry point
        from decoy_engine.generation.pool._builder import PoolBuilder
        from decoy_engine.providers_v2 import get_default_registry

        registry = self._registry if self._registry is not None else get_default_registry()
        builder = PoolBuilder(registry)
        locale = spec.locale or "en_US"
        pools: list[np.ndarray] = []
        for slot, item in enumerate(self.bundle):
            slot_ns = f"{self.coherent_namespace}#{slot}"
            pool = builder.build(
                provider=item["provider"],
                size=self._pool_size,
                job_seed=spec.seed,
                locale=locale,
                config=item.get("config") or {},
                namespace=slot_ns,
            )
            pools.append(pool.values)
            self._check_pool_size(len(pool.values))
        return pools

    def build_pool(self, spec: ProviderSpec, *, size: int | None = None) -> BundlePool:
        """Build a BundlePool of coherent bundle tuples (non-det path)."""
        chosen = resolve_generation_seed(spec.seed)
        spec = dataclasses.replace(spec, seed=chosen)
        n = size if size is not None else self._pool_size
        pools = self._build_pools(spec)
        rng = np.random.default_rng(seed_bytes_to_int(chosen, widths=COMPOSITE_SEED_WIDTHS))
        # One uniform draw per slot to form n coherent tuples.
        slot_indices = [rng.integers(0, len(pools[s]), size=n) for s in range(len(pools))]
        values = np.empty(n, dtype=object)
        # Tuple element j must correspond to output_columns[j] (the
        # sampler's unpack contract); pools are in slot order, so map
        # each output position back to its slot.
        for k in range(n):
            tup = tuple(pools[s][slot_indices[s][k]] for s in self._slot_for_output)
            values[k] = tup
        values.setflags(write=False)
        return BundlePool(
            values=values,
            provider=self.composite_name,
            locale=spec.locale or "en_US",
            config_hash="custom/v1",
            seed=chosen,
            size=n,
            build_time_ms=0.0,
            backend_type=COMPOSITE_BACKEND,
            backend_version="custom/v1",
            distinct_count=n,
            output_columns=self.output_columns,
        )

    def _generate_deterministic(
        self, spec: ProviderSpec, latents: RowLatents
    ) -> dict[str, pd.Series]:
        """Every bundle slot s is a member: part s of the first latent, through `member_slots`."""
        pools = self._build_pools(spec)
        n_outputs = len(self.bundle)

        slot_picks: list[np.ndarray] = []
        for s in range(n_outputs):
            slot_picks.append(member_slots(latents, s, pools[s], self._slot_columns[s]))
        per_slot_values: list[list[Any]] = [[] for _ in range(n_outputs)]
        for i, present in enumerate(latents.present):
            for s in range(n_outputs):
                per_slot_values[s].append(pools[s][slot_picks[s][i]] if present else pd.NA)

        return {self._slot_columns[s]: pd.Series(per_slot_values[s]) for s in range(n_outputs)}

    def generate_bundle(
        self,
        spec: ProviderSpec,
        count: int,
        *,
        source: pd.Series | None = None,
        deterministic: bool = False,
        frames: Sequence[bytes | None] | None = None,
        member_sources: Mapping[str, pd.Series] | None = None,
    ) -> dict[str, pd.Series]:
        if not member_inputs_complete(
            frames, member_sources, count, self.output_columns, deterministic=deterministic
        ) or (deterministic and ((source is None) == (frames is None) or spec.seed is None)):
            raise CompositeError(
                code=reasons.plan.DETERMINISTIC_REQUIRES_SOURCE_AND_SEED,
                message=(
                    "Deterministic composite_custom requires exactly one of source or frames (with every member's typed source), and a seed."
                ),
            )
        chosen = resolve_generation_seed(spec.seed)
        spec = dataclasses.replace(spec, seed=chosen)
        if deterministic:
            given = source if source is not None else frames
            assert given is not None  # noqa: S101 -- checked above
            if len(given) != count:
                raise CompositeError(
                    code=reasons.plan.SOURCE_LENGTH_MISMATCH,
                    message=f"input length {len(given)} != count {count}.",
                )
            latents = RowLatents.build(
                spec,
                self.coherent_namespace,
                source=source,
                frames=frames,
                member_sources=member_sources,
            )
            return self._generate_deterministic(spec, latents)
        # Non-deterministic: draw coherent bundles from the pool.
        from decoy_engine.generation.pool._cardinality import CardinalityMode
        from decoy_engine.generation.pool._sampler import PoolSampler

        pool = self.build_pool(spec)
        return PoolSampler().sample_bundle(
            pool, count, mode=CardinalityMode.REUSE, seed=chosen, deterministic=False
        )


def composite_custom(
    *,
    coherent_namespace: str,
    bundle: list[dict[str, Any]],
    registry: ProviderRegistry | None = None,
    pool_size: int = 10_000,
) -> CompositeCustom:
    """Construct a CompositeCustom generator bound to `coherent_namespace`."""
    return CompositeCustom(
        coherent_namespace=coherent_namespace,
        bundle=bundle,
        registry=registry,
        pool_size=pool_size,
    )


__all__: list[str] = ["CompositeCustom", "composite_custom"]
