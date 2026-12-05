"""
Tests for the public API surface declared in decoy_engine.__init__.

These tests guard the contract that CLI and platform code depend on. If
a name disappears from __all__ or its import path changes, that is a
breaking change and these tests should fail.
"""

import logging

import pytest

import decoy_engine
from decoy_engine import (
    ConfigError,
    ConnectorError,
    DecoyError,
    ExecutionContext,
    Logger,
    PipelineValidationError,
)


def test_all_lists_every_public_name():
    """The expected set is the root-surface registry (tests/sentry/release/test_root_surface.py)."""
    from tests.sentry.release import _root_surface

    assert set(decoy_engine.__all__) == set(_root_surface.root_surface())


W0A_ADDITIONS = [
    ("PipelineConfigError", "config", "decoy_engine.config._errors"),
    ("FixedWidthLayout", "config", "decoy_engine.config._fixed_width"),
    ("GenerateColumnConfig", "config", "decoy_engine.config._tables"),
    ("CustomDetectorSpec", "detection", "decoy_engine.detection.types"),
    ("FixedWidthWriteError", "errors", "decoy_engine.errors"),
    ("TokenVaultWriter", "execution", "decoy_engine.execution._adapter"),
    ("FileAccess", "fileaccess", "decoy_engine.fileaccess._types"),
    ("FileHandle", "fileaccess", "decoy_engine.fileaccess._types"),
    ("FileRequest", "fileaccess", "decoy_engine.fileaccess._types"),
    ("FileRole", "fileaccess", "decoy_engine.fileaccess._types"),
    ("OutputDir", "fileaccess", "decoy_engine.fileaccess._types"),
    ("OutputTxn", "fileaccess", "decoy_engine.fileaccess._types"),
    ("PlanCompileError", "plan", "decoy_engine.plan._errors"),
    ("ColumnSeed", "plan", "decoy_engine.plan._types"),
    ("Plan", "plan", "decoy_engine.plan._types"),
    ("PlanCompileResult", "plan", "decoy_engine.plan._types"),
    ("SeedEnvelope", "plan", "decoy_engine.plan._types"),
    ("DpVerification", "plan", "decoy_engine.plan._types"),
    ("GenerationPlan", "plan", "decoy_engine.plan._types"),
    ("PinnedSnapshot", "plan", "decoy_engine.plan._types"),
    ("PinnedStatisticalSpec", "plan", "decoy_engine.plan._types"),
    ("LazySource", "profile", "decoy_engine.profile._readers"),
    ("Profile", "profile", "decoy_engine.profile._types"),
    ("PublicationState", "reasons", "decoy_engine.reasons._record"),
    ("ConfigRef", "run_result", "decoy_engine.run_result._model"),
    ("Links", "run_result", "decoy_engine.run_result._model"),
    ("NativeRoute", "run_result", "decoy_engine.run_result._model"),
    ("TableDelivery", "run_result", "decoy_engine.run_result._model"),
    ("FileAccessDenied", "fileaccess", "decoy_engine.fileaccess._types"),
    ("FileAccessUnavailable", "fileaccess", "decoy_engine.fileaccess._types"),
]


@pytest.mark.parametrize(("name", "owner_name", "defining_module"), W0A_ADDITIONS)
def test_w0_additions_are_their_owner_objects(name, owner_name, defining_module):
    """24zj W0a: a root addition is the owning package's own object, imported from that
    package, so `isinstance` and `except` agree on every path."""
    import ast
    import importlib
    from pathlib import Path

    owner = importlib.import_module(f"decoy_engine.{owner_name}")
    assert name in decoy_engine.__all__
    assert name in owner.__all__
    obj = getattr(decoy_engine, name)
    assert obj is getattr(owner, name)
    assert obj.__module__ == defining_module
    tree = ast.parse(Path(decoy_engine.__file__).read_text(encoding="utf-8"))
    sources = [
        node.module
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and name in {a.name for a in node.names}
    ]
    assert sources == [f"decoy_engine.{owner_name}"]


def test_quality_facade_exports_the_dp_request_check():
    from decoy_engine import quality
    from decoy_engine.quality import dp

    assert "check_dp_fit_request" in quality.__all__
    assert quality.check_dp_fit_request is dp.check_dp_fit_request


def test_generation_cli_names_export_from_their_packages_not_the_root():
    """GEN-CLI E1 (AT-33): the root facade is at its line budget, so the new names live in
    their own packages."""
    from pathlib import Path

    from decoy_engine import config, fileaccess, generation

    root = Path(decoy_engine.__file__)
    assert len(root.read_text(encoding="utf-8").splitlines()) <= 600
    for package, name in (
        (generation, "generation_order"),
        (config, "generate_option_catalog"),
        (config, "GenerateTypeOptions"),
        (fileaccess, "config_relative"),
    ):
        assert name in package.__all__
        assert callable(getattr(package, name))
        assert name not in decoy_engine.__all__


def test_version_attribute_exists():
    assert isinstance(decoy_engine.__version__, str)


class TestExceptions:
    def test_config_error_subclasses_decoy_error(self):
        assert issubclass(ConfigError, DecoyError)

    def test_pipeline_validation_error_subclasses_config_error(self):
        assert issubclass(PipelineValidationError, ConfigError)

    def test_connector_error_subclasses_decoy_error(self):
        assert issubclass(ConnectorError, DecoyError)


class TestLoggerProtocol:
    def test_stdlib_logger_satisfies_protocol(self):
        log = logging.getLogger("decoy_engine.test")
        assert isinstance(log, Logger)

    def test_object_missing_method_does_not_satisfy_protocol(self):
        class Incomplete:
            def info(self, msg):
                pass

            def warning(self, msg):
                pass

            def error(self, msg):
                pass

            # missing debug

        assert not isinstance(Incomplete(), Logger)


class TestExecutionContext:
    def test_default_construction(self):
        ctx = ExecutionContext()
        assert ctx.logger is None

    def test_logger_injection(self):
        log = logging.getLogger("decoy_engine.test")
        ctx = ExecutionContext(logger=log)
        assert ctx.logger is log


# S11-CL-DEADCODE: V2-behavior regression pins for the four QA findings the
# rev 2 plan classified as "verified-fixed on V2" (Q8, Q9, Q13, Q14). Each
# pin asserts the V2 strategy's behavior, not the absence of legacy code --
# the V1 `transforms/` package stays on disk (3 V2 strategies REUSE it per
# best-practices §6.2) and the pins survive any future cleanup decision.
# See `docs/audit/dennis-s11-rescope-2026-05-30.md` for the triage rationale.
class TestV2BehaviorRegressionPinsS11:
    def _ctx(self):
        from decoy_engine.execution._adapter import StrategyContext
        from decoy_engine.generation.pool._cache import PoolCache
        from decoy_engine.providers_v2 import get_default_registry
        from decoy_engine.relationships._graph import RelationshipGraph
        from decoy_engine.relationships._namespace import NamespaceRegistry

        return StrategyContext(
            registry=get_default_registry(),
            pool_cache=PoolCache(),
            relationship_graph=RelationshipGraph(edges=(), ordering=()),
            namespace_registry=NamespaceRegistry(bindings=()),
            job_seed=(0xC0FFEE).to_bytes(8, "big"),
        )

    def _column_seed(
        self, *, namespace, strategy, provider=None, deterministic=True, cardinality_mode="reuse"
    ):
        from decoy_engine.plan._types import ColumnSeed

        return ColumnSeed(
            namespace=namespace,
            strategy=strategy,
            provider=provider,
            backend_type="faker",
            backend_version="v",
            cardinality_mode=cardinality_mode,
            deterministic=deterministic,
            provider_config=(("date_format", "%Y-%m-%d"),) if strategy == "date_shift" else (),
            coherent_with=(),
        )

    def test_v2_shuffle_preserves_or_uses_object_dtype(self):
        """Q13 regression pin: V2 shuffle output dtype is object (or the input
        nullable dtype) -- never silent float64 promotion. The V1 carrier was
        `transforms/shuffle.py` which set `shuffled[na_mask] = None` against
        `dtype=column.dtype`, promoting int64 to float64. V2
        `execution/_strategies/_shuffle.py` now wraps the `list[object]` in
        `pd.Series(..., dtype=object, index=df.index)` so the assignment does
        not let pandas re-infer the dtype (Q13 hotfix landed 2026-05-30 per
        Dennis S11 gate Option C).
        """
        import pandas as pd

        from decoy_engine.execution._strategies._shuffle import ShuffleStrategyHandler

        df = pd.DataFrame({"x": pd.array([1, None, 3, None, 5], dtype="Int64")})
        plan = self._column_seed(namespace="x_ns", strategy="shuffle")
        out_df, _ = ShuffleStrategyHandler().run(df, "x", plan, self._ctx())
        # The V2 contract claim: output is object dtype (list[object]) OR
        # the input nullable extension type. Never raw float64 (the V1 bug).
        assert out_df["x"].dtype == object or str(out_df["x"].dtype) == "Int64"
        # Spot-check: nulls in the input are preserved at the same positions.
        for pos in (1, 3):
            assert pd.isna(out_df["x"].iloc[pos]) or out_df["x"].iloc[pos] is None

    def test_v2_faker_uses_pool_sampler_not_per_row_apply(self, monkeypatch):
        """Q8 regression pin: V2 faker calls PoolSampler.sample once per
        column (vectorized), not per row. The V1 carrier was
        `transforms/faker_based.py`'s `column.apply(fake_for)`. V2
        `execution/_strategies/_faker.py:69` calls `PoolSampler().sample(...)`
        once, then assigns the materialized list to the column.
        """
        import pandas as pd

        from decoy_engine.execution._strategies._faker import FakerStrategyHandler
        from decoy_engine.generation.pool import PoolSampler

        original = PoolSampler.sample
        calls = []

        def counting_sample(self, *args, **kwargs):
            calls.append(1)
            return original(self, *args, **kwargs)

        monkeypatch.setattr(PoolSampler, "sample", counting_sample)

        df = pd.DataFrame({"name": [f"user_{i}" for i in range(100)]})
        plan = self._column_seed(
            namespace="name_ns",
            strategy="faker",
            provider="person_name",
        )
        FakerStrategyHandler().run(df, "name", plan, self._ctx())
        assert len(calls) == 1, (
            f"V2 faker called PoolSampler.sample {len(calls)} times for a "
            "single 100-row column run; expected exactly 1 (per-pool, not "
            "per-row). Q8 regression."
        )

    def test_v2_strategy_context_requires_explicit_job_seed(self):
        """Q14 regression pin: the V2 strategy substrate requires an explicit
        `job_seed` on `StrategyContext`. There is no default-42 (or any
        default) fallback. The V1 carrier was `masker/masker.py`:
        `seed = self.config.get("global_settings", {}).get("seed", 42)`. V2
        `StrategyContext` is a frozen dataclass with `job_seed: bytes` and
        no default, so constructing it without that field raises TypeError.
        """
        from decoy_engine.execution._adapter import StrategyContext
        from decoy_engine.generation.pool._cache import PoolCache
        from decoy_engine.providers_v2 import get_default_registry
        from decoy_engine.relationships._graph import RelationshipGraph
        from decoy_engine.relationships._namespace import NamespaceRegistry

        with pytest.raises(TypeError):
            StrategyContext(
                registry=get_default_registry(),
                pool_cache=PoolCache(),
                relationship_graph=RelationshipGraph(edges=(), ordering=()),
                namespace_registry=NamespaceRegistry(bindings=()),
                # job_seed deliberately omitted; the V2 contract requires it.
            )

    def test_v2_strategies_derive_per_strategy_namespace(self, monkeypatch):
        """Q9 regression pin: each V2 strategy binds the column's namespace
        into its derivation (hash: per-row `derive`; date_shift: once per column
        via `DeriveContext.for_column`). The V1 carrier
        was `transforms/{hash, date_shift}.py` both calling
        `derive_key("mask")` with the same literal label, sharing the
        derived subkey across strategies. V2 strategies (`_hash.py:55`,
        `_date_shift.py:63`) pass `plan.namespace` -- different per column
        and per strategy by construction.
        """
        import pandas as pd

        from decoy_engine.execution._strategies import _date_shift, _hash

        recorded = []
        original_hash_derive = _hash.derive
        # date_shift derives in one batch per column through DeriveContext (the
        # per-column HKDF key is computed once), so record the namespace there.
        original_for_column = _date_shift.DeriveContext.for_column.__func__

        def recording_hash_derive(job_seed, namespace, source_bytes):
            recorded.append(("hash", namespace))
            return original_hash_derive(job_seed, namespace, source_bytes)

        def recording_for_column(cls, seed, namespace):
            recorded.append(("date_shift", namespace))
            return original_for_column(cls, seed, namespace)

        monkeypatch.setattr(_hash, "derive", recording_hash_derive)
        monkeypatch.setattr(
            _date_shift.DeriveContext, "for_column", classmethod(recording_for_column)
        )

        df_a = pd.DataFrame({"a": ["alice@example.com", "bob@example.com"]})
        plan_a = self._column_seed(namespace="A_ns", strategy="hash")
        _hash.HashStrategyHandler().run(df_a, "a", plan_a, self._ctx())

        df_b = pd.DataFrame({"b": ["2020-01-01", "2021-06-15"]})
        plan_b = self._column_seed(
            namespace="B_ns", strategy="date_shift", cardinality_mode="reuse"
        )
        _date_shift.DateShiftStrategyHandler().run(df_b, "b", plan_b, self._ctx())

        hash_namespaces = {ns for kind, ns in recorded if kind == "hash"}
        ds_namespaces = {ns for kind, ns in recorded if kind == "date_shift"}
        assert hash_namespaces == {"A_ns"}, (
            f"V2 hash strategy must derive with its column's namespace; got {hash_namespaces}"
        )
        assert ds_namespaces == {"B_ns"}, (
            f"V2 date_shift strategy must derive with its column's namespace; got {ds_namespaces}"
        )
        # Critical Q9 assertion: no shared "mask" literal across strategies.
        assert "mask" not in hash_namespaces and "mask" not in ds_namespaces, (
            "V2 strategies must NOT derive with a shared 'mask' label; Q9 regression."
        )


def test_quality_facade_exports_the_joint_cell_cap():
    from decoy_engine import quality
    from decoy_engine.quality import snapshot

    assert "MAX_CONTINGENCY_TOP_K" in quality.__all__
    assert quality.MAX_CONTINGENCY_TOP_K == snapshot.MAX_CONTINGENCY_TOP_K == 1000


REMOVED_PUBLIC_NAMES = (
    "LicenseError",
    "LicenseExpiredError",
    "FlagPauseSignal",
    "get_default_executor",
    "VALIDATION_CODES",
    "CAP_DRY_RUN",
    "CAP_INTROSPECTION",
    "CAP_MULTIPART",
    "CAP_RESUMABLE",
    "CAP_SIGNED_URL",
    "CAP_STREAMING",
    "SDK_VERSION",
    "CheckResult",
    "ConnectorConfig",
    "FileMeta",
    "FileSink",
    "FileSource",
    "WriteResult",
    "CallbackSink",
    "StructuredEventsSink",
    "emit_lineage",
    "emit_step",
    "emit_throughput_sample",
    "event_to_dict",
    "AdapterError",
    "CardinalityMode",
    "PoolAdapter",
    "PoolBuilder",
    "PoolSampler",
    "get_default_pool_cache",
    "CompositeAdapter",
    "CompositeGenerator",
    "generate_tables",
    "load_custom_providers",
    "register_faker_list_provider",
    "register_faker_provider",
    "unregister_faker_provider",
    "register_faker_provider_v2",
    "CompositeCoherenceReport",
    "DistinctCount",
    "FkValidityReport",
    "NullCount",
    "PostValidationRunner",
    "QualitySummary",
    "ConfigRuleError",
    "ValidationError",
    "PlanCheckError",
    "PlanValidationResult",
    "validate_plan",
    "check_columns_declared",
    "declared_columns",
    "source_columns",
    "is_value_sensitive",
    "redact_profile_dict",
    "reasons_from_report",
    "validate_config",
    "RELEASE_PHASE",
    "ReleasePhase",
    "is_pre_ga",
    "DeterminismError",
    "Domain",
    "IdentityDomain",
    "derive",
    "derive_index",
    "derive_value",
    "SeedKeyProvider",
    "WeakMaskSecret",
    "SecretCachePolicy",
    "SecretProviderRegistry",
    "SecretProvider",
    "SecretDescriptor",
    "SecretRef",
    "SecretProviderError",
    "KeyedColumn",
    "keyed_columns_for_config",
    "register_secret_provider",
    "ConnectorAuthError",
)


@pytest.mark.parametrize("name", REMOVED_PUBLIC_NAMES)
def test_removed_names_are_gone_from_the_public_surface(name):
    assert name not in decoy_engine.__all__
    assert not hasattr(decoy_engine, name)
    with pytest.raises(AttributeError):
        getattr(decoy_engine, name)


MOVED_PUBLIC_NAMES: tuple[tuple[str, str], ...] = (  # (name, home module)
    ("CAP_DRY_RUN", "decoy_engine.sdk"),
    ("CAP_INTROSPECTION", "decoy_engine.sdk"),
    ("CAP_MULTIPART", "decoy_engine.sdk"),
    ("CAP_RESUMABLE", "decoy_engine.sdk"),
    ("CAP_SIGNED_URL", "decoy_engine.sdk"),
    ("CAP_STREAMING", "decoy_engine.sdk"),
    ("SDK_VERSION", "decoy_engine.sdk"),
    ("CheckResult", "decoy_engine.sdk"),
    ("ConnectorConfig", "decoy_engine.sdk"),
    ("FileMeta", "decoy_engine.sdk"),
    ("FileSink", "decoy_engine.sdk"),
    ("FileSource", "decoy_engine.sdk"),
    ("WriteResult", "decoy_engine.sdk"),
    ("CallbackSink", "decoy_engine.progress"),
    ("StructuredEventsSink", "decoy_engine.progress"),
    ("emit_lineage", "decoy_engine.context"),
    ("emit_step", "decoy_engine.context"),
    ("emit_throughput_sample", "decoy_engine.context"),
    ("event_to_dict", "decoy_engine.progress"),
    ("AdapterError", "decoy_engine.providers_v2"),
    ("CardinalityMode", "decoy_engine.generation.pool"),
    ("PoolAdapter", "decoy_engine.generation.pool"),
    ("PoolBuilder", "decoy_engine.generation.pool"),
    ("PoolSampler", "decoy_engine.generation.pool"),
    ("get_default_pool_cache", "decoy_engine.generation.pool"),
    ("CompositeAdapter", "decoy_engine.generation.composite"),
    ("CompositeGenerator", "decoy_engine.generation.composite"),
    ("generate_tables", "decoy_engine.generation.synthesize"),
    ("load_custom_providers", "decoy_engine.providers"),
    ("register_faker_list_provider", "decoy_engine.providers"),
    ("register_faker_provider", "decoy_engine.providers"),
    ("unregister_faker_provider", "decoy_engine.providers"),
    ("register_faker_provider_v2", "decoy_engine.providers_v2"),
    ("CompositeCoherenceReport", "decoy_engine.validation.post"),
    ("DistinctCount", "decoy_engine.validation.post"),
    ("FkValidityReport", "decoy_engine.validation.post"),
    ("NullCount", "decoy_engine.validation.post"),
    ("PostValidationRunner", "decoy_engine.validation.post"),
    ("QualitySummary", "decoy_engine.validation.post"),
    ("ConfigRuleError", "decoy_engine.errors"),
    ("ValidationError", "decoy_engine.errors"),
    ("PlanCheckError", "decoy_engine.plan.validate"),
    ("PlanValidationResult", "decoy_engine.plan.validate"),
    ("validate_plan", "decoy_engine.plan.validate"),
    ("check_columns_declared", "decoy_engine.profile"),
    ("declared_columns", "decoy_engine.profile"),
    ("source_columns", "decoy_engine.profile"),
    ("is_value_sensitive", "decoy_engine.profiling"),
    ("redact_profile_dict", "decoy_engine.profiling"),
    ("reasons_from_report", "decoy_engine.reason_adapter"),
    ("validate_config", "decoy_engine.validation"),
    ("RELEASE_PHASE", "decoy_engine.release"),
    ("ReleasePhase", "decoy_engine.release"),
    ("is_pre_ga", "decoy_engine.release"),
    ("DeterminismError", "decoy_engine.determinism"),
    ("Domain", "decoy_engine.determinism"),
    ("IdentityDomain", "decoy_engine.determinism"),
    ("derive", "decoy_engine.determinism"),
    ("derive_index", "decoy_engine.determinism"),
    ("derive_value", "decoy_engine.determinism"),
    ("SeedKeyProvider", "decoy_engine.keyprovider"),
    ("WeakMaskSecret", "decoy_engine.keyprovider"),
    ("SecretCachePolicy", "decoy_engine.secret_providers"),
    ("SecretProviderRegistry", "decoy_engine.secret_providers"),
    ("SecretProvider", "decoy_engine.secret_providers"),
    ("SecretDescriptor", "decoy_engine.secret_providers"),
    ("SecretRef", "decoy_engine.secret_providers"),
    ("SecretProviderError", "decoy_engine.secret_providers"),
    ("KeyedColumn", "decoy_engine.secret_providers"),
    ("keyed_columns_for_config", "decoy_engine.secret_providers"),
    ("register_secret_provider", "decoy_engine.secret_providers"),
)


def test_moved_names_import_from_home():
    """A name that left the root still imports from its home and is listed as removed."""
    import importlib

    for name, home in MOVED_PUBLIC_NAMES:
        assert hasattr(importlib.import_module(home), name), f"{name} is gone from {home}"
        assert name in REMOVED_PUBLIC_NAMES, f"{name} is not in REMOVED_PUBLIC_NAMES"


def test_deleted_objects_are_absent_from_home():
    """ConnectorAuthError was never raised; it is deleted, not moved."""
    import decoy_engine.errors

    assert not hasattr(decoy_engine.errors, "ConnectorAuthError")
    assert "ConnectorAuthError" not in decoy_engine.errors.__all__


def test_root_import_of_removed_names_raises_import_error():
    with pytest.raises(ImportError):
        from decoy_engine import register_secret_provider  # noqa: F401
    with pytest.raises(ImportError):
        from decoy_engine import ConnectorAuthError  # noqa: F401


def test_secret_provider_registered_through_home_resolves():
    """Guard: the home function stays the way to add a provider to the default registry."""
    from decoy_engine import secret_providers as sp
    from decoy_engine.secret_providers import _registry

    class _Stub:
        api_version = sp.API_VERSION if hasattr(sp, "API_VERSION") else _registry.API_VERSION
        scheme = "w7stub"

    reg = _registry.SecretProviderRegistry()
    saved = _registry._DEFAULT
    _registry._DEFAULT = reg
    try:
        stub = _Stub()
        sp.register_secret_provider(stub)  # type: ignore[arg-type]
        assert _registry.default_registry().get("w7stub") is stub
    finally:
        _registry._DEFAULT = saved
