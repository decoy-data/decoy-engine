"""T9: a config without `email_mask` compiles to the plan it compiled to without the strategy."""

from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.plan import (
    compile_plan,
    pipeline_config_hash,
    plan_to_yaml,
    run_config_only_checks,
)
from decoy_engine.profile import Profile

_EMPTY = Profile(
    schema_version=1,
    tables=(),
    relationships=(),
    profiled_at=datetime(2026, 1, 1),
    decoy_engine_version="0.1.0",
)


def _col(name, strategy, **kw):
    return {"name": name, "strategy": strategy, **kw}


def _table(name, *cols):
    return {"name": name, "columns": list(cols)}


def _files(*n: str) -> dict[str, Any]:
    return {x: {"type": "file", "format": "csv", "path": "/dev/null"} for x in n}


CONFIGS = {
    "scalar": {
        "sources": _files("users"),
        "tables": [
            _table(
                "users",
                _col("email", "hash", namespace="ns"),
                _col("note", "redact"),
                _col("id", "passthrough"),
            )
        ],
    },
    "related": {
        "sources": _files("p", "c"),
        "tables": [
            _table("p", _col("id", "hash", namespace="ns")),
            _table("c", _col("id", "hash", namespace="ns")),
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["id"]},
                "children": [{"table": "c", "columns": ["id"]}],
                "orphan_policy": "remap",
            }
        ],
    },
    "nested": {
        "sources": _files("users"),
        "tables": [
            _table(
                "users",
                _col("doc", "nested", provider_config={"target": "$.a", "strategy": "redact"}),
            )
        ],
    },
}


_CONFIG_ONLY = (
    "unknown_provider",
    "when_with_coherent_with",
    "deterministic_namespace_completeness",
    "non_poolable_provider_with_pool_backend",
    "dp_generate_contract",
    "statistical_columns",
    "text_redact_ner_available",
    "text_mask_ner_available",
    "vault_columns",
    "fpe_checksum_scheme",
    "derived_column_refs",
    "derived_aggregate_refs",
    "grouped_series_refs",
    "windowed_date_refs",
    "group_key_refs",
    "date_shift_group_by_refs",
    "fpe_join_groups",
    "truncate_config",
    "bucketize_config",
    "top_code_config",
    "bucket_perturb_config",
    "categorical_categories",
    "fpe_charset_config",
    "faker_requires_provider",
    "text_mask_strategies",
)

_PASSED = (
    "namespace_ambiguity",
    "unknown_provider",
    "fk_plan_ordering",
    "basic_uniqueness_pre_flight",
    "composite_columns_length_match",
    "orphan_fk_policy_completeness",
    "pool_capacity_pre_flight",
    "composite_wiring_consistent",
    "deterministic_namespace_completeness",
    "null_bearing_int_unsupported",
    "when_string_output_on_numeric_unsupported",
    "non_poolable_provider_with_pool_backend",
    "dp_generate_contract",
    "statistical_columns",
    "text_redact_ner_available",
    "text_mask_ner_available",
    "vault_columns",
    "fpe_checksum_scheme",
    "derived_column_refs",
    "derived_aggregate_refs",
    "grouped_series_refs",
    "windowed_date_refs",
    "group_key_refs",
    "date_shift_group_by_refs",
    "fpe_join_groups",
    "truncate_config",
    "bucketize_config",
    "top_code_config",
    "bucket_perturb_config",
    "categorical_categories",
    "fpe_charset_config",
    "faker_requires_provider",
    "freetext_advisory",
    "text_mask_strategies",
)

_SKIPPED: tuple[str, ...] = ()

# (serialized plan digest, config hash)
_PINNED = {
    "scalar": (
        "bda9b0f5fa3954bb3fcd9ed26122cc77b6af5edbfbac09a02c6f5b6bc3f9b65c",
        "69407bfda4a94d480d29997f763555bcb41c0e94a2d9ba4be457f1cf605a4612",
    ),
    "related": (
        "a9ec771067f6adb6b0d12d339b40424056ca82f254ab22e354ef6d1413f429dc",
        "2ff33d6e3f6b7d7592b8198be35ff27d10029b02a9472573a16b08672d1aab57",
    ),
    "nested": (
        "b572508cfd0e0dcb614447c2835ba930336232d5dc03ab8977678e9785719658",
        "87b12d4240585ac0ece85c6bc260d936f7eb2a6b5e4e9a1b053a0c99dc18ed0a",
    ),
}


@pytest.mark.parametrize("name", sorted(CONFIGS))
def test_the_compiled_plan_of_another_config_does_not_move(name: str) -> None:
    config = CONFIGS[name]
    plan = compile_plan(config, _EMPTY, decoy_engine_version="0.1.0", sources=NO_SOURCES)
    assert run_config_only_checks(config) == _CONFIG_ONLY
    assert plan.plan_compile.checks_passed == _PASSED
    assert plan.plan_compile.checks_skipped == _SKIPPED
    assert plan.plan_compile.warnings == ()
    digest = hashlib.sha256(plan_to_yaml(plan).encode()).hexdigest()
    assert (digest, pipeline_config_hash(config)) == _PINNED[name]


# The chunked lane compiles without a profile: the distinct-count checks are skipped there.
_NEEDS_PROFILE = (
    "basic_uniqueness_pre_flight",
    "pool_capacity_pre_flight",
    "null_bearing_int_unsupported",
    "when_string_output_on_numeric_unsupported",
)
_PINNED_NO_PROFILE = {
    "scalar": "5f0eb20c0be824a36e720f8a7b3c181a0850fe25b7dcce06b69860f9adfd8371",
    "related": "092fa76baf5435d30d679cf95194ee2cb038bbe781aa7dd886a8878b37429294",
    "nested": "67796330f1ad9c22da234660f9bb0537c0943edb5fc194ed32e24fe5b6ac0eef",
}


@pytest.mark.parametrize("name", sorted(CONFIGS))
def test_the_plan_compiled_without_a_profile_does_not_move(name: str) -> None:
    plan = compile_plan(
        CONFIGS[name], _EMPTY, decoy_engine_version="0.1.0", sources=NO_SOURCES, no_profile=True
    )
    assert plan.plan_compile.checks_passed == tuple(
        check for check in _PASSED if check not in _NEEDS_PROFILE
    )
    assert plan.plan_compile.checks_skipped == _NEEDS_PROFILE
    assert hashlib.sha256(plan_to_yaml(plan).encode()).hexdigest() == _PINNED_NO_PROFILE[name]
