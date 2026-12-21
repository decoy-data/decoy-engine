"""pool_capacity_pre_flight + R6 reshape integration tests (S5 spec §6)."""

from __future__ import annotations

from datetime import datetime

import pytest

from decoy_engine.contracts.column_shape import NO_SOURCES
from decoy_engine.generation.pool import PoolCapacityError
from decoy_engine.plan import PlanCompileError, compile_plan
from decoy_engine.profile import (
    ColumnProfile,
    Profile,
    Relationship,
    TableProfile,
)
from tests._refusal_text import assert_summary_text


def _profile_with_distinct(table: str, col: str, distinct: int) -> Profile:
    cp = ColumnProfile(
        name=col,
        dtype="int64",  # an integer key column: only such a count proves overflow at compile
        row_count=distinct * 10,
        null_count=0,
        distinct_count=distinct,
        sampled=False,
        is_candidate_key_sampled=False,
        declared_pk=False,
        is_fk=False,
        fk_target=None,
        pii_class=None,
    )
    customers_id = ColumnProfile(
        name="customer_id",
        dtype="object",
        row_count=distinct,
        null_count=0,
        distinct_count=distinct,
        sampled=False,
        is_candidate_key_sampled=True,
        declared_pk=True,
        is_fk=False,
        fk_target=None,
        pii_class=None,
    )
    return Profile(
        schema_version=1,
        tables=(
            TableProfile(name="customers", row_count=distinct, columns=(customers_id, cp)),
            TableProfile(
                name="orders",
                row_count=distinct,
                columns=(
                    ColumnProfile(
                        name="customer_id",
                        dtype="object",
                        row_count=distinct,
                        null_count=0,
                        distinct_count=distinct,
                        sampled=False,
                        is_candidate_key_sampled=False,
                        declared_pk=False,
                        is_fk=True,
                        fk_target=("customers", "customer_id"),
                        pii_class=None,
                    ),
                ),
            ),
        ),
        relationships=(
            Relationship(
                parent_table="customers",
                parent_columns=("customer_id",),
                child_table="orders",
                child_columns=("customer_id",),
                namespace="customer_identity",
            ),
        ),
        profiled_at=datetime(2026, 5, 27, 0, 0, 0),
        decoy_engine_version="0.1.0",
    )


def _profile_email_counts(
    *, row_count: int, null_count: int, distinct_count: int | None
) -> Profile:
    """Two-table profile where `customers.email` carries explicit counts.

    Lets DE-11 tests exercise the non-null-output-row capacity contract
    (row_count - null_count) independently of the source distinct count,
    including distinct_count=None (unprofiled distinctness, valid counts).
    """
    email = ColumnProfile(
        name="email",
        dtype="int64",  # an integer key column: only such a count proves overflow at compile
        row_count=row_count,
        null_count=null_count,
        distinct_count=distinct_count,
        sampled=False,
        is_candidate_key_sampled=False,
        declared_pk=False,
        is_fk=False,
        fk_target=None,
        pii_class=None,
    )
    customers_id = ColumnProfile(
        name="customer_id",
        dtype="object",
        row_count=10,
        null_count=0,
        distinct_count=10,
        sampled=False,
        is_candidate_key_sampled=True,
        declared_pk=True,
        is_fk=False,
        fk_target=None,
        pii_class=None,
    )
    orders_fk = ColumnProfile(
        name="customer_id",
        dtype="object",
        row_count=10,
        null_count=0,
        distinct_count=10,
        sampled=False,
        is_candidate_key_sampled=False,
        declared_pk=False,
        is_fk=True,
        fk_target=("customers", "customer_id"),
        pii_class=None,
    )
    return Profile(
        schema_version=1,
        tables=(
            TableProfile(name="customers", row_count=10, columns=(customers_id, email)),
            TableProfile(name="orders", row_count=10, columns=(orders_fk,)),
        ),
        relationships=(
            Relationship(
                parent_table="customers",
                parent_columns=("customer_id",),
                child_table="orders",
                child_columns=("customer_id",),
                namespace="customer_identity",
            ),
        ),
        profiled_at=datetime(2026, 5, 27, 0, 0, 0),
        decoy_engine_version="0.1.0",
    )


def _config(cardinality: str, pool_size: int) -> dict:
    return {
        "global_settings": {"seed": 1, "on_pool_exhaustion": "fail"},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {
                        "name": "email",
                        "strategy": "faker_email",
                        "provider": "person_email",
                        "cardinality_mode": cardinality,
                        "pool_size": pool_size,
                    }
                ],
            }
        ],
        "relationships": [
            {
                "parent": {"table": "customers", "columns": ["customer_id"]},
                "children": [{"table": "orders", "columns": ["customer_id"]}],
                "orphan_policy": "fail",
                "namespace": "customer_identity",
            }
        ],
    }


class TestPoolCapacityPreFlight:
    def test_unique_pool_too_small_raises_with_fail_mode(self) -> None:
        """PoolCapacityError is a peer of PlanCompileError per the S5 spec
        exception hierarchy; compile_plan surfaces it as-is."""
        with pytest.raises(PoolCapacityError) as excinfo:
            compile_plan(
                _config("unique", pool_size=10),
                _profile_with_distinct("customers", "email", 50),
                decoy_engine_version="0.1.0",
                sources=NO_SOURCES,
            )
        assert excinfo.value.code == "uniqueness_impossible"

    def test_unique_pool_large_enough_passes(self) -> None:
        # DE-11: UNIQUE capacity is the non-null output-row count. The email
        # column has row_count = 50 * 10 = 500 non-null rows, so the pool must
        # hold >= 500 distinct values (the source distinct count of 50 is
        # irrelevant -- duplicate source values each get their own unique out).
        plan = compile_plan(
            _config("unique", pool_size=600),
            _profile_with_distinct("customers", "email", 50),
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
        assert plan is not None

    def test_unique_is_sized_on_distinct_sources_not_rows(self) -> None:
        """MASK-VALUE-KEYED S2: duplicate source values share one pool value, so 500 rows
        with 50 distinct sources fit a pool of 200."""
        plan = compile_plan(
            _config("unique", pool_size=200),
            _profile_with_distinct("customers", "email", 50),
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
        assert plan is not None

    def test_unique_always_raises_under_scale_up(self) -> None:
        """F3: uniqueness is a correctness contract, not a soft-cardinality
        preference. A too-small pool in UNIQUE mode hard-errors at compile
        regardless of on_pool_exhaustion. The prior code gated the whole
        check behind on_pool_exhaustion=='fail', so a default-config unique
        column compiled and then silently reused pool values at runtime."""
        config = _config("unique", pool_size=10)
        config["global_settings"]["on_pool_exhaustion"] = "scale_up"
        with pytest.raises(PoolCapacityError) as excinfo:
            compile_plan(
                config,
                _profile_with_distinct("customers", "email", 50),
                decoy_engine_version="0.1.0",
                sources=NO_SOURCES,
            )
        assert excinfo.value.code == "uniqueness_impossible"

    def test_unique_always_raises_under_fall_back(self) -> None:
        config = _config("unique", pool_size=10)
        config["global_settings"]["on_pool_exhaustion"] = "fall_back"
        with pytest.raises(PoolCapacityError) as excinfo:
            compile_plan(
                config,
                _profile_with_distinct("customers", "email", 50),
                decoy_engine_version="0.1.0",
                sources=NO_SOURCES,
            )
        assert excinfo.value.code == "uniqueness_impossible"

    def test_soft_mode_no_longer_defers_a_proven_overflow(self) -> None:
        """A match column whose exact distinct count exceeds the pool refuses under every
        `on_pool_exhaustion`: the keyed mode gives each source its own pool value."""
        config = _config("match_source_cardinality", pool_size=10)
        config["global_settings"]["on_pool_exhaustion"] = "scale_up"
        with pytest.raises(PoolCapacityError) as excinfo:
            compile_plan(
                config,
                _profile_with_distinct("customers", "email", 50),
                decoy_engine_version="0.1.0",
                sources=NO_SOURCES,
            )
        assert excinfo.value.code == "uniqueness_impossible"

    def test_soft_mode_fail_raises(self) -> None:
        """Soft modes still hard-error under on_pool_exhaustion=='fail'."""
        with pytest.raises(PoolCapacityError) as excinfo:
            compile_plan(
                _config("match_source_cardinality", pool_size=10),
                _profile_with_distinct("customers", "email", 50),
                decoy_engine_version="0.1.0",
                sources=NO_SOURCES,
            )
        assert excinfo.value.code == "uniqueness_impossible"

    def test_reuse_mode_skips_capacity_check(self) -> None:
        """REUSE doesn't need capacity guarantees; check is skipped even
        with pool_size < source distinct."""
        plan = compile_plan(
            _config("reuse", pool_size=10),
            _profile_with_distinct("customers", "email", 50),
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
        assert plan is not None

    def test_unique_nulls_reduce_required_capacity(self) -> None:
        """500 rows, 400 nulls, 100 distinct sources: a pool of 100 is sufficient."""
        plan = compile_plan(
            _config("unique", pool_size=100),
            _profile_email_counts(row_count=500, null_count=400, distinct_count=100),
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
        assert plan is not None

    def test_unique_nulls_pool_one_short_raises(self) -> None:
        """Same shape as above but pool 99 < 100 distinct sources: hard error."""
        with pytest.raises(PoolCapacityError) as excinfo:
            compile_plan(
                _config("unique", pool_size=99),
                _profile_email_counts(row_count=500, null_count=400, distinct_count=100),
                decoy_engine_version="0.1.0",
                sources=NO_SOURCES,
            )
        assert excinfo.value.code == "uniqueness_impossible"

    def test_unique_verifiable_when_distinct_count_none(self) -> None:
        """A profile with no distinct count proves nothing, so the check defers to the sampler."""
        plan = compile_plan(
            _config("unique", pool_size=100),
            _profile_email_counts(row_count=100, null_count=0, distinct_count=None),
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
        assert plan is not None


class TestR6PlanCompileSchema:
    """R6 reshape: deterministic_map -> deterministic: bool + cardinality_mode."""

    def test_deterministic_map_raises_rename_error(self) -> None:
        config = {
            "global_settings": {"seed": 1},
            "tables": [
                {
                    "name": "customers",
                    "columns": [
                        {
                            "name": "email",
                            "strategy": "faker_email",
                            "provider": "person_email",
                            "cardinality_mode": "deterministic_map",  # legacy
                            "namespace": "ns",
                        }
                    ],
                }
            ],
            "relationships": [
                {
                    "parent": {"table": "customers", "columns": ["customer_id"]},
                    "children": [{"table": "orders", "columns": ["customer_id"]}],
                    "orphan_policy": "fail",
                    "namespace": "customer_identity",
                }
            ],
        }
        with pytest.raises(PlanCompileError) as excinfo:
            compile_plan(
                config,
                _profile_with_distinct("customers", "email", 10),
                decoy_engine_version="0.1.0",
                sources=NO_SOURCES,
            )
        assert excinfo.value.code == "plan_schema_deterministic_map_renamed"
        # The migration instructions left the text with the summary-only change.
        assert_summary_text(excinfo.value)

    def test_deterministic_field_defaults_to_false(self) -> None:
        """Plan-compile accepts configs that omit `deterministic:`; it
        defaults to False."""
        config = _config("reuse", pool_size=100)
        plan = compile_plan(
            config,
            _profile_with_distinct("customers", "email", 10),
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
        per_table = dict(plan.seed_envelope.per_table)
        per_column = dict(per_table["customers"].per_column)
        assert per_column["email"].deterministic is False

    def test_deterministic_field_read_from_yaml(self) -> None:
        config = _config("reuse", pool_size=100)
        config["tables"][0]["columns"][0]["deterministic"] = True
        config["tables"][0]["columns"][0]["namespace"] = "ns_email"
        config["namespaces"] = {"ns_email": {"declared_by": ["customers.email"]}}
        plan = compile_plan(
            config,
            _profile_with_distinct("customers", "email", 10),
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
        per_table = dict(plan.seed_envelope.per_table)
        per_column = dict(per_table["customers"].per_column)
        assert per_column["email"].deterministic is True


class TestNoProfileMode:
    """F4: --no-profile compiles without source distinct counts. The two
    distinct-count-dependent checks are recorded in checks_skipped rather
    than checks_passed; the sampler checks the built pool before output."""

    def test_no_profile_unique_defers_to_the_sampler(self) -> None:
        """Without a profile the distinct count is unknown; the sampler checks the built pool."""
        plan = compile_plan(
            _config("unique", pool_size=10_000),
            _profile_with_distinct("customers", "email", 50),
            decoy_engine_version="0.1.0",
            no_profile=True,
            sources=NO_SOURCES,
        )
        assert "pool_capacity_pre_flight" in plan.plan_compile.checks_skipped

    def test_no_profile_soft_mode_marks_check_skipped(self) -> None:
        config = _config("match_source_cardinality", pool_size=10)
        plan = compile_plan(
            config,
            _profile_with_distinct("customers", "email", 50),
            decoy_engine_version="0.1.0",
            no_profile=True,
            sources=NO_SOURCES,
        )
        assert "pool_capacity_pre_flight" in plan.plan_compile.checks_skipped
        assert "basic_uniqueness_pre_flight" in plan.plan_compile.checks_skipped
        assert "pool_capacity_pre_flight" not in plan.plan_compile.checks_passed
        # Structural checks still run under --no-profile.
        assert "orphan_fk_policy_completeness" in plan.plan_compile.checks_passed

    def test_no_profile_reuse_compiles_clean(self) -> None:
        plan = compile_plan(
            _config("reuse", pool_size=10),
            _profile_with_distinct("customers", "email", 50),
            decoy_engine_version="0.1.0",
            no_profile=True,
            sources=NO_SOURCES,
        )
        assert plan.plan_compile.checks_skipped == (
            "basic_uniqueness_pre_flight",
            "pool_capacity_pre_flight",
            # B1 (S13): row 10 is profile-dependent, so it is skipped under
            # no_profile too (the execution-time guard backstops it).
            "null_bearing_int_unsupported",
            # §WHEN-NUMERIC: the when-gated string-output-on-numeric check is
            # profile-dependent, so it is skipped here too.
            "when_string_output_on_numeric_unsupported",
        )

    def test_profile_mode_leaves_checks_skipped_empty(self) -> None:
        """Sanity: the normal (profiled) path does not populate checks_skipped."""
        plan = compile_plan(
            _config("reuse", pool_size=100),
            _profile_with_distinct("customers", "email", 50),
            decoy_engine_version="0.1.0",
            sources=NO_SOURCES,
        )
        assert plan.plan_compile.checks_skipped == ()
