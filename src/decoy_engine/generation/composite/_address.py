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
    resolve_generation_seed,
    seed_bytes_to_int,
)
from decoy_engine.generation.composite._backend import COMPOSITE_BACKEND
from decoy_engine.generation.composite._bundle_pool import BundlePool
from decoy_engine.generation.composite._city_state_zip import load_locality_table
from decoy_engine.generation.composite._errors import CompositeError
from decoy_engine.generation.composite._frames import (
    RowLatents,
    member_inputs_complete,
    member_slots,
)
from decoy_engine.generation.composite._locality import (
    CandidateMemo,
    kept_roles,
    locality,
    supplied_cells,
)
from decoy_engine.generation.pool import raise_own_value_refusal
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
        self, spec: ProviderSpec, latents: RowLatents
    ) -> dict[str, pd.Series]:
        """One address per frame. When masking, the street goes through `member_slots` (a present
        source street is never delivered again) and the locality leaves out the row's own city,
        zip and run (as `composite_city_state_zip`). On the `source=` path the whole table and the
        whole pool are drawn from, as before."""
        streets = self._street_pool(spec)
        self._check_pool_size(len(streets))
        self._check_pool_size(len(self._locality))
        kept = kept_roles(spec.extra)
        memo = CandidateMemo(locality(), keep="state" in kept)
        member_sources = latents.member_sources
        states, cities, zips = (
            supplied_cells(member_sources, c, len(latents.frames)) for c in ("state", "city", "zip")
        )
        street_slots = member_slots(latents, 0, streets, "street_address")
        locality_slots = np.empty(0, dtype=np.int64)
        if not latents.masking:
            locality_slots = latents.pick(1, len(self._locality))
        written = [c for c in self.output_columns if c not in kept]
        per_col: dict[str, list[Any]] = {c: [] for c in written}
        for i, present in enumerate(latents.present):
            if not present:
                row: tuple[Any, ...] = (pd.NA,) * len(self.output_columns)
            elif not latents.masking:
                city, state, zip_ = self._locality[locality_slots[i]]
                row = (city, state, streets[street_slots[i]], zip_)
            else:
                cands = memo.get(states[i], cities[i], zips[i])
                if cands.size < 1:
                    raise_own_value_refusal(reasons.runtime.OWN_VALUE_NO_ALTERNATIVE)
                city, state, zip_ = self._locality[
                    int(cands.rows(latents.pick_at(i, 1, cands.size)))
                ]
                row = (city, state, streets[street_slots[i]], zip_)
            for column, value in zip(self.output_columns, row, strict=True):
                if column in per_col:
                    per_col[column].append(value)
        return {c: pd.Series(v) for c, v in per_col.items()}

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
            latents = RowLatents.build(
                spec,
                self.coherent_namespace,
                source=source,
                frames=frames,
                member_sources=member_sources,
            )
            return self._generate_deterministic(spec, latents)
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
