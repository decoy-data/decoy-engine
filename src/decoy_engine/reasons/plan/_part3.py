"""Catalog of the ``plan`` namespace, part 3."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED
from decoy_engine.reasons._types import Phase

__all__ = [
    "COLUMN_SHAPE_FORMAT_UNUSED",
    "COLUMN_SHAPE_MISMATCH",
    "COLUMN_SHAPE_REQUIRED",
    "COMPOSITE_KEEP_INVALID",
    "CONFIG_CONTAINER_INVALID",
    "CONFIG_VALUE_NOT_JSON",
    "DEDUPE_UNSUPPORTED_TYPE",
    "EMAIL_MASK_KEEP_INVALID",
    "EMAIL_MASK_OPTION_UNKNOWN",
    "EMAIL_MASK_RELATIONSHIP_ENDS_DIFFER",
    "EMAIL_MASK_REQUIRES_NAMESPACE",
    "EMAIL_MASK_SETTING_UNSUPPORTED",
    "EMAIL_MASK_UNSUPPORTED_IN_NESTED",
    "FPE_KEEP_BIN_INVALID",
    "FPE_KEEP_BIN_NON_FPE_STRATEGY",
    "FPE_KEEP_BIN_REQUIRES_LUHN",
    "GENERATE_CATEGORIES_MIXED",
    "GENERATE_COLUMN_FORWARD_REFERENCE",
    "GENERATE_FAKER_KWARGS_UNKNOWN",
    "GENERATE_FAKER_TYPE_IS_DOMAIN_PROVIDER",
    "GENERATE_FAKER_TYPE_UNKNOWN",
    "GENERATE_FORMULA_NAME_UNKNOWN",
    "GENERATE_FORMULA_NUMBER_USED_AS_TEXT",
    "GENERATE_FORMULA_REFERENCE_MISSING",
    "GENERATE_FORMULA_REFERENCE_UNKNOWN",
    "GENERATE_FORMULA_TEMPLATE_SYNTAX",
    "GENERATE_LOCALE_UNKNOWN",
    "GENERATE_OPTION_INVALID",
    "GENERATE_PROVIDER_FIELD_DUPLICATE",
    "GENERATE_PROVIDER_FIELD_REQUIRED",
    "GENERATE_PROVIDER_FIELD_UNEXPECTED",
    "GENERATE_PROVIDER_FIELD_UNKNOWN",
    "GENERATE_PROVIDER_GROUP_MISMATCH",
    "GENERATE_PROVIDER_LOCALE_UNSUPPORTED",
    "GENERATE_PROVIDER_UNKNOWN",
    "GENERATE_PROVIDER_UNSUPPORTED",
    "GROUPED_SERIES_GROUP_BY_EQUALS_ORDER_BY",
    "IP_PREFIX_KEEP_INVALID",
    "IP_PREFIX_OPTION_UNKNOWN",
    "IP_PREFIX_RELATIONSHIP_KEY_UNSUPPORTED",
    "IP_PREFIX_REQUIRES_NAMESPACE",
    "IP_PREFIX_SETTING_UNSUPPORTED",
    "IP_PREFIX_UNSUPPORTED_IN_NESTED",
    "LOOKUP_COLUMN_MISSING",
    "LOOKUP_FILE_EMPTY",
    "LOOKUP_FILE_FORMAT_UNSUPPORTED",
    "LOOKUP_FILE_TOO_LARGE",
    "LOOKUP_FILE_UNREADABLE",
    "LOOKUP_NOT_PINNED",
    "LOOKUP_PINNED_DIGEST_MISMATCH",
    "LOOKUP_TOO_MANY_ENTRIES",
    "LOOKUP_WEIGHT_INVALID",
    "NAMESPACE_RESERVED",
    "PINNED_LOOKUP_UNSUPPORTED",
    "PINNED_PROVIDER_UNSUPPORTED",
    "PINNED_RELATIONAL_OPTION_UNSUPPORTED",
    "PLAN_RECOMPILE_REQUIRED",
    "PLAN_VERSION_UNSUPPORTED",
    "POOL_SIZE_NOT_INTEGER",
    "REFERENCE_WEIGHTS_LENGTH_MISMATCH",
    "RELATIONSHIP_CHILD_RULE_DIFFERS",
    "RELATIONSHIP_CHILD_RULE_MISMATCH",
    "RELATIONSHIP_KEY_ORDER_UNSUPPORTED",
    "RELATIONSHIP_ORPHAN_POLICY_UNMASKED",
    "RELATIONSHIP_PARENT_NOT_UNIQUE",
    "SORT_UNSUPPORTED_TYPE",
    "STATISTICAL_HIGH_CARDINALITY_REQUIRES_REAL_CATEGORIES",
    "STATISTICAL_HIGH_CARDINALITY_SNAPSHOT_MISMATCH",
    "STATISTICAL_JOINT_MISSING",
    "STATISTICAL_KIND_UNSUPPORTED",
    "STATISTICAL_OTHER_MODE_INVALID",
    "STATISTICAL_REAL_CATEGORIES_NOT_ALLOWED",
    "STATISTICAL_SNAPSHOT_INDEX_OUT_OF_RANGE",
    "STATISTICAL_SNAPSHOT_SCHEMA_MISMATCH",
    "STATISTICAL_SNAPSHOT_UNREADABLE",
    "STATISTICAL_SNAPSHOT_VALUES_REDACTED",
    "STATISTICAL_SPEC_NOT_PINNED",
    "STATISTICAL_STATS_DEGENERATE",
    "STORED_SHAPE_UNKNOWN",
    "STRATEGY_OPTION_UNKNOWN",
    "STRATEGY_OPTION_VALUE_INVALID",
    "TOP_CODE_INVALID_FLOOR",
]

_d = _catalog.plan("StatisticalSpecError")

STATISTICAL_HIGH_CARDINALITY_REQUIRES_REAL_CATEGORIES = _d(
    "statistical_high_cardinality_requires_real_categories",
    "Statistical high cardinality requires real categories.",
)
STATISTICAL_HIGH_CARDINALITY_SNAPSHOT_MISMATCH = _d(
    "statistical_high_cardinality_snapshot_mismatch",
    "Statistical high cardinality snapshot mismatch.",
)
STATISTICAL_JOINT_MISSING = _d("statistical_joint_missing", "Statistical joint missing.")
STATISTICAL_KIND_UNSUPPORTED = _d("statistical_kind_unsupported", "Statistical kind unsupported.")
STATISTICAL_OTHER_MODE_INVALID = _d(
    "statistical_other_mode_invalid", "Statistical other mode invalid."
)
STATISTICAL_REAL_CATEGORIES_NOT_ALLOWED = _d(
    "statistical_real_categories_not_allowed", "Statistical real categories not allowed."
)
STATISTICAL_SNAPSHOT_INDEX_OUT_OF_RANGE = _d(
    "statistical_snapshot_index_out_of_range", "Statistical snapshot index out of range."
)
STATISTICAL_SNAPSHOT_SCHEMA_MISMATCH = _d(
    "statistical_snapshot_schema_mismatch", "Statistical snapshot schema mismatch."
)
STATISTICAL_SNAPSHOT_UNREADABLE = _d(
    "statistical_snapshot_unreadable", "Statistical snapshot unreadable."
)
STATISTICAL_SNAPSHOT_VALUES_REDACTED = _d(
    "statistical_snapshot_values_redacted",
    "Statistical snapshot values redacted.",
    since="1.11.0",
)
STATISTICAL_SPEC_NOT_PINNED = _d("statistical_spec_not_pinned", "Statistical spec not pinned.")
STATISTICAL_STATS_DEGENERATE = _d("statistical_stats_degenerate", "Statistical stats degenerate.")

_d = _catalog.plan("decoy_engine.execution._transforms")

DEDUPE_UNSUPPORTED_TYPE = _d("dedupe_unsupported_type", "Dedupe unsupported type.")
SORT_UNSUPPORTED_TYPE = _d("sort_unsupported_type", "Sort unsupported type.")

_d = _catalog.plan("decoy_engine.plan._checks_top_code")

TOP_CODE_INVALID_FLOOR = _d("top_code_invalid_floor", "Top code invalid floor.")

# Summaries double as the refusal text plan checks show, so they never name a value.
_d = _catalog.plan("PlanCompileError")

NAMESPACE_RESERVED = _d(
    "namespace_reserved", "A namespace is reserved for the engine.", since="1.48.0"
)
PLAN_RECOMPILE_REQUIRED = _d(
    "plan_recompile_required",
    "A stored plan was written by an older engine; compile it again from its config.",
    since="1.33.0",
)
PLAN_VERSION_UNSUPPORTED = _d(
    "plan_version_unsupported",
    "A stored plan has a plan_version this engine does not support.",
    since="1.33.0",
)
# email_mask plan rules. The refusal path names the table, the column and the key.
EMAIL_MASK_KEEP_INVALID = _d(
    "email_mask_keep_invalid",
    "An email_mask column needs provider_config.keep set to `domain` or `domain_class`.",
    since=UNRELEASED,
)
EMAIL_MASK_OPTION_UNKNOWN = _d(
    "email_mask_option_unknown",
    "An email_mask column accepts no provider_config key other than `keep`.",
    since=UNRELEASED,
)
EMAIL_MASK_RELATIONSHIP_ENDS_DIFFER = _d(
    "email_mask_relationship_ends_differ",
    "A relationship key cannot run email_mask under these column settings or orphan policies.",
    since=UNRELEASED,
)
EMAIL_MASK_REQUIRES_NAMESPACE = _d(
    "email_mask_requires_namespace",
    "An email_mask column needs a namespace.",
    since=UNRELEASED,
)
EMAIL_MASK_SETTING_UNSUPPORTED = _d(
    "email_mask_setting_unsupported",
    "An email_mask column sets a column key that the strategy does not accept.",
    since=UNRELEASED,
)
EMAIL_MASK_UNSUPPORTED_IN_NESTED = _d(
    "email_mask_unsupported_in_nested",
    "email_mask cannot run as a child of a nested column.",
    since=UNRELEASED,
)
# ip_prefix plan rules. The refusal path names the table, the column and the key.
IP_PREFIX_KEEP_INVALID = _d(
    "ip_prefix_keep_invalid",
    "An ip_prefix column needs provider_config.keep_bits_v4 (an integer from 0 to 24) and "
    "provider_config.keep_bits_v6 (an integer from 0 to 64).",
    since=UNRELEASED,
)
IP_PREFIX_OPTION_UNKNOWN = _d(
    "ip_prefix_option_unknown",
    "An ip_prefix column accepts no provider_config key other than `keep_bits_v4` and "
    "`keep_bits_v6`.",
    since=UNRELEASED,
)
IP_PREFIX_RELATIONSHIP_KEY_UNSUPPORTED = _d(
    "ip_prefix_relationship_key_unsupported",
    "An ip_prefix column cannot be a relationship key.",
    since=UNRELEASED,
)
IP_PREFIX_REQUIRES_NAMESPACE = _d(
    "ip_prefix_requires_namespace",
    "An ip_prefix column needs a namespace.",
    since=UNRELEASED,
)
IP_PREFIX_SETTING_UNSUPPORTED = _d(
    "ip_prefix_setting_unsupported",
    "An ip_prefix column sets a column key that the strategy does not accept.",
    since=UNRELEASED,
)
IP_PREFIX_UNSUPPORTED_IN_NESTED = _d(
    "ip_prefix_unsupported_in_nested",
    "ip_prefix cannot run as a child of a nested column.",
    since=UNRELEASED,
)
# GEO-KEEP K1 to K6. One summary for every rule: the refusal path names the table, the column and
# the violated rule, and the text names no value.
COMPOSITE_KEEP_INVALID = _d(
    "composite_keep_invalid",
    "An address group keeps a column in a way the engine cannot honor; the path names the column and the rule.",
    since="1.47.0",
)
STORED_SHAPE_UNKNOWN = _d(
    "stored_shape_unknown",
    "A stored plan names a column shape this engine does not know; compile the plan again.",
    since="1.33.0",
)
COLUMN_SHAPE_REQUIRED = _d(
    "column_shape_required",
    "A strategy reads numbers or dates from text and the column carries no declaration.",
    since="1.34.0",
)
COLUMN_SHAPE_MISMATCH = _d(
    "column_shape_mismatch",
    "A strategy cannot read the shape of the column it is set on.",
    since="1.33.0",
)
COLUMN_SHAPE_FORMAT_UNUSED = _d(
    "column_shape_format_unused",
    "A date_format is set on a column that is already a date, so it is not used.",
    since="1.33.0",
)
CONFIG_CONTAINER_INVALID = _d(
    "config_container_invalid",
    "A tables, columns, generate_columns, transforms, relationships, children or key columns "
    "entry of the config is not a list, or one of its items or a provider_config is not a mapping.",
    since="1.48.0",
)
CONFIG_VALUE_NOT_JSON = _d(
    "config_value_not_json",
    "A config value has a type JSON cannot hold; quote it as a string.",
    since="1.27.0",
)
FPE_KEEP_BIN_INVALID = _d(
    "fpe_keep_bin_invalid",
    "An fpe keep_bin is not the integer 6 or 8.",
    since="1.42.0",
)
FPE_KEEP_BIN_NON_FPE_STRATEGY = _d(
    "fpe_keep_bin_non_fpe_strategy",
    "A keep_bin is set on a column whose strategy is not fpe.",
    since="1.42.0",
)
FPE_KEEP_BIN_REQUIRES_LUHN = _d(
    "fpe_keep_bin_requires_luhn",
    "An fpe keep_bin needs checksum luhn and the digits charset.",
    since="1.42.0",
)
GENERATE_CATEGORIES_MIXED = _d(
    "generate_categories_mixed",
    "Generate column categories mix value types.",
    since="1.13.0",
)
GENERATE_COLUMN_FORWARD_REFERENCE = _d(
    "generate_column_forward_reference",
    "Generate column reads a column that is not ready yet.",
    since="1.13.0",
)
GENERATE_FAKER_KWARGS_UNKNOWN = _d(
    "generate_faker_kwargs_unknown",
    "Generate column passes an argument the Faker provider does not take.",
    since="1.13.0",
)
GENERATE_FAKER_TYPE_UNKNOWN = _d(
    "generate_faker_type_unknown",
    "Generate column names a Faker provider that does not exist.",
    since="1.13.0",
)
GENERATE_FORMULA_NAME_UNKNOWN = _d(
    "generate_formula_name_unknown",
    "Generate column formula uses a name that is not defined.",
    since="1.13.0",
)
GENERATE_FORMULA_NUMBER_USED_AS_TEXT = _d(
    "generate_formula_number_used_as_text",
    "A formula uses a number reference as text.",
    since="1.26.0",
)
GENERATE_FORMULA_REFERENCE_MISSING = _d(
    "generate_formula_reference_missing",
    "Generate column formula reads a sibling column not listed in its references.",
    since="1.13.0",
)
GENERATE_FORMULA_REFERENCE_UNKNOWN = _d(
    "generate_formula_reference_unknown",
    "Generate column formula references a column that is not a sibling generate column.",
    since="1.13.0",
)
GENERATE_FORMULA_TEMPLATE_SYNTAX = _d(
    "generate_formula_template_syntax",
    "Generate column formula wraps a column name in braces; use the bare name.",
    since="1.13.0",
)
GENERATE_LOCALE_UNKNOWN = _d(
    "generate_locale_unknown",
    "Generate column locale is not a known Faker locale.",
    since="1.13.0",
)
GENERATE_FAKER_TYPE_IS_DOMAIN_PROVIDER = _d(
    "generate_faker_type_is_domain_provider",
    "Generate column names a registry provider in faker_type; use type provider instead.",
    since="1.32.0",
)
GENERATE_PROVIDER_FIELD_DUPLICATE = _d(
    "generate_provider_field_duplicate",
    "Generate columns take the same composite field twice in one group.",
    since="1.36.0",
)
GENERATE_PROVIDER_FIELD_REQUIRED = _d(
    "generate_provider_field_required",
    "Generate column uses a composite provider without naming the field it takes.",
    since="1.32.0",
)
GENERATE_PROVIDER_FIELD_UNEXPECTED = _d(
    "generate_provider_field_unexpected",
    "Generate column sets field or group on a provider that has no fields.",
    since="1.32.0",
)
GENERATE_PROVIDER_FIELD_UNKNOWN = _d(
    "generate_provider_field_unknown",
    "Generate column names a field the composite provider does not have.",
    since="1.36.0",
)
GENERATE_PROVIDER_GROUP_MISMATCH = _d(
    "generate_provider_group_mismatch",
    "Generate columns in one composite group disagree on locale or determinism.",
    since="1.36.0",
)
GENERATE_PROVIDER_LOCALE_UNSUPPORTED = _d(
    "generate_provider_locale_unsupported",
    "Generate column asks for a locale the provider does not support.",
    since="1.32.0",
)
GENERATE_PROVIDER_UNKNOWN = _d(
    "generate_provider_unknown",
    "Generate column names a provider that is not in the registry.",
    since="1.32.0",
)
GENERATE_PROVIDER_UNSUPPORTED = _d(
    "generate_provider_unsupported",
    "Generate column names a provider that generation cannot draw from.",
    since="1.32.0",
)
GENERATE_OPTION_INVALID = _d(
    "generate_option_invalid",
    "Generate column option is not valid for its column type.",
    since="1.13.0",
)
GROUPED_SERIES_GROUP_BY_EQUALS_ORDER_BY = _d(
    "grouped_series_group_by_equals_order_by",
    "Grouped series group_by and order_by name the same column.",
    since="1.13.0",
)
REFERENCE_WEIGHTS_LENGTH_MISMATCH = _d(
    "reference_weights_length_mismatch",
    "Reference weights count does not match the parent sequence row count.",
    since="1.13.0",
)
RELATIONSHIP_CHILD_RULE_DIFFERS = _d(
    "relationship_child_rule_differs",
    "A foreign key column and its parent key have different rules, but a key and its child must hold "
    "the same masked values. Write from_parent on the child, or give it the rule of the parent key. "
    "Either one takes no when.",
    since=UNRELEASED,
)
RELATIONSHIP_CHILD_RULE_MISMATCH = _d(
    "relationship_child_rule_mismatch",
    "A relationship child key column declares a mask, but it takes its value from a parent key that "
    "can stay unmasked. Mask the parent key, or use from_parent on the child.",
    since="1.48.0",
)
RELATIONSHIP_KEY_ORDER_UNSUPPORTED = _d(
    "relationship_key_order_unsupported",
    "A masked column of a composite child key is also read by a relationship or written by another "
    "rule, in an order the run cannot guarantee. Leave that column unmasked on every table, or use "
    "execution_mode auto, which can pick a route that runs the job.",
    since="1.48.0",
)
RELATIONSHIP_ORPHAN_POLICY_UNMASKED = _d(
    "relationship_orphan_policy_unmasked",
    "The orphan policy and the keys around it disagree on whether an orphan key stays unmasked. Do "
    "not put remap or fail below or beside preserve or warn on a shared masked key, or use remap "
    "with a shuffle or passthrough parent key.",
    since="1.48.0",
)
RELATIONSHIP_PARENT_NOT_UNIQUE = _d(
    "relationship_parent_not_unique",
    "A generated relationship parent key is not provably unique.",
    since="1.25.0",
)

_d = _catalog.plan("PlanCompileError")

LOOKUP_COLUMN_MISSING = _d(
    "lookup_column_missing",
    "Lookup file does not have the value or weight column the generate column names.",
    since="1.25.0",
)
LOOKUP_FILE_EMPTY = _d(
    "lookup_file_empty",
    "Lookup file has no entries.",
    since="1.25.0",
)
LOOKUP_FILE_FORMAT_UNSUPPORTED = _d(
    "lookup_file_format_unsupported",
    "Lookup file is not a CSV or Parquet file with a value column of a supported type.",
    since="1.25.0",
)
LOOKUP_FILE_TOO_LARGE = _d(
    "lookup_file_too_large",
    "Lookup file is larger than the embedded-artifact size cap.",
    since="1.25.0",
)
LOOKUP_FILE_UNREADABLE = _d(
    "lookup_file_unreadable",
    "Lookup file could not be read or parsed.",
    since="1.25.0",
)
LOOKUP_NOT_PINNED = _d(
    "lookup_not_pinned",
    "A lookup file named by the plan's configuration is not among its pinned lookups.",
    since="1.25.0",
)
LOOKUP_PINNED_DIGEST_MISMATCH = _d(
    "lookup_pinned_digest_mismatch",
    "A pinned lookup file does not match its recorded sha256.",
    since="1.25.0",
)
LOOKUP_TOO_MANY_ENTRIES = _d(
    "lookup_too_many_entries",
    "Lookup file has more entries than the 1,000,000 entry cap.",
    since="1.25.0",
)
LOOKUP_WEIGHT_INVALID = _d(
    "lookup_weight_invalid",
    "Lookup file has a weight that is not a finite number of at least zero, or no positive total.",
    since="1.25.0",
)

_d = _catalog.plan("PinnedModeError")

PINNED_LOOKUP_UNSUPPORTED = _d(
    "pinned_lookup_unsupported",
    "Lookup columns are not available in pinned mode.",
    since="1.25.0",
)
PINNED_PROVIDER_UNSUPPORTED = _d(
    "pinned_provider_unsupported",
    "Provider columns are not available in pinned mode.",
    since="1.32.0",
)
# A summary is the whole message beside the table and column names. The run-time twin in the
# `runtime` namespace carries the same text for a plan that never went through pinned compile.
PINNED_RELATIONAL_OPTION_UNSUPPORTED = _d(
    "pinned_relational_option_unsupported",
    "Pinned generation does not support this relational generate option.",
    since="1.32.0",
)
POOL_SIZE_NOT_INTEGER = _d(
    "pool_size_not_integer",
    "The pool size of a column is not an integer.",
    phases=(Phase.CONFIGURATION, Phase.COMPILE),
    since="1.48.0",
)
STRATEGY_OPTION_UNKNOWN = _d(
    "strategy_option_unknown",
    "A column sets an option its mask strategy does not read.",
    phases=(Phase.CONFIGURATION, Phase.COMPILE),
    since="1.48.0",
)
STRATEGY_OPTION_VALUE_INVALID = _d(
    "strategy_option_value_invalid",
    "A column sets an option of its mask strategy to a value the strategy cannot use.",
    phases=(Phase.CONFIGURATION, Phase.COMPILE),
    since=UNRELEASED,
)
