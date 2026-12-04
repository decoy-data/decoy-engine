"""Catalog of the ``route`` namespace: why generation keeps the whole-table route (GEN-STREAM-ALL).

Each code is one fixed decline of the streamed generation admission. The text names no column,
table or value."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = [
    "GEN_LEGACY_BY_ENTRIES_MALFORMED",
    "GEN_LEGACY_CATEGORICAL_CONDITION_ON",
    "GEN_LEGACY_CATEGORIES_NOT_A_NONEMPTY_LIST",
    "GEN_LEGACY_DERIVED",
    "GEN_LEGACY_DERIVED_AGGREGATE",
    "GEN_LEGACY_DETERMINISM_FRESH",
    "GEN_LEGACY_DUPLICATE_COLUMN_NAME",
    "GEN_LEGACY_FAKER_CUSTOM_OR_UNRESOLVED_PROVIDER",
    "GEN_LEGACY_FORMULA",
    "GEN_LEGACY_GROUPED_SERIES",
    "GEN_LEGACY_GROUP_KEY",
    "GEN_LEGACY_INHERIT_PARENT_INELIGIBLE",
    "GEN_LEGACY_INHERIT_PARENT_UNRESOLVED",
    "GEN_LEGACY_INHERIT_SELF",
    "GEN_LEGACY_INHERIT_VIA_NOT_EARLIER",
    "GEN_LEGACY_INT_CATEGORY_OUTSIDE_INT64",
    "GEN_LEGACY_LOOKUP_ALL_NULL_OUTPUT",
    "GEN_LEGACY_LOOKUP_EMPTY_TABLE",
    "GEN_LEGACY_LOOKUP_NAN_ENTRY",
    "GEN_LEGACY_LOOKUP_NULL_ENTRY",
    "GEN_LEGACY_LOOKUP_VALUE_TYPE",
    "GEN_LEGACY_LOOKUP_VALUE_TYPE_UNKNOWN",
    "GEN_LEGACY_MIXED_OR_UNSUPPORTED_CATEGORY_TYPES",
    "GEN_LEGACY_PROVIDER_BATCH",
    "GEN_LEGACY_PROVIDER_CUSTOM_CALLBACK",
    "GEN_LEGACY_PROVIDER_GROUP",
    "GEN_LEGACY_PROVIDER_UNRESOLVED",
    "GEN_LEGACY_REFERENCE_CARDINALITY_REPAIR",
    "GEN_LEGACY_REFERENCE_CYCLE",
    "GEN_LEGACY_REFERENCE_FITTED_FANOUT",
    "GEN_LEGACY_REFERENCE_PARENT_INELIGIBLE",
    "GEN_LEGACY_REFERENCE_PARENT_UNRESOLVED",
    "GEN_LEGACY_REFERENCE_TO_OWN_TABLE",
    "GEN_LEGACY_STATISTICAL_CONDITION_INELIGIBLE",
    "GEN_LEGACY_STATISTICAL_CONDITION_NOT_EARLIER",
    "GEN_LEGACY_STATISTICAL_DEPENDENT",
    "GEN_LEGACY_STATISTICAL_SPEC_UNKNOWN",
    "GEN_LEGACY_STATISTICAL_SPEC_UNPINNED",
    "GEN_LEGACY_STATISTICAL_TYPE_INFERRED",
    "GEN_LEGACY_STATISTICAL_UNTYPED",
    "GEN_LEGACY_UNIQUE",
    "GEN_LEGACY_UNIQUE_PAIR",
    "GEN_LEGACY_UNKNOWN_KIND",
    "GEN_LEGACY_WEIGHTS_DO_NOT_MATCH_CATEGORIES",
    "GEN_LEGACY_WINDOWED_DATE_ANCHOR_INELIGIBLE",
    "GEN_LEGACY_WINDOWED_DATE_ANCHOR_NOT_EARLIER",
    "GEN_LEGACY_WINDOWED_DATE_ANCHOR_NOT_IN_TABLE",
    "GEN_LEGACY_WINDOWED_DATE_ANCHOR_NOT_REPRODUCIBLE",
    "GEN_LEGACY_WINDOWED_DATE_ANCHOR_TYPE_UNSUPPORTED",
    "GEN_LEGACY_WINDOWED_DATE_ANCHOR_VIA",
]

_d = _catalog.route("decoy_engine.generation._admission")

GEN_LEGACY_UNIQUE = _d(
    "gen_legacy_unique",
    "A unique column needs the whole column at once, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_DERIVED = _d(
    "gen_legacy_derived",
    "A derived column reads its sibling columns row by row, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_FORMULA = _d(
    "gen_legacy_formula",
    "A formula column is coerced as a whole column, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_GROUPED_SERIES = _d(
    "gen_legacy_grouped_series",
    "A grouped series sorts by group and restores order, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_DERIVED_AGGREGATE = _d(
    "gen_legacy_derived_aggregate",
    "A derived aggregate reduces a whole column, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_GROUP_KEY = _d(
    "gen_legacy_group_key",
    "A group key needs group-scoped keys across the table, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_INHERIT_SELF = _d(
    "gen_legacy_inherit_self",
    "An inherit column reads its own table, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_PROVIDER_BATCH = _d(
    "gen_legacy_provider_batch",
    "The provider draw path has no batch stream, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_PROVIDER_GROUP = _d(
    "gen_legacy_provider_group",
    "A composite provider column draws a group of fields, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_PROVIDER_CUSTOM_CALLBACK = _d(
    "gen_legacy_provider_custom_callback",
    "A custom provider callback has no batch-stable output, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_PROVIDER_UNRESOLVED = _d(
    "gen_legacy_provider_unresolved",
    "The provider name does not resolve to a registered provider, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_CATEGORICAL_CONDITION_ON = _d(
    "gen_legacy_categorical_condition_on",
    "A conditional categorical column reads a sibling row by row, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_CATEGORIES_NOT_A_NONEMPTY_LIST = _d(
    "gen_legacy_categories_not_a_nonempty_list",
    "The categories are not a non-empty list, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_WEIGHTS_DO_NOT_MATCH_CATEGORIES = _d(
    "gen_legacy_weights_do_not_match_categories",
    "The weights do not match the categories, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_BY_ENTRIES_MALFORMED = _d(
    "gen_legacy_by_entries_malformed",
    "The conditional category entries are malformed, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_INT_CATEGORY_OUTSIDE_INT64 = _d(
    "gen_legacy_int_category_outside_int64",
    "An integer category is outside the 64-bit range, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_MIXED_OR_UNSUPPORTED_CATEGORY_TYPES = _d(
    "gen_legacy_mixed_or_unsupported_category_types",
    "The categories are not one supported scalar type, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_REFERENCE_TO_OWN_TABLE = _d(
    "gen_legacy_reference_to_own_table",
    "A reference column points at its own table, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_REFERENCE_CARDINALITY_REPAIR = _d(
    "gen_legacy_reference_cardinality_repair",
    "A reference with a per-parent count bound needs repair over the whole column, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_REFERENCE_FITTED_FANOUT = _d(
    "gen_legacy_reference_fitted_fanout",
    "A reference with a fitted fan-out needs the whole column, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_REFERENCE_PARENT_UNRESOLVED = _d(
    "gen_legacy_reference_parent_unresolved",
    "A reference column names a parent column that is not in the plan, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_REFERENCE_PARENT_INELIGIBLE = _d(
    "gen_legacy_reference_parent_ineligible",
    "A reference column's parent column cannot stream, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_REFERENCE_CYCLE = _d(
    "gen_legacy_reference_cycle",
    "Reference columns form a cycle, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_UNIQUE_PAIR = _d(
    "gen_legacy_unique_pair",
    "A column in a unique_together pair needs the whole column, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_DETERMINISM_FRESH = _d(
    "gen_legacy_determinism_fresh",
    "A column with fresh determinism has no repeatable stream, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_WINDOWED_DATE_ANCHOR_VIA = _d(
    "gen_legacy_windowed_date_anchor_via",
    "A windowed date anchored through a reference needs the parent row, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_WINDOWED_DATE_ANCHOR_NOT_IN_TABLE = _d(
    "gen_legacy_windowed_date_anchor_not_in_table",
    "A windowed date anchor is not a column of its table, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_WINDOWED_DATE_ANCHOR_NOT_EARLIER = _d(
    "gen_legacy_windowed_date_anchor_not_earlier",
    "A windowed date anchor is not an earlier column, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_WINDOWED_DATE_ANCHOR_NOT_REPRODUCIBLE = _d(
    "gen_legacy_windowed_date_anchor_not_reproducible",
    "A windowed date anchor cannot be reproduced per row, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_WINDOWED_DATE_ANCHOR_INELIGIBLE = _d(
    "gen_legacy_windowed_date_anchor_ineligible",
    "A windowed date anchor column cannot stream, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_WINDOWED_DATE_ANCHOR_TYPE_UNSUPPORTED = _d(
    "gen_legacy_windowed_date_anchor_type_unsupported",
    "A windowed date anchor has an unsupported type, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_LOOKUP_EMPTY_TABLE = _d(
    "gen_legacy_lookup_empty_table",
    "A lookup column is in a table with no rows, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_LOOKUP_ALL_NULL_OUTPUT = _d(
    "gen_legacy_lookup_all_null_output",
    "A lookup column emits only nulls, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_LOOKUP_VALUE_TYPE_UNKNOWN = _d(
    "gen_legacy_lookup_value_type_unknown",
    "The lookup list value type is not known before the draw, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_LOOKUP_NULL_ENTRY = _d(
    "gen_legacy_lookup_null_entry",
    "A lookup list holds a null entry, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_LOOKUP_NAN_ENTRY = _d(
    "gen_legacy_lookup_nan_entry",
    "A lookup list holds a NaN entry, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_LOOKUP_VALUE_TYPE = _d(
    "gen_legacy_lookup_value_type",
    "A lookup list is not one scalar type, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_INHERIT_PARENT_UNRESOLVED = _d(
    "gen_legacy_inherit_parent_unresolved",
    "An inherit column names a parent that is not in the plan, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_INHERIT_VIA_NOT_EARLIER = _d(
    "gen_legacy_inherit_via_not_earlier",
    "An inherit column's via reference is not an earlier column, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_INHERIT_PARENT_INELIGIBLE = _d(
    "gen_legacy_inherit_parent_ineligible",
    "An inherit column's parent cannot stream, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_STATISTICAL_DEPENDENT = _d(
    "gen_legacy_statistical_dependent",
    "A statistical column depends on a column that cannot stream, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_STATISTICAL_SPEC_UNKNOWN = _d(
    "gen_legacy_statistical_spec_unknown",
    "A statistical column has no compiled spec, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_STATISTICAL_SPEC_UNPINNED = _d(
    "gen_legacy_statistical_spec_unpinned",
    "A statistical column's spec is not pinned to a snapshot, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_STATISTICAL_TYPE_INFERRED = _d(
    "gen_legacy_statistical_type_inferred",
    "A statistical column has no declared cell format, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_STATISTICAL_UNTYPED = _d(
    "gen_legacy_statistical_untyped",
    "A statistical column has no declared type, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_STATISTICAL_CONDITION_NOT_EARLIER = _d(
    "gen_legacy_statistical_condition_not_earlier",
    "A statistical condition column is not an earlier column, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_STATISTICAL_CONDITION_INELIGIBLE = _d(
    "gen_legacy_statistical_condition_ineligible",
    "A statistical condition column cannot stream, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_FAKER_CUSTOM_OR_UNRESOLVED_PROVIDER = _d(
    "gen_legacy_faker_custom_or_unresolved_provider",
    "A faker column uses a custom or unresolved provider, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_DUPLICATE_COLUMN_NAME = _d(
    "gen_legacy_duplicate_column_name",
    "A table repeats a column name, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
GEN_LEGACY_UNKNOWN_KIND = _d(
    "gen_legacy_unknown_kind",
    "A column has a generator kind that has no streamed route, so generation keeps the whole-table route.",
    since=UNRELEASED,
)
