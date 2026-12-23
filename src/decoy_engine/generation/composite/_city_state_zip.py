"""composite_city_state_zip: coherent (city, state, zip) triples (engine-v2 S8).

Membership-by-construction: every output triple is a verbatim row of a US
locality table, so a masked row can never produce a Texas city with a Chicago
ZIP. A scalar source and non-deterministic sampling route through
`PoolSampler.sample_bundle` (S8 spec §3b/§5): one latent index selects one
triple, so there is no sub-field independence to preserve (unlike
composite_name_email, which needs the sub-byte split). The masking handler's framed
tuple frames select the same way, through the checked `derive_index` over the frame bytes
into the complete locality table.

Locality data source: the shipped `us_zip5_city_state` reference table (GeoNames postal
codes, CC BY 4.0), read through `_locality.locality`. Every output triple is one row of it.
Reference-table technique per best-practices §6.2.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from decoy_engine import reasons
from decoy_engine.determinism import derive_index, resolve_generation_seed
from decoy_engine.generation.composite._backend import COMPOSITE_BACKEND
from decoy_engine.generation.composite._bundle_pool import BundlePool
from decoy_engine.generation.composite._errors import CompositeError
from decoy_engine.generation.composite._frames import member_inputs_complete, row_frames
from decoy_engine.generation.composite._locality import (
    CandidateMemo,
    kept_roles,
    locality,
    supplied_cells,
)
from decoy_engine.generation.pool import raise_own_value_refusal
from decoy_engine.generation.pool._cardinality import CardinalityMode
from decoy_engine.generation.pool._sampler import PoolSampler
from decoy_engine.providers_v2._adapter import ProviderSpec


def load_locality_table() -> tuple[tuple[str, str, str], ...]:
    """The (city, state, zip) locality triples, loaded once for the process."""
    rows = locality().triples
    if not rows:
        raise CompositeError(
            code=reasons.plan.EMPTY_LOCALITY_TABLE,
            message="The locality table is empty.",
        )
    return rows


class CompositeCityStateZip:
    """CompositeGenerator for coherent city/state/zip triples."""

    composite_name: str = "composite_city_state_zip"
    output_columns: tuple[str, ...] = ("city", "state", "zip")

    def __init__(self, *, coherent_namespace: str) -> None:
        self.coherent_namespace = coherent_namespace
        self._table = load_locality_table()
        self._sampler = PoolSampler()

    @property
    def locality_table(self) -> tuple[tuple[str, str, str], ...]:
        return self._table

    def build_pool(self, spec: ProviderSpec, *, size: int | None = None) -> BundlePool:
        """Build a BundlePool whose values are the locality triples.

        The pool IS the locality table (membership-by-construction), so `size`
        is the table length; the `size` arg is accepted for protocol symmetry
        but a smaller pool would exclude triples, so it is ignored here.
        """
        chosen = resolve_generation_seed(spec.seed)
        table = self._table
        values = np.empty(len(table), dtype=object)
        for i, triple in enumerate(table):
            values[i] = triple
        values.setflags(write=False)
        return BundlePool(
            values=values,
            provider=self.composite_name,
            locale=spec.locale or "en_US",
            config_hash="locality/v1",
            seed=chosen,
            size=len(table),
            build_time_ms=0.0,
            backend_type=COMPOSITE_BACKEND,
            backend_version="locality/v1",
            distinct_count=len(table),
            output_columns=self.output_columns,
        )

    def _sample_framed(
        self,
        spec: ProviderSpec,
        frames: list[bytes | None],
        member_sources: Mapping[str, pd.Series],
    ) -> dict[str, pd.Series]:
        """One locality triple per frame: `derive_index` over the rows the source row may draw.

        The candidates leave out the row's own run, city and zip (`Locality.row_candidates`), and
        a kept role is never returned: the handler writes only the roles this call gives back."""
        try:
            assert spec.seed is not None  # noqa: S101 -- resolved by generate_bundle
            kept = kept_roles(spec.extra)
            written = [c for c in self.output_columns if c not in kept]
            memo = CandidateMemo(locality(), keep="state" in kept)
            states, cities, zips = (
                supplied_cells(member_sources, c, len(frames)) for c in ("state", "city", "zip")
            )
            per_col: dict[str, list[Any]] = {c: [] for c in written}
            for i, frame in enumerate(frames):
                if frame is None:
                    drawn: tuple[Any, ...] = (pd.NA,) * len(self.output_columns)
                else:
                    cands = memo.get(states[i], cities[i], zips[i])
                    if cands.size < 1:
                        raise_own_value_refusal(reasons.runtime.OWN_VALUE_NO_ALTERNATIVE)
                    slot = derive_index(
                        spec.seed, self.coherent_namespace, frame, pool_size=cands.size
                    )
                    drawn = self._table[int(cands.rows(slot))]
                for column, value in zip(self.output_columns, drawn, strict=True):
                    if column in per_col:
                        per_col[column].append(value)
            return {c: pd.Series(v) for c, v in per_col.items()}
        except BaseException:
            del spec  # a traceback keeps this frame, and the spec holds the mask key
            raise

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
        ) or (
            deterministic
            and (
                (source is None) == (frames is None)
                or spec.seed is None
                or (frames is not None and len(frames) != count)
            )
        ):
            raise CompositeError(
                code=reasons.plan.DETERMINISTIC_REQUIRES_SOURCE_AND_SEED,
                message=(
                    "composite_city_state_zip requires exactly one of source or frames "
                    "(one frame per requested row, with every member's typed source), and a seed."
                ),
            )
        chosen = resolve_generation_seed(spec.seed)
        spec = dataclasses.replace(spec, seed=chosen)
        if deterministic and frames is not None:
            assert member_sources is not None  # noqa: S101 -- checked above
            return self._sample_framed(spec, row_frames(None, frames), member_sources)
        pool = self.build_pool(spec)
        if deterministic:
            return self._sampler.sample_bundle(
                pool,
                count,
                mode=CardinalityMode.REUSE,
                seed=chosen,
                source=source,
                namespace=self.coherent_namespace,
                deterministic=True,
            )
        return self._sampler.sample_bundle(
            pool, count, mode=CardinalityMode.REUSE, seed=chosen, deterministic=False
        )


def composite_city_state_zip(*, coherent_namespace: str) -> CompositeCityStateZip:
    """Construct a CompositeCityStateZip generator bound to `coherent_namespace`."""
    return CompositeCityStateZip(coherent_namespace=coherent_namespace)


__all__: list[str] = ["CompositeCityStateZip", "composite_city_state_zip", "load_locality_table"]
