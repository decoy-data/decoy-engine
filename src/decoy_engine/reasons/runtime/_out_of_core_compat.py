"""Catalog of the ``runtime`` namespace: the out-of-core route's compatibility rejections.

Each code is the stable reason the compatibility check gives for a plan the out-of-core route
cannot run. Preflight and the routing evidence pass these symbols, so a forced out-of-core run and
the compatibility query name the same refusal.
"""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = [
    "OUT_OF_CORE_CHILD_DISPATCH_UNSUPPORTED",
    "OUT_OF_CORE_COMPOSITE_FK_CHAIN_UNSUPPORTED",
    "OUT_OF_CORE_COMPOSITE_FK_SCALAR_CHILD_UNSUPPORTED",
    "OUT_OF_CORE_COMPOSITE_GROUP_UNCOVERED",
    "OUT_OF_CORE_CROSS_ROW_STRATEGY_UNSUPPORTED",
    "OUT_OF_CORE_DYNAMIC_OUTPUT_TYPE_UNSUPPORTED",
    "OUT_OF_CORE_FK_ARITY_MISMATCH",
    "OUT_OF_CORE_NON_SCALAR_WORK_UNSUPPORTED",
    "OUT_OF_CORE_NO_RELATIONSHIPS",
    "OUT_OF_CORE_PARENT_NAMESPACE_MISSING",
    "OUT_OF_CORE_RELATIONSHIP_CYCLE_UNSUPPORTED",
    "OUT_OF_CORE_ROW_ERROR_STRATEGY_UNSUPPORTED",
    "OUT_OF_CORE_SELF_REFERENTIAL_FK_UNSUPPORTED",
    "OUT_OF_CORE_WHEN_PREDICATE_UNSUPPORTED",
    "OUT_OF_CORE_WHOLE_COLUMN_AGGREGATION_UNSUPPORTED",
]

_d = _catalog.runtime("ExecutionError")

OUT_OF_CORE_CHILD_DISPATCH_UNSUPPORTED = _d(
    "out_of_core_child_dispatch_unsupported",
    "Out of core child dispatch unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_COMPOSITE_FK_CHAIN_UNSUPPORTED = _d(
    "out_of_core_composite_fk_chain_unsupported",
    "Out of core composite fk chain unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_COMPOSITE_FK_SCALAR_CHILD_UNSUPPORTED = _d(
    "out_of_core_composite_fk_scalar_child_unsupported",
    "Out of core composite fk scalar child unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_COMPOSITE_GROUP_UNCOVERED = _d(
    "out_of_core_composite_group_uncovered",
    "Out of core composite group uncovered.",
    since=UNRELEASED,
)
OUT_OF_CORE_CROSS_ROW_STRATEGY_UNSUPPORTED = _d(
    "out_of_core_cross_row_strategy_unsupported",
    "Out of core cross row strategy unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_DYNAMIC_OUTPUT_TYPE_UNSUPPORTED = _d(
    "out_of_core_dynamic_output_type_unsupported",
    "Out of core dynamic output type unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_FK_ARITY_MISMATCH = _d(
    "out_of_core_fk_arity_mismatch", "Out of core fk arity mismatch.", since=UNRELEASED
)
OUT_OF_CORE_NO_RELATIONSHIPS = _d(
    "out_of_core_no_relationships", "Out of core no relationships.", since=UNRELEASED
)
OUT_OF_CORE_NON_SCALAR_WORK_UNSUPPORTED = _d(
    "out_of_core_non_scalar_work_unsupported",
    "Out of core non scalar work unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_PARENT_NAMESPACE_MISSING = _d(
    "out_of_core_parent_namespace_missing",
    "Out of core parent namespace missing.",
    since=UNRELEASED,
)
OUT_OF_CORE_RELATIONSHIP_CYCLE_UNSUPPORTED = _d(
    "out_of_core_relationship_cycle_unsupported",
    "Out of core relationship cycle unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_ROW_ERROR_STRATEGY_UNSUPPORTED = _d(
    "out_of_core_row_error_strategy_unsupported",
    "Out of core row error strategy unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_SELF_REFERENTIAL_FK_UNSUPPORTED = _d(
    "out_of_core_self_referential_fk_unsupported",
    "Out of core self referential fk unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_WHEN_PREDICATE_UNSUPPORTED = _d(
    "out_of_core_when_predicate_unsupported",
    "Out of core when predicate unsupported.",
    since=UNRELEASED,
)
OUT_OF_CORE_WHOLE_COLUMN_AGGREGATION_UNSUPPORTED = _d(
    "out_of_core_whole_column_aggregation_unsupported",
    "Out of core whole column aggregation unsupported.",
    since=UNRELEASED,
)
