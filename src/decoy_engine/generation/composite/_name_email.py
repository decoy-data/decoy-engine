"""composite_name_email: coherent (first_name, last_name, email) (engine-v2 S8).

The shared-latent design (S8 spec §4, the hard part): for each source row a
SINGLE `derive(seed, coherent_namespace, frame)` call
produces 32 bytes, sub-byte-sliced into three 8-byte ranges that index the
first-name / last-name / domain pools. One draw keeps the three sub-fields
coupled and re-run-stable; three independent `derive` calls would let the names
drift apart across runs and break the bundle identity. `derive_index` is NOT
reused (it consumes only bytes[0:8]); this is a USE of `derive(...)`, not an
envelope extension (R3). 24 of 32 bytes are used; a fourth sub-field fits, a
fifth needs a second `derive` keyed on `coherent_namespace + "/ext"`.

The frame is the source value's `faker_key_bytes`, or the handler's framed tuple of them (see
`_frames.py`), so a deterministic composite column and a deterministic scalar faker keyed on the
same int/date source use the same key bytes.

email default = `<first>.<last>@<domain>` (RESOLVED PO Session 33; matches the
golden fixture). Override via `spec.extra["email_format"]`. Domain pool from
`spec.extra["domain_pool"]` or a default; an explicitly empty list raises.

Methodology: SDV's HMA1 shared-latent pattern for correlated columns
(best-practices §6.2).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine.contracts.value_keyed import (
    COMPOSITE_DOMAIN_POOL_DEFAULT,
    COMPOSITE_EMAIL_FORMAT_DEFAULT,
)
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

_DEFAULT_DOMAINS = COMPOSITE_DOMAIN_POOL_DEFAULT
_DEFAULT_EMAIL_FORMAT = COMPOSITE_EMAIL_FORMAT_DEFAULT
_POOL_SIZE_MAX = 2**56  # match derive_index's pool_size_overflow ceiling (R3 bias bound)


class CompositeNameEmail:
    """CompositeGenerator for coherent first/last/email bundles."""

    composite_name: str = "composite_name_email"
    output_columns: tuple[str, ...] = ("first_name", "last_name", "email")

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

    def _name_pools(self, spec: ProviderSpec) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any]]:
        """Build the first/last scalar pools for `spec.seed`. Nothing is memoized."""
        assert spec.seed is not None  # noqa: S101 -- resolved by the entry point
        from decoy_engine.generation.pool._builder import PoolBuilder
        from decoy_engine.providers_v2 import get_default_registry

        registry = self._registry if self._registry is not None else get_default_registry()
        builder = PoolBuilder(registry)
        locale = spec.locale or "en_US"
        first_pool = builder.build(
            provider="person_first_name",
            size=self._pool_size,
            job_seed=spec.seed,
            locale=locale,
            config={},
            namespace=self.coherent_namespace,
        )
        last_pool = builder.build(
            provider="person_last_name",
            size=self._pool_size,
            job_seed=spec.seed,
            locale=locale,
            config={},
            namespace=self.coherent_namespace,
        )
        return first_pool.values, last_pool.values

    def _resolve_domains(self, spec: ProviderSpec) -> tuple[str, ...]:
        configured = spec.extra.get("domain_pool")
        if configured is None:
            return _DEFAULT_DOMAINS
        if len(configured) == 0:
            raise CompositeError(
                code=reasons.plan.EMPTY_DOMAIN_POOL,
                message="composite_name_email got an explicitly empty domain_pool ([]).",
            )
        return tuple(configured)

    @staticmethod
    def _email(first: Any, last: Any, domain: str, fmt: str) -> str:
        return fmt.format(first=str(first).lower(), last=str(last).lower(), domain=domain)

    def _check_pool_size(self, size: int) -> None:
        if size > _POOL_SIZE_MAX:
            raise CompositeError(
                code=reasons.plan.POOL_SIZE_OVERFLOW,
                message=(
                    f"name/last/domain pool size {size} exceeds {_POOL_SIZE_MAX}; the "
                    "sub-byte modulo-bias bound (matching derive_index) requires <= 2**56."
                ),
            )

    def build_pool(self, spec: ProviderSpec, *, size: int | None = None) -> BundlePool:
        """Build a BundlePool of coherent (first, last, email) tuples (non-det path)."""
        chosen = resolve_generation_seed(spec.seed)
        spec = dataclasses.replace(spec, seed=chosen)
        n = size if size is not None else self._pool_size
        first_arr, last_arr = self._name_pools(spec)
        domains = self._resolve_domains(spec)
        fmt = str(spec.extra.get("email_format", _DEFAULT_EMAIL_FORMAT))
        rng = np.random.default_rng(seed_bytes_to_int(chosen, widths=COMPOSITE_SEED_WIDTHS))
        fi = rng.integers(0, len(first_arr), size=n)
        li = rng.integers(0, len(last_arr), size=n)
        di = rng.integers(0, len(domains), size=n)
        values = np.empty(n, dtype=object)
        for k in range(n):
            first, last, domain = first_arr[fi[k]], last_arr[li[k]], domains[di[k]]
            values[k] = (first, last, self._email(first, last, domain, fmt))
        values.setflags(write=False)
        return BundlePool(
            values=values,
            provider=self.composite_name,
            locale=spec.locale or "en_US",
            config_hash="name_email/v1",
            seed=chosen,
            size=n,
            build_time_ms=0.0,
            backend_type=COMPOSITE_BACKEND,
            backend_version="name_email/v1",
            distinct_count=n,
            output_columns=self.output_columns,
        )

    def _generate_deterministic(
        self, spec: ProviderSpec, latents: RowLatents
    ) -> dict[str, pd.Series]:
        """First and last name through `member_slots`; the email is built from the delivered names."""
        first_arr, last_arr = self._name_pools(spec)
        domains = self._resolve_domains(spec)
        fmt = str(spec.extra.get("email_format", _DEFAULT_EMAIL_FORMAT))
        for pool_len in (len(first_arr), len(last_arr), len(domains)):
            self._check_pool_size(pool_len)

        first_slots = member_slots(latents, 0, first_arr, "first_name")
        last_slots = member_slots(latents, 1, last_arr, "last_name")
        domain_slots = latents.pick(2, len(domains))
        first_vals: list[Any] = []
        last_vals: list[Any] = []
        email_vals: list[Any] = []
        for i, present in enumerate(latents.present):
            if not present:
                first_vals.append(pd.NA)
                last_vals.append(pd.NA)
                email_vals.append(pd.NA)
                continue
            first = first_arr[first_slots[i]]
            last = last_arr[last_slots[i]]
            first_vals.append(first)
            last_vals.append(last)
            email_vals.append(self._email(first, last, domains[domain_slots[i]], fmt))
        return {
            "first_name": pd.Series(first_vals),
            "last_name": pd.Series(last_vals),
            "email": pd.Series(email_vals),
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
                message="Deterministic composite_name_email requires exactly one of source or frames (with every member's typed source), and a seed.",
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


def composite_name_email(
    *,
    coherent_namespace: str,
    registry: ProviderRegistry | None = None,
    pool_size: int = 10_000,
) -> CompositeNameEmail:
    """Construct a CompositeNameEmail generator bound to `coherent_namespace`."""
    return CompositeNameEmail(
        coherent_namespace=coherent_namespace, registry=registry, pool_size=pool_size
    )


__all__: list[str] = ["CompositeNameEmail", "composite_name_email"]
