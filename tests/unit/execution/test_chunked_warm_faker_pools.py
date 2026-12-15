"""Pre-warm oracles for `_warm_faker_pools` in `execution/_chunked.py`.

Split from `test_chunked_mutation_kills.py` to keep that module under its size cap. The warmer
builds each admitted faker column's pool once into the pool cache; the tests read the cache state
and the adapter hitting the warmed pool, which is the function's contract. A value-keyed pool is
built from the mask key, so every warm call carries the suite's throwaway key.
"""

from __future__ import annotations

import pandas as pd
import pyarrow as pa

import decoy_engine.generation.pool as poolmod
from decoy_engine._opaque import OpaqueBox
from decoy_engine.config import PipelineConfig
from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.execution._chunked import _warm_faker_pools
from decoy_engine.execution._chunked_profile import first_chunk_profile
from decoy_engine.execution._pandas_adapter import PandasExecutionAdapter
from decoy_engine.generation.pool import PoolCache
from decoy_engine.plan import compile_plan
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships import RelationshipGraph, build_namespace_registry

_EV = "chunked-mutkill"


def _mask_key_box() -> OpaqueBox:
    """The mask key the adapter resolves for these keyed plans (the suite's throwaway secret).
    A value-keyed pool is built from it, so a pre-warm must use the same one to hit."""
    from tests._keyed_secret import THROWAWAY_KEY_PROVIDER

    return OpaqueBox(THROWAWAY_KEY_PROVIDER.mask_key())


def _config(tmp_path, columns: list[dict], table: str = "accounts") -> dict:
    return PipelineConfig.model_validate(
        {
            "version": 2,
            "global_settings": {"seed": 42},
            "sources": {
                table: {
                    "type": "file",
                    "format": "csv",
                    "has_header": True,
                    "path": str(tmp_path / "in.csv"),
                }
            },
            "tables": [{"name": table, "columns": columns}],
            "targets": {
                table: {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
            },
        }
    ).model_dump()


# ==========================================================================
# _warm_faker_pools -- builds each admitted faker column's pool ONCE into the
# pool cache. Observable via cache state (entries + the adapter hitting the
# warmed pool), which is the function's documented contract.
# ==========================================================================


class TestWarmFakerPools:
    _FAKER_COL = {
        "name": "c",
        "strategy": "faker",
        "provider": "person_email",
        "deterministic": True,
        "namespace": "n",
        "cardinality_mode": "reuse",
        "provider_config": {"pool_size": 8, "locale": "en_US"},
    }

    def _plan_and_env(self, tmp_path, columns, data):
        cfg = _config(tmp_path, columns)
        tbl = pa.Table.from_pandas(pd.DataFrame(data), preserve_index=False)
        profile = first_chunk_profile(tbl, table="accounts", engine_version=_EV)
        plan = compile_plan(
            cfg, profile, decoy_engine_version=_EV, no_profile=True, sources=NO_SOURCES
        )
        registry = get_default_registry()
        ns_registry = build_namespace_registry(cfg, profile)
        return plan, tbl, registry, ns_registry

    def test_warm_populates_cache(self, tmp_path) -> None:
        """Warming a single faker column builds exactly one pool into a fresh
        cache. Kills the mutations that build NOTHING: `table_seed = None`, the
        `name == table` -> `!=` and `is None` -> `is not None` inversions, and
        every strategy-skip flip (`!=`->`==`, `or`->`and`, literal rewrites,
        `is None`->`is not None`) that skips the faker column, plus the
        already-cached guard inverted so it always skips."""
        plan, _tbl, registry, _ns = self._plan_and_env(
            tmp_path, [self._FAKER_COL], {"c": [f"p{i}@x.com" for i in range(12)]}
        )
        cache = PoolCache()
        _warm_faker_pools(
            plan,
            table="accounts",
            registry=registry,
            pool_cache=cache,
            key_box=_mask_key_box(),
        )
        assert cache.stats().entries == 1

    def test_warm_skips_leading_nonfaker_column(self, tmp_path) -> None:
        """A non-faker column BEFORE the faker column must be skipped without
        aborting the loop. Kills the strategy-skip `continue`->`break` (which
        would stop at the hash column and never warm the faker)."""
        plan, _tbl, registry, _ns = self._plan_and_env(
            tmp_path,
            [{"name": "h", "strategy": "hash", "namespace": "hn"}, self._FAKER_COL],
            {"h": [f"h{i}" for i in range(6)], "c": [f"p{i}@x.com" for i in range(6)]},
        )
        cache = PoolCache()
        _warm_faker_pools(
            plan,
            table="accounts",
            registry=registry,
            pool_cache=cache,
            key_box=_mask_key_box(),
        )
        assert cache.stats().entries == 1

    def test_warm_missing_table_is_a_noop(self, tmp_path) -> None:
        """Warming a table absent from the plan returns without building or
        raising. Kills the `next(...)` no-default mutation (StopIteration)."""
        plan, _tbl, registry, _ns = self._plan_and_env(
            tmp_path, [self._FAKER_COL], {"c": [f"p{i}@x.com" for i in range(6)]}
        )
        cache = PoolCache()
        _warm_faker_pools(
            plan,
            table="ghost",
            registry=registry,
            pool_cache=cache,
            key_box=_mask_key_box(),
        )
        assert cache.stats().entries == 0

    def test_warmed_pool_is_hit_by_the_adapter(self, tmp_path) -> None:
        """The warmed pool must carry the SAME identity the per-chunk adapter
        looks up (right provider/size/locale/namespace), so the adapter HITS it
        (no rebuild, one cache entry). Kills the build-call param mutations that
        change the stored pool's identity: locale read nulled/renamed, locale
        kept in build_config, and namespace/locale set to None or dropped in the
        `build(...)` call."""
        plan, tbl, registry, ns_registry = self._plan_and_env(
            tmp_path, [self._FAKER_COL], {"c": [f"p{i}@x.com" for i in range(12)]}
        )
        cache = PoolCache()
        _warm_faker_pools(
            plan,
            table="accounts",
            registry=registry,
            pool_cache=cache,
            key_box=_mask_key_box(),
        )
        assert cache.stats().entries == 1
        adapter = PandasExecutionAdapter()
        adapter.run(
            plan,
            {"accounts": tbl},
            registry=registry,
            pool_cache=cache,
            relationship_graph=RelationshipGraph(edges=(), ordering=()),
            namespace_registry=ns_registry,
        )
        assert cache.stats().hits >= 1
        assert cache.stats().entries == 1

    def test_warm_does_not_rebuild_an_already_cached_pool(self, tmp_path, monkeypatch) -> None:
        """With the pool already in the cache (built by a prior adapter run), the
        warmer's dedup guard must skip the build. Kills the identity_for param
        mutations (wrong dedup identity -> false miss -> rebuild), `identity =
        None`, and `pool_cache.get(None)` / the guard's `is not None`->`is None`
        flip, all of which force an unnecessary rebuild."""
        plan, tbl, registry, ns_registry = self._plan_and_env(
            tmp_path, [self._FAKER_COL], {"c": [f"p{i}@x.com" for i in range(12)]}
        )
        cache = PoolCache()
        # Populate the cache via a real adapter run (handler builds under the
        # canonical identity), then confirm the warmer finds it and does NOT
        # rebuild.
        adapter = PandasExecutionAdapter()
        adapter.run(
            plan,
            {"accounts": tbl},
            registry=registry,
            pool_cache=cache,
            relationship_graph=RelationshipGraph(edges=(), ordering=()),
            namespace_registry=ns_registry,
        )
        assert cache.stats().entries == 1

        build_calls: list[int] = []
        original_build = poolmod.PoolBuilder.build

        def counting_build(self, *args, **kwargs):
            build_calls.append(1)
            return original_build(self, *args, **kwargs)

        monkeypatch.setattr(poolmod.PoolBuilder, "build", counting_build)
        _warm_faker_pools(
            plan,
            table="accounts",
            registry=registry,
            pool_cache=cache,
            key_box=_mask_key_box(),
        )
        assert build_calls == []

    # A faker column whose provider_config carries a key BEYOND pool_size/locale
    # (`domain`, a valid Faker email kwarg): build_config is NON-empty, so the
    # pool identity depends on it. The empty-build_config _FAKER_COL cannot expose
    # the identity_for config argument (config=None and config={} hash the same).
    _FAKER_COL_NONEMPTY_BUILD_CONFIG = {
        "name": "c",
        "strategy": "faker",
        "provider": "person_email",
        "deterministic": True,
        "namespace": "n",
        "cardinality_mode": "reuse",
        "provider_config": {"pool_size": 8, "locale": "en_US", "domain": "example.org"},
    }

    def test_warm_dedup_identity_includes_full_build_config(self, tmp_path, monkeypatch) -> None:
        """With a NON-empty build_config, the pre-warm dedup identity must be
        computed from the full build_config so an already-cached pool is found and
        not rebuilt. Kills the `identity_for(config=None)` and dropped-config
        mutations: they hash an empty config, so the dedup lookup misses the
        canonical pool and rebuilds it. (The empty-build_config warmer tests
        cannot catch this -- config None and {} produce the same config hash.)"""
        plan, tbl, registry, ns_registry = self._plan_and_env(
            tmp_path,
            [self._FAKER_COL_NONEMPTY_BUILD_CONFIG],
            {"c": [f"p{i}@x.com" for i in range(12)]},
        )
        cache = PoolCache()
        # Populate the cache via a real adapter run (handler builds under the
        # canonical identity, which includes the `domain` build_config).
        adapter = PandasExecutionAdapter()
        adapter.run(
            plan,
            {"accounts": tbl},
            registry=registry,
            pool_cache=cache,
            relationship_graph=RelationshipGraph(edges=(), ordering=()),
            namespace_registry=ns_registry,
        )
        assert cache.stats().entries == 1

        build_calls: list[int] = []
        original_build = poolmod.PoolBuilder.build

        def counting_build(self, *args, **kwargs):
            build_calls.append(1)
            return original_build(self, *args, **kwargs)

        monkeypatch.setattr(poolmod.PoolBuilder, "build", counting_build)
        _warm_faker_pools(
            plan,
            table="accounts",
            registry=registry,
            pool_cache=cache,
            key_box=_mask_key_box(),
        )
        assert build_calls == []
