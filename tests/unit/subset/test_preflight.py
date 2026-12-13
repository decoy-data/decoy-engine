"""SS1 preflight tests. Includes acceptance test 4 (fail-closed preflight).

The "blocks SS2/SS3" half of acceptance test 4 (`plan_subset` raises and
`compute_closure` never runs) lives in
`tests/integration/subset/test_preflight_blocks_pipeline.py`: it needs
`_api.plan_subset`, which is orchestration built in a later slice (SS4/SS5),
not the preflight module this file exercises.
"""

from __future__ import annotations

import pytest

from decoy_engine.subset._edges import relationships_from_config
from decoy_engine.subset._errors import SubsetPreflightError
from decoy_engine.subset._preflight import run_subset_preflight
from decoy_engine.subset._types import SeedSpec, SubsetSource
from tests.unit.subset.conftest import make_parquet, rel


def test_type_mismatch_fails_closed(tmp_path) -> None:
    customers_path = make_parquet(tmp_path, "customers", {"id": ["007", "008"]})
    orders_path = make_parquet(tmp_path, "orders", {"customer_id": [7, 8]})
    sources = {
        "customers": SubsetSource(path=customers_path, format="parquet"),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_id",)),)

    report = run_subset_preflight(sources=sources, relationships=relationships)
    assert report.passed is False
    assert len(report.failures) == 1
    failure = report.failures[0]
    assert failure.code == "subset_relationship_type_mismatch"
    assert failure.relationship == "customers.id -> orders.customer_id"
    assert "String" in failure.message
    assert "Int64" in failure.message


_CANARY = "DECOY_CANARY_F31_7Q4Z"


def _enum_edge_report(tmp_path, enum_side, other_data, other_dtype):
    """One FK edge with the Enum key on `enum_side` ("parent" or "child")."""
    import polars as pl

    enum_data, enum_dtype = [_CANARY], pl.Enum([_CANARY])
    if enum_side == "parent":
        p_data, p_dtype, c_data, c_dtype = enum_data, enum_dtype, other_data, other_dtype
    else:
        p_data, p_dtype, c_data, c_dtype = other_data, other_dtype, enum_data, enum_dtype
    customers_path = make_parquet(tmp_path, "customers", {"id": p_data}, schema={"id": p_dtype})
    orders_path = make_parquet(
        tmp_path, "orders", {"customer_id": c_data}, schema={"customer_id": c_dtype}
    )
    sources = {
        "customers": SubsetSource(path=customers_path, format="parquet"),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_id",)),)
    return run_subset_preflight(sources=sources, relationships=relationships)


@pytest.mark.parametrize("enum_side", ["parent", "child"])
def test_type_mismatch_message_omits_enum_categories(tmp_path, enum_side) -> None:
    import polars as pl

    report = _enum_edge_report(tmp_path, enum_side, [1], pl.Int64)
    failure = report.failures[0]
    assert failure.code == "subset_relationship_type_mismatch"
    assert _CANARY not in failure.message
    assert "Enum" in failure.message


@pytest.mark.parametrize("enum_side", ["parent", "child"])
def test_float_key_message_omits_enum_categories(tmp_path, enum_side) -> None:
    import polars as pl

    report = _enum_edge_report(tmp_path, enum_side, [1.0], pl.Float64)
    failure = report.failures[0]
    assert failure.code == "subset_relationship_key_float_unsupported"
    assert _CANARY not in failure.message
    assert "Enum" in failure.message


def test_unsupported_format_message_omits_format_string(tmp_path) -> None:
    from decoy_engine.subset import FanOutPolicy, plan_subset

    url_canary = "https://user:DECOY_CANARY_F31_7Q4Z@example.invalid/x"
    orders_path = make_parquet(tmp_path, "orders", {"customer_id": [1, 2]})
    sources = {
        "customers": SubsetSource(path=str(tmp_path / "c.csv"), format=url_canary),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_id",)),)
    report = run_subset_preflight(sources=sources, relationships=relationships)
    assert report.failures[0].code == "subset_requires_parquet"
    assert "convert to Parquet for subsetting" in report.failures[0].message
    assert "DECOY_CANARY" not in report.failures[0].message
    with pytest.raises(SubsetPreflightError) as exc_info:
        plan_subset(
            sources=sources,
            relationships=relationships,
            seeds=(),
            policy=FanOutPolicy(),
            job_seed=b"x" * 32,
            engine_version="0",
        )
    assert "DECOY_CANARY" not in str(exc_info.value)


def test_half_declared_composite_fails_via_relationships_from_config() -> None:
    config = {
        "relationships": [
            {
                "parent": {"table": "a", "columns": ["k1", "k2"]},
                "children": [{"table": "b", "columns": ["k1"]}],
                "orphan_policy": "preserve",
            }
        ]
    }
    with pytest.raises(SubsetPreflightError) as excinfo:
        relationships_from_config(config)
    assert excinfo.value.code == "subset_relationship_composite_length"
    failure = excinfo.value.report.failures[0]
    assert "2" in failure.message
    assert "1" in failure.message


def test_dangling_column_fails_closed(tmp_path) -> None:
    customers_path = make_parquet(tmp_path, "customers", {"id": [1, 2]})
    orders_path = make_parquet(tmp_path, "orders", {"other_col": [1, 2]})
    sources = {
        "customers": SubsetSource(path=customers_path, format="parquet"),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_ref",)),)
    report = run_subset_preflight(sources=sources, relationships=relationships)
    assert report.passed is False
    failure = report.failures[0]
    assert failure.code == "subset_relationship_column_missing"
    assert "customer_ref" in failure.message
    assert "orders" in failure.message
    assert "other_col" in failure.message


def test_int32_parent_int64_child_compat_passes(tmp_path) -> None:
    customers_path = make_parquet(
        tmp_path, "customers", {"id": [1, 2]}, schema={"id": __import__("polars").Int32}
    )
    orders_path = make_parquet(tmp_path, "orders", {"customer_id": [1, 2]})
    sources = {
        "customers": SubsetSource(path=customers_path, format="parquet"),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_id",), policy="preserve"),)
    report = run_subset_preflight(sources=sources, relationships=relationships)
    assert report.passed is True


def test_string_string_compat_passes(tmp_path) -> None:
    customers_path = make_parquet(tmp_path, "customers", {"id": ["a", "b"]})
    orders_path = make_parquet(tmp_path, "orders", {"customer_id": ["a", "b"]})
    sources = {
        "customers": SubsetSource(path=customers_path, format="parquet"),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_id",)),)
    report = run_subset_preflight(sources=sources, relationships=relationships)
    assert report.passed is True


def test_float_key_rejected(tmp_path) -> None:
    import polars as pl

    customers_path = make_parquet(
        tmp_path, "customers", {"id": [1.0, 2.0]}, schema={"id": pl.Float64}
    )
    orders_path = make_parquet(
        tmp_path, "orders", {"customer_id": [1.0, 2.0]}, schema={"customer_id": pl.Float64}
    )
    sources = {
        "customers": SubsetSource(path=customers_path, format="parquet"),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_id",)),)
    report = run_subset_preflight(sources=sources, relationships=relationships)
    assert report.passed is False
    assert report.failures[0].code == "subset_relationship_key_float_unsupported"


def test_csv_source_rejected_with_guidance(tmp_path) -> None:
    orders_path = make_parquet(tmp_path, "orders", {"customer_id": [1, 2]})
    sources = {
        "customers": SubsetSource(path=str(tmp_path / "customers.csv"), format="csv"),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_id",)),)
    report = run_subset_preflight(sources=sources, relationships=relationships)
    assert report.passed is False
    assert report.failures[0].code == "subset_requires_parquet"
    assert "convert to Parquet for subsetting" in report.failures[0].message


@pytest.mark.parametrize(
    ("policy", "expect_passed", "expect_warning"),
    [
        ("fail", False, False),
        ("warn", True, True),
        ("preserve", True, False),
    ],
)
def test_orphan_prescan_matches_fk_validity_semantics(
    tmp_path, policy, expect_passed, expect_warning
) -> None:
    customers_path = make_parquet(tmp_path, "customers", {"id": [1, 2]})
    orders_path = make_parquet(tmp_path, "orders", {"customer_id": [1, 1, 3, None]})
    sources = {
        "customers": SubsetSource(path=customers_path, format="parquet"),
        "orders": SubsetSource(path=orders_path, format="parquet"),
    }
    relationships = (rel("customers", ("id",), "orders", ("customer_id",), policy=policy),)
    report = run_subset_preflight(sources=sources, relationships=relationships)
    assert report.passed is expect_passed
    # Source-orphan failures (unlike schema-level 5.0-5.3 failures) still populate
    # `edges`: 5.4 runs and reports per-edge counts regardless of orphan_policy.
    edge_report = report.edges[0]
    assert edge_report.child_row_count == 4
    assert edge_report.non_null_child_key_count == 3
    assert edge_report.parent_match_count == 2
    assert edge_report.source_orphan_count == 1
    if policy == "fail":
        assert any(f.code == "subset_source_orphans" for f in report.failures)
    if expect_warning:
        assert len(report.warnings) == 1


def test_edgeless_seed_table_requires_parquet(tmp_path) -> None:
    """LOW-1 (dennis review): a seed table with no relationship edge must
    still be parquet-gated. Without this, `_keys.load_key_frames` would
    unconditionally `scan_parquet` a csv-declared seed table and surface a
    raw polars error instead of the clean `subset_requires_parquet` guidance.
    """
    standalone_path = make_parquet(tmp_path, "standalone", {"id": [1, 2]})
    sources = {
        "standalone": SubsetSource(path=standalone_path, format="csv"),
    }
    seeds = (SeedSpec(table="standalone", mode="sample", key_columns=("id",), fraction=1.0),)
    report = run_subset_preflight(sources=sources, relationships=(), seeds=seeds)
    assert report.passed is False
    assert report.failures[0].code == "subset_requires_parquet"
    assert "convert to Parquet for subsetting" in report.failures[0].message


def test_edgeless_seed_table_with_parquet_passes(tmp_path) -> None:
    """A disconnected but correctly-formatted seed table passes preflight cleanly."""
    standalone_path = make_parquet(tmp_path, "standalone", {"id": [1, 2]})
    sources = {
        "standalone": SubsetSource(path=standalone_path, format="parquet"),
    }
    seeds = (SeedSpec(table="standalone", mode="sample", key_columns=("id",), fraction=1.0),)
    report = run_subset_preflight(sources=sources, relationships=(), seeds=seeds)
    assert report.passed is True


def test_seed_dtype_label_groups_match_polars_predicates() -> None:
    """`_dtype_label` derives from `dtype_family`; its groups must track polars."""
    import polars as pl

    from decoy_engine.subset._seed import _dtype_label

    for dt in (pl.Int8, pl.Int16, pl.Int32, pl.Int64, pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64):
        assert _dtype_label(dt()) == "integer"
    for dt in (pl.Float32, pl.Float64):
        assert _dtype_label(dt()) == "float"
    assert _dtype_label(pl.Enum([_CANARY])) == "enum"
    assert _dtype_label(pl.Categorical()) == "string"
    assert _dtype_label(pl.String()) == "string"
    assert _dtype_label(pl.Boolean()) == "boolean"
    assert _dtype_label(pl.Date()) == "date"
    assert _dtype_label(pl.Datetime("us", "UTC")) == "datetime"
    assert _dtype_label(pl.List(pl.Int64)) == "other"
    assert _dtype_label(pl.Decimal(10, 2)) == "other"
