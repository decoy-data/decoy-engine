"""Column-access declarations and the writer query, shared by execution and verification.

Both packages import this one registry downward, so the chunked carry, native admission and
the post-scan cannot disagree on which columns a config entry reads or writes.
"""

from __future__ import annotations

from decoy_engine.contracts.strategy_requirements import SIBLING_REFERENCE_KEYS
from decoy_engine.plan.column_access._anchors import (
    group_by_sibling,
    source_anchor_sibling,
    windowed_date_anchor,
)
from decoy_engine.plan.column_access._bindings import (
    ColumnBinding,
    ProviderBindings,
    config_declarations,
    plan_bindings,
    resolve_provider_bindings,
)
from decoy_engine.plan.column_access._date_reads import (
    config_date_reads,
    date_strategy_columns,
    plan_date_reads,
)
from decoy_engine.plan.column_access._declarations import (
    OWN_TARGET_CREATES,
    OWN_TARGET_SOURCE,
    PASSTHROUGH_OUTPUT_IS_INPUT,
    SURFACE_DECLARATIONS,
    ColumnAccess,
    column_access,
    composite_group,
    composite_provider_offenders,
    created_columns,
    creates_own_target,
    declared_access,
    handler_written_columns,
    has_when,
    predicate_names,
    provider_is_composite,
    scalar_creating_reads,
    touched_columns,
)
from decoy_engine.plan.column_access._transform_ops import transform_op_writes
from decoy_engine.plan.column_access._writes import (
    ChildKey,
    KnownEmpty,
    KnownSet,
    TableWrites,
    Unknown,
    config_child_keys,
    may_write,
    written_columns_by_table,
)

__all__ = [
    "OWN_TARGET_CREATES",
    "OWN_TARGET_SOURCE",
    "PASSTHROUGH_OUTPUT_IS_INPUT",
    "SIBLING_REFERENCE_KEYS",
    "SURFACE_DECLARATIONS",
    "ChildKey",
    "ColumnAccess",
    "ColumnBinding",
    "KnownEmpty",
    "KnownSet",
    "ProviderBindings",
    "TableWrites",
    "Unknown",
    "column_access",
    "composite_group",
    "composite_provider_offenders",
    "config_child_keys",
    "config_date_reads",
    "config_declarations",
    "created_columns",
    "creates_own_target",
    "date_strategy_columns",
    "declared_access",
    "group_by_sibling",
    "handler_written_columns",
    "has_when",
    "may_write",
    "plan_bindings",
    "plan_date_reads",
    "predicate_names",
    "provider_is_composite",
    "resolve_provider_bindings",
    "scalar_creating_reads",
    "source_anchor_sibling",
    "touched_columns",
    "transform_op_writes",
    "windowed_date_anchor",
    "written_columns_by_table",
]
