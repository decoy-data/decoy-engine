"""composite_provider: coherent (npi, provider_name, practice_address) (engine-v2 MG-4).

3-output composite for healthcare provider records. Builds on the
MG-1 S4 npi domain generator (shipped 2026-06-01 via PanAdapter /
Icd10Adapter / IbanAdapter / CusipAdapter / NpiAdapter).

Outputs:
- npi: 10-digit NPI with CMS Luhn check digit, from the
  synthetic_npi domain adapter. Validator-passing by construction.
- provider_name: faker.name pool draw.
- practice_address: flat-string locality concatenation
  ("<city>, <state> <zip>") drawn from the same US locality table
  that composite_city_state_zip uses (membership-by-construction).
  Flat string per spec time vs nested object choice.

Shared-latent design: ONE `derive(seed, coherent_namespace, source)`
call per row returns 32 bytes; sliced into 3 x 8-byte ranges for the
3 outputs.

Methodology: composite_name_email shared-latent pattern; npi
derivation delegated to NpiDomain.from_bytes (MG-1 S4).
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
from decoy_engine.providers_v2._adapter import ProviderSpec

if TYPE_CHECKING:
    from decoy_engine.providers_v2 import ProviderRegistry


_POOL_SIZE_MAX = 2**56


def _practice_address(city: str, state: str, zip_: str) -> str:
    return f"{city}, {state} {zip_}"


class CompositeProvider:
    """CompositeGenerator for coherent (npi/provider_name/practice_address) bundles."""

    composite_name: str = "composite_provider"
    # Sorted form so the wiring check matches the sorted coherent group.
    output_columns: tuple[str, ...] = ("npi", "practice_address", "provider_name")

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
        # Formatted once, in locality order and without dedup: a member pool for `member_slots`.
        self._practice_addresses = [_practice_address(c, st, z) for c, st, z in self._locality]

    def _name_pool(self, spec: ProviderSpec) -> np.ndarray:
        """Build the name pool for `spec.seed`. Nothing is memoized (see `_custom.py`)."""
        assert spec.seed is not None  # noqa: S101 -- resolved by the entry point
        from decoy_engine.generation.pool._builder import PoolBuilder
        from decoy_engine.providers_v2 import get_default_registry

        registry = self._registry if self._registry is not None else get_default_registry()
        builder = PoolBuilder(registry)
        pool = builder.build(
            provider="person_name",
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

    @staticmethod
    def _npi_from_bytes(b: bytes) -> str:
        """Generate an NPI body + CMS Luhn check digit deterministically
        from 8 bytes. Delegates to the MG-1 S4 NpiDomain pattern so the
        result is validator-passing by construction."""
        from decoy_engine.providers_v2.identifiers._npi import NpiDomain

        # NpiDomain.from_bytes wants 32 bytes; left-pad the 8-byte slice
        # with zeros so the body math stays deterministic but uses our
        # 8-byte slot.
        return NpiDomain().from_bytes(b + b"\x00" * 24)

    def build_pool(self, spec: ProviderSpec, *, size: int | None = None) -> BundlePool:
        chosen = resolve_generation_seed(spec.seed)
        spec = dataclasses.replace(spec, seed=chosen)
        n = size if size is not None else self._pool_size
        names = self._name_pool(spec)
        rng = np.random.default_rng(seed_bytes_to_int(chosen, widths=COMPOSITE_SEED_WIDTHS))
        ni = rng.integers(0, len(names), size=n)
        li = rng.integers(0, len(self._locality), size=n)
        # NPI draw: 8 bytes per row from the seed-derived RNG. We use
        # the rng to keep the build-time path stable, deriving NPI bytes
        # via rng.bytes for each row.
        values = np.empty(n, dtype=object)
        for k in range(n):
            npi_bytes = rng.bytes(8)
            city, state, zip_ = self._locality[li[k]]
            values[k] = (
                self._npi_from_bytes(npi_bytes),
                _practice_address(city, state, zip_),
                names[ni[k]],
            )
        values.setflags(write=False)
        return BundlePool(
            values=values,
            provider=self.composite_name,
            locale=spec.locale or "en_US",
            config_hash="provider/v1",
            seed=chosen,
            size=n,
            build_time_ms=0.0,
            backend_type=COMPOSITE_BACKEND,
            backend_version="provider/v1",
            distinct_count=n,
            output_columns=self.output_columns,
        )

    def _generate_deterministic(
        self, spec: ProviderSpec, latents: RowLatents
    ) -> dict[str, pd.Series]:
        """Name and practice address through `member_slots`; the npi is part 0 and is not a member."""
        names = self._name_pool(spec)
        self._check_pool_size(len(names))
        self._check_pool_size(len(self._locality))

        name_slots = member_slots(latents, 1, names, "provider_name")
        addr_slots = member_slots(latents, 2, self._practice_addresses, "practice_address")
        npi_vals: list[Any] = []
        name_vals: list[Any] = []
        addr_vals: list[Any] = []
        for i, present in enumerate(latents.present):
            if not present:
                npi_vals.append(pd.NA)
                name_vals.append(pd.NA)
                addr_vals.append(pd.NA)
                continue
            npi_vals.append(self._npi_from_bytes(latents.part_bytes(i, 0)))
            name_vals.append(names[name_slots[i]])
            addr_vals.append(self._practice_addresses[addr_slots[i]])
        return {
            "npi": pd.Series(npi_vals),
            "provider_name": pd.Series(name_vals),
            "practice_address": pd.Series(addr_vals),
        }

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
                message="Deterministic composite_provider requires exactly one of source or frames (with every member's typed source), and a seed.",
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


def composite_provider(
    *,
    coherent_namespace: str,
    registry: ProviderRegistry | None = None,
    pool_size: int = 10_000,
) -> CompositeProvider:
    return CompositeProvider(
        coherent_namespace=coherent_namespace,
        registry=registry,
        pool_size=pool_size,
    )


__all__: list[str] = ["CompositeProvider", "composite_provider"]
