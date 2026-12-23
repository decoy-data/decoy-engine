"""composite_address: coherent (street, city, state, zip) (engine-v2 MG-4).

Extends composite_city_state_zip with a street_address output. The
city/state/zip triple stays membership-by-construction (verbatim from
the locality table) so the bundle never produces a Texas city with
a Chicago ZIP. Street is drawn from faker's street_address pool
independently; its independence is intentional (a random street
number + name is operationally fine, and tying street to locality
would require a much larger reference table).

Shared-latent design: ONE `derive(seed, coherent_namespace, source)`
call per row returns 32 bytes; sliced into 2 x 8-byte ranges that
index the street pool + the locality table. The 16 unused bytes are
reserved for future per-bundle extensions.

Methodology: identical pattern to composite_city_state_zip
(`_city_state_zip.py`) with one extra independent slot for street.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine.determinism import (
    COMPOSITE_SEED_WIDTHS,
    derive,
    resolve_generation_seed,
    seed_bytes_to_int,
)
from decoy_engine.generation.composite._backend import COMPOSITE_BACKEND
from decoy_engine.generation.composite._bundle_pool import BundlePool
from decoy_engine.generation.composite._city_state_zip import load_locality_table
from decoy_engine.generation.composite._errors import CompositeError
from decoy_engine.generation.composite._frames import member_inputs_complete, row_frames
from decoy_engine.generation.composite._locality import (
    CandidateMemo,
    kept_roles,
    locality,
    supplied_cells,
)
from decoy_engine.generation.pool import SlotSet, keyed_slots, raise_own_value_refusal
from decoy_engine.internal.pandas_missing import is_null_cell
from decoy_engine.providers_v2._adapter import ProviderSpec

if TYPE_CHECKING:
    from decoy_engine.providers_v2 import ProviderRegistry


_POOL_SIZE_MAX = 2**56


class CompositeAddress:
    """CompositeGenerator for coherent (street/city/state/zip) bundles."""

    composite_name: str = "composite_address"
    # Sorted form so the wiring check matches the sorted coherent group.
    output_columns: tuple[str, ...] = ("city", "state", "street_address", "zip")

    def __init__(
        self,
        *,
        coherent_namespace: str,
        registry: ProviderRegistry | None = None,
        pool_size: int = 10_000,
    ) -> None:
        self.coherent_namespace = coherent_namespace
        self._registry = registry
        self._pool_size = pool_size
        self._locality = load_locality_table()

    def _street_pool(self, spec: ProviderSpec) -> np.ndarray:
        """Build the street pool for `spec.seed`. Nothing is memoized (see `_custom.py`)."""
        assert spec.seed is not None  # noqa: S101 -- resolved by the entry point
        from decoy_engine.generation.pool._builder import PoolBuilder
        from decoy_engine.providers_v2 import get_default_registry

        registry = self._registry if self._registry is not None else get_default_registry()
        builder = PoolBuilder(registry)
        pool = builder.build(
            provider="address_street",
            size=self._pool_size,
            job_seed=spec.seed,
            locale=spec.locale or "en_US",
            config={},
            namespace=self.coherent_namespace,
        )
        return pool.values

    def _check_pool_size(self, size: int) -> None:
        if size > _POOL_SIZE_MAX:
            raise CompositeError(
                code=reasons.plan.POOL_SIZE_OVERFLOW,
                message=(
                    f"pool size {size} exceeds {_POOL_SIZE_MAX}; the sub-byte "
                    "modulo-bias bound requires <= 2**56."
                ),
            )

    def build_pool(self, spec: ProviderSpec, *, size: int | None = None) -> BundlePool:
        chosen = resolve_generation_seed(spec.seed)
        spec = dataclasses.replace(spec, seed=chosen)
        n = size if size is not None else self._pool_size
        streets = self._street_pool(spec)
        rng = np.random.default_rng(seed_bytes_to_int(chosen, widths=COMPOSITE_SEED_WIDTHS))
        si = rng.integers(0, len(streets), size=n)
        li = rng.integers(0, len(self._locality), size=n)
        values = np.empty(n, dtype=object)
        for k in range(n):
            city, state, zip_ = self._locality[li[k]]
            street = streets[si[k]]
            # Order matches output_columns (alphabetical): city, state, street_address, zip.
            values[k] = (city, state, street, zip_)
        values.setflags(write=False)
        return BundlePool(
            values=values,
            provider=self.composite_name,
            locale=spec.locale or "en_US",
            config_hash="address/v1",
            seed=chosen,
            size=n,
            build_time_ms=0.0,
            backend_type=COMPOSITE_BACKEND,
            backend_version="address/v1",
            distinct_count=n,
            output_columns=self.output_columns,
        )

    def _generate_deterministic(
        self,
        spec: ProviderSpec,
        frames: list[bytes | None],
        member_sources: Mapping[str, pd.Series] | None,
    ) -> dict[str, pd.Series]:
        """One address per frame. With typed member sources the locality leaves out the row's own
        city, zip and run (as `composite_city_state_zip`), and a present source street is never
        delivered again (`keyed_slots`). With none (the scalar `source=` path) the whole table
        and the whole pool are drawn from, as before."""
        assert spec.seed is not None  # noqa: S101 -- guarded by generate_bundle
        streets = self._street_pool(spec)
        self._check_pool_size(len(streets))
        self._check_pool_size(len(self._locality))
        kept = kept_roles(spec.extra)
        memo = CandidateMemo(locality(), keep="state" in kept)
        states, cities, zips = (
            supplied_cells(member_sources, c, len(frames)) for c in ("state", "city", "zip")
        )
        latents = [
            None if f is None else derive(spec.seed, self.coherent_namespace, f) for f in frames
        ]
        street_slots = self._street_slots(spec, frames, latents, streets, member_sources)
        written = [c for c in self.output_columns if c not in kept]
        per_col: dict[str, list[Any]] = {c: [] for c in written}
        for i, latent in enumerate(latents):
            if latent is None:
                row: tuple[Any, ...] = (pd.NA,) * len(self.output_columns)
            elif member_sources is None:
                locality_idx = int.from_bytes(latent[8:16], "big") % len(self._locality)
                city, state, zip_ = self._locality[locality_idx]
                row = (city, state, streets[street_slots[i]], zip_)
            else:
                cands = memo.get(states[i], cities[i], zips[i])
                if cands.size < 1:
                    raise_own_value_refusal(reasons.runtime.OWN_VALUE_NO_ALTERNATIVE)
                pick = int.from_bytes(latent[8:16], "big") % cands.size
                city, state, zip_ = self._locality[int(cands.rows(pick))]
                row = (city, state, streets[street_slots[i]], zip_)
            for column, value in zip(self.output_columns, row, strict=True):
                if column in per_col:
                    per_col[column].append(value)
        return {c: pd.Series(v) for c, v in per_col.items()}

    def _street_slots(
        self,
        spec: ProviderSpec,
        frames: list[bytes | None],
        latents: list[bytes | None],
        streets: np.ndarray,
        member_sources: Mapping[str, pd.Series] | None,
    ) -> list[int]:
        """The street slot of every frame. The first pick is `latent[0:8]` modulo the pool; a row
        whose source street is present goes through `keyed_slots`, which redraws a pick that is
        the source street (or an equal one) from the other slots. A null source street keeps the
        first pick: the handler writes that row's own null."""
        slots = [
            0 if latent is None else int.from_bytes(latent[0:8], "big") % len(streets)
            for latent in latents
        ]
        if member_sources is None or "street_address" not in member_sources:
            return slots
        source = member_sources["street_address"]
        at = [i for i, f in enumerate(frames) if f is not None and not is_null_cell(source.iloc[i])]
        if not at:
            return slots
        assert spec.seed is not None  # noqa: S101 -- guarded by generate_bundle
        namespace = self.coherent_namespace

        def draw(positions: Any, suffix: str, size: int) -> Any:
            keyed = [frames[at[int(p)]] for p in positions]
            return np.fromiter(
                (
                    int.from_bytes(derive(spec.seed, namespace + suffix, frame)[0:8], "big") % size  # type: ignore[arg-type]
                    for frame in keyed
                ),
                dtype=np.int64,
                count=len(keyed),
            )

        picked = keyed_slots(source.iloc[at], SlotSet.of(streets), draw=draw)
        for row_index, slot in zip(at, picked.tolist(), strict=True):
            slots[row_index] = slot
        return slots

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
                    "composite_address requires exactly one of source or frames "
                    "(with every member's typed source), and a seed."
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
            return self._generate_deterministic(spec, row_frames(source, frames), member_sources)
        from decoy_engine.generation.pool._cardinality import CardinalityMode
        from decoy_engine.generation.pool._sampler import PoolSampler

        pool = self.build_pool(spec)
        return PoolSampler().sample_bundle(
            pool, count, mode=CardinalityMode.REUSE, seed=chosen, deterministic=False
        )


def composite_address(
    *,
    coherent_namespace: str,
    registry: ProviderRegistry | None = None,
    pool_size: int = 10_000,
) -> CompositeAddress:
    return CompositeAddress(
        coherent_namespace=coherent_namespace,
        registry=registry,
        pool_size=pool_size,
    )


__all__: list[str] = ["CompositeAddress", "composite_address"]
