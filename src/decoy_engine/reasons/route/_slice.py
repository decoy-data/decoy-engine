"""Catalog of the ``route`` namespace: the typed decline causes of ROUTE-LABEL-TRUTH.

Family codes for strategies with no native kernel, config-rejection causes of the native
operators, and the cause of each decline of the unified slice."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = [
    "BUCKETIZE_DECLARED_INTEGER_OUTPUT",
    "BUCKETIZE_INTEGER_WIDTH_OUT_OF_RANGE",
    "BUCKET_PERTURB_DATE_FORMAT_UNSUPPORTED",
    "BUCKET_PERTURB_PRESERVE_VALUES_INVALID",
    "BUCKET_PERTURB_REQUIRES_DATE_FORMAT",
    "BUCKET_PERTURB_REQUIRES_NAMESPACE",
    "BUCKET_PERTURB_SPECIAL_DATE_FORMAT",
    "BUCKET_PERTURB_TIMEZONE_DIRECTIVE",
    "BUCKET_PERTURB_UNSUPPORTED_BUCKET",
    "CATEGORICAL_CATEGORIES_NOT_ALL_STRING",
    "CATEGORICAL_CATEGORIES_NOT_NONEMPTY_LIST",
    "CATEGORICAL_FROM_PROFILE_NOT_CHUNK_SAFE",
    "CATEGORICAL_NOT_DETERMINISTIC",
    "CATEGORICAL_REQUIRES_NAMESPACE",
    "CATEGORICAL_WEIGHTS_NEGATIVE",
    "CATEGORICAL_WEIGHTS_NOT_NUMERIC",
    "CATEGORICAL_WEIGHTS_SHAPE",
    "CATEGORICAL_WEIGHTS_UNBUILDABLE_CDF",
    "DATE_SHIFT_GROUP_BY_NOT_NATIVE",
    "DATE_SHIFT_JITTER_DAYS_INVALID",
    "DATE_SHIFT_JITTER_DAYS_OUT_OF_RANGE",
    "DATE_SHIFT_JITTER_DAYS_WITH_BOUNDS",
    "DATE_SHIFT_MAX_DAYS_INVALID",
    "DATE_SHIFT_MAX_DAYS_NOT_INT",
    "DATE_SHIFT_MAX_DAYS_OUT_OF_RANGE",
    "DATE_SHIFT_MIN_DAYS_INVALID",
    "DATE_SHIFT_MIN_DAYS_NOT_INT",
    "DATE_SHIFT_MIN_DAYS_OUT_OF_RANGE",
    "DATE_SHIFT_PRESERVE_VALUES_INVALID",
    "DATE_SHIFT_REQUIRES_DATE_FORMAT",
    "DATE_SHIFT_REQUIRES_NAMESPACE",
    "DATE_SHIFT_SPECIAL_DATE_FORMAT",
    "DATE_SHIFT_TIMEZONE_DIRECTIVE",
    "GROUP_KEY_LENGTH_NOT_INT",
    "GROUP_KEY_LENGTH_OUT_OF_RANGE",
    "GROUP_KEY_REQUIRES_GROUP_BY",
    "KERNEL_LESS_EXPRESSION",
    "KERNEL_LESS_MULTI_COLUMN",
    "KERNEL_LESS_PER_ROW_FAKER",
    "KERNEL_LESS_VAULT",
    "KERNEL_LESS_WHOLE_COLUMN",
    "NO_NATIVE_OPERATOR",
    "REDACT_WITH_NOT_STRING",
    "SLICE_COLUMNS_MALFORMED",
    "SLICE_CONFIG_NAMES_MISMATCH",
    "SLICE_DUPLICATE_RESIDENT_FIELD",
    "SLICE_FRAME_COLUMNS_MISMATCH",
    "SLICE_FRAME_CONVERSION_FAILED",
    "SLICE_FRAME_INDEX_MISMATCH",
    "SLICE_FRAME_ROUND_TRIP_FAILED",
    "SLICE_FRAME_ROUND_TRIP_MISMATCH",
    "SLICE_KEY_BINDING_MISSING",
    "SLICE_NAMESPACE_NOT_UTF8",
    "SLICE_NODE_COVERAGE_MISMATCH",
    "SLICE_NODE_NOT_SCALAR",
    "SLICE_NODE_SET_INVALID",
    "SLICE_NOT_SINGLE_MASK_TABLE",
    "SLICE_NULL_BEARING_INTEGER",
    "SLICE_OPERATOR_OBLIGATION_NOT_ROUTED",
    "SLICE_OUTPUT_TYPE_INDETERMINATE",
    "SLICE_QUARANTINE_PRESENT",
    "SLICE_RESIDENT_SOURCES_MISMATCH",
    "SLICE_RESIDENT_TYPE_NOT_ADMITTED",
    "SLICE_RUNTIME_REROUTE",
    "SLICE_SOURCE_IDENTITY_CHANGED",
    "SLICE_SOURCE_LOADER_PRESENT",
    "SLICE_SOURCE_MALFORMED",
    "SLICE_SOURCE_NOT_ADMITTED_FILE",
    "SLICE_SOURCE_NOT_RESIDENT",
    "SLICE_SOURCE_NULL_TYPED_FIELD",
    "SLICE_SOURCE_STORED_INDEX",
    "SLICE_STRATEGY_NOT_BOUND",
    "SLICE_TABLE_NOT_FULL_FRAME",
    "SLICE_TABLE_TRANSFORMS_PRESENT",
    "SLICE_VAULT_COLUMN_PRESENT",
    "SLICE_WHEN_NAME_COLLISION",
    "SLICE_WHEN_REFERENCE_MISSING",
    "TEXT_MASK_NER_NOT_NATIVE",
    "TEXT_REDACT_DETECTORS_MALFORMED",
    "TEXT_REDACT_NER_NOT_NATIVE",
    "TEXT_REDACT_TOKEN_NOT_STRING",
    "TRUNCATE_KEEP_INVALID",
    "TRUNCATE_LENGTH_INVALID",
    "TRUNCATE_MASK_CHAR_INVALID",
]

_d = _catalog.route("decoy_engine.execution.native._route_decline_codes")

KERNEL_LESS_WHOLE_COLUMN = _d(
    "kernel_less_whole_column",
    "The strategy needs the whole column at once and has no native kernel.",
    since=UNRELEASED,
)
KERNEL_LESS_EXPRESSION = _d(
    "kernel_less_expression",
    "The strategy evaluates an expression and has no native kernel.",
    since=UNRELEASED,
)
KERNEL_LESS_MULTI_COLUMN = _d(
    "kernel_less_multi_column",
    "The strategy masks several columns together and has no native kernel.",
    since=UNRELEASED,
)
KERNEL_LESS_VAULT = _d(
    "kernel_less_vault",
    "The strategy writes to a vault and has no native kernel.",
    since=UNRELEASED,
)
KERNEL_LESS_PER_ROW_FAKER = _d(
    "kernel_less_per_row_faker",
    "The provider draws per row and has no bounded pool or native kernel.",
    since=UNRELEASED,
)
NO_NATIVE_OPERATOR = _d(
    "no_native_operator",
    "The strategy has no native operator yet.",
    since=UNRELEASED,
)
CATEGORICAL_NOT_DETERMINISTIC = _d(
    "categorical_not_deterministic",
    "A categorical column runs natively only in its deterministic form.",
    since=UNRELEASED,
)
CATEGORICAL_REQUIRES_NAMESPACE = _d(
    "categorical_requires_namespace",
    "A native categorical column needs a namespace.",
    since=UNRELEASED,
)
CATEGORICAL_CATEGORIES_NOT_NONEMPTY_LIST = _d(
    "categorical_categories_not_nonempty_list",
    "A native categorical column needs a non-empty list of categories.",
    since=UNRELEASED,
)
CATEGORICAL_CATEGORIES_NOT_ALL_STRING = _d(
    "categorical_categories_not_all_string",
    "A native categorical column needs string categories.",
    since=UNRELEASED,
)
CATEGORICAL_WEIGHTS_SHAPE = _d(
    "categorical_weights_shape",
    "The categorical weights do not match the categories.",
    since=UNRELEASED,
)
CATEGORICAL_WEIGHTS_NOT_NUMERIC = _d(
    "categorical_weights_not_numeric",
    "The categorical weights are not all numbers.",
    since=UNRELEASED,
)
CATEGORICAL_WEIGHTS_NEGATIVE = _d(
    "categorical_weights_negative",
    "A categorical weight is negative.",
    since=UNRELEASED,
)
CATEGORICAL_WEIGHTS_UNBUILDABLE_CDF = _d(
    "categorical_weights_unbuildable_cdf",
    "The categorical weights cannot build a cumulative table.",
    since=UNRELEASED,
)
CATEGORICAL_FROM_PROFILE_NOT_CHUNK_SAFE = _d(
    "categorical_from_profile_not_chunk_safe",
    "Categories read from the profile cannot run on the chunked route.",
    since=UNRELEASED,
)
BUCKET_PERTURB_REQUIRES_NAMESPACE = _d(
    "bucket_perturb_requires_namespace",
    "A native bucket_perturb column needs a namespace.",
    since=UNRELEASED,
)
BUCKET_PERTURB_UNSUPPORTED_BUCKET = _d(
    "bucket_perturb_unsupported_bucket",
    "The bucket_perturb bucket is not week, month or quarter.",
    since=UNRELEASED,
)
BUCKET_PERTURB_REQUIRES_DATE_FORMAT = _d(
    "bucket_perturb_requires_date_format",
    "A native bucket_perturb column needs an explicit date format.",
    since=UNRELEASED,
)
BUCKET_PERTURB_TIMEZONE_DIRECTIVE = _d(
    "bucket_perturb_timezone_directive",
    "The bucket_perturb date format carries a time zone directive.",
    since=UNRELEASED,
)
BUCKET_PERTURB_SPECIAL_DATE_FORMAT = _d(
    "bucket_perturb_special_date_format",
    "The bucket_perturb date format is a pandas special value.",
    since=UNRELEASED,
)
BUCKET_PERTURB_DATE_FORMAT_UNSUPPORTED = _d(
    "bucket_perturb_date_format_unsupported",
    "The bucket_perturb date format is not supported.",
    since=UNRELEASED,
)
BUCKET_PERTURB_PRESERVE_VALUES_INVALID = _d(
    "bucket_perturb_preserve_values_invalid",
    "The bucket_perturb preserve_values setting is invalid.",
    since=UNRELEASED,
)
DATE_SHIFT_REQUIRES_NAMESPACE = _d(
    "date_shift_requires_namespace",
    "A native date_shift column needs a namespace.",
    since=UNRELEASED,
)
DATE_SHIFT_GROUP_BY_NOT_NATIVE = _d(
    "date_shift_group_by_not_native",
    "A date_shift column with group_by does not run natively.",
    since=UNRELEASED,
)
DATE_SHIFT_REQUIRES_DATE_FORMAT = _d(
    "date_shift_requires_date_format",
    "A native date_shift column needs an explicit date format.",
    since=UNRELEASED,
)
DATE_SHIFT_SPECIAL_DATE_FORMAT = _d(
    "date_shift_special_date_format",
    "The date_shift date format is a pandas special value.",
    since=UNRELEASED,
)
DATE_SHIFT_TIMEZONE_DIRECTIVE = _d(
    "date_shift_timezone_directive",
    "The date_shift date format carries a time zone directive.",
    since=UNRELEASED,
)
DATE_SHIFT_PRESERVE_VALUES_INVALID = _d(
    "date_shift_preserve_values_invalid",
    "The date_shift preserve_values setting is invalid.",
    since=UNRELEASED,
)
DATE_SHIFT_MIN_DAYS_NOT_INT = _d(
    "date_shift_min_days_not_int",
    "The date_shift lower bound is not an integer.",
    since=UNRELEASED,
)
DATE_SHIFT_MAX_DAYS_NOT_INT = _d(
    "date_shift_max_days_not_int",
    "The date_shift upper bound is not an integer.",
    since=UNRELEASED,
)
DATE_SHIFT_JITTER_DAYS_WITH_BOUNDS = _d(
    "date_shift_jitter_days_with_bounds",
    "The date_shift window mixes jitter_days with explicit bounds.",
    since=UNRELEASED,
)
DATE_SHIFT_JITTER_DAYS_INVALID = _d(
    "date_shift_jitter_days_invalid",
    "The date_shift jitter_days value is invalid.",
    since=UNRELEASED,
)
DATE_SHIFT_JITTER_DAYS_OUT_OF_RANGE = _d(
    "date_shift_jitter_days_out_of_range",
    "The date_shift jitter_days value is out of range.",
    since=UNRELEASED,
)
DATE_SHIFT_MIN_DAYS_INVALID = _d(
    "date_shift_min_days_invalid",
    "The date_shift lower bound is invalid.",
    since=UNRELEASED,
)
DATE_SHIFT_MAX_DAYS_INVALID = _d(
    "date_shift_max_days_invalid",
    "The date_shift upper bound is invalid.",
    since=UNRELEASED,
)
DATE_SHIFT_MIN_DAYS_OUT_OF_RANGE = _d(
    "date_shift_min_days_out_of_range",
    "The date_shift lower bound is out of range.",
    since=UNRELEASED,
)
DATE_SHIFT_MAX_DAYS_OUT_OF_RANGE = _d(
    "date_shift_max_days_out_of_range",
    "The date_shift upper bound is out of range.",
    since=UNRELEASED,
)
GROUP_KEY_REQUIRES_GROUP_BY = _d(
    "group_key_requires_group_by",
    "A group_key column needs a group_by column name.",
    since=UNRELEASED,
)
GROUP_KEY_LENGTH_NOT_INT = _d(
    "group_key_length_not_int",
    "The group_key length is not an integer.",
    since=UNRELEASED,
)
GROUP_KEY_LENGTH_OUT_OF_RANGE = _d(
    "group_key_length_out_of_range",
    "The group_key length is not an even number from 8 to 64.",
    since=UNRELEASED,
)
TEXT_REDACT_NER_NOT_NATIVE = _d(
    "text_redact_ner_not_native",
    "A text_redact column with ner does not run natively.",
    since=UNRELEASED,
)
TEXT_REDACT_TOKEN_NOT_STRING = _d(
    "text_redact_token_not_string",
    "The text_redact token is not a string.",
    since=UNRELEASED,
)
TEXT_REDACT_DETECTORS_MALFORMED = _d(
    "text_redact_detectors_malformed",
    "The text_redact detectors setting is malformed.",
    since=UNRELEASED,
)
TEXT_MASK_NER_NOT_NATIVE = _d(
    "text_mask_ner_not_native",
    "A text_mask column with ner does not run natively.",
    since=UNRELEASED,
)
BUCKETIZE_INTEGER_WIDTH_OUT_OF_RANGE = _d(
    "bucketize_integer_width_out_of_range",
    "The bucketize integer width has no exact bucket bounds.",
    since=UNRELEASED,
)
BUCKETIZE_DECLARED_INTEGER_OUTPUT = _d(
    "bucketize_declared_integer_output",
    "A bucketize column with a declared integer output does not run natively.",
    since=UNRELEASED,
)
TRUNCATE_LENGTH_INVALID = _d(
    "truncate_length_invalid",
    "The truncate length is not an integer of at least 1.",
    since=UNRELEASED,
)
TRUNCATE_KEEP_INVALID = _d(
    "truncate_keep_invalid",
    "The truncate keep setting is not head or tail.",
    since=UNRELEASED,
)
TRUNCATE_MASK_CHAR_INVALID = _d(
    "truncate_mask_char_invalid",
    "The truncate mask character is not a single character.",
    since=UNRELEASED,
)
REDACT_WITH_NOT_STRING = _d(
    "redact_with_not_string",
    "The redact replacement is not a string.",
    since=UNRELEASED,
)
SLICE_SOURCE_LOADER_PRESENT = _d(
    "slice_source_loader_present",
    "A source loader supplies the sources lazily.",
    since=UNRELEASED,
)
SLICE_NOT_SINGLE_MASK_TABLE = _d(
    "slice_not_single_mask_table",
    "The job is not exactly one mask table.",
    since=UNRELEASED,
)
SLICE_SOURCE_NOT_ADMITTED_FILE = _d(
    "slice_source_not_admitted_file",
    "The source is not a file in an admitted format.",
    since=UNRELEASED,
)
SLICE_RESIDENT_SOURCES_MISMATCH = _d(
    "slice_resident_sources_mismatch",
    "The resident sources are not exactly the mask table.",
    since=UNRELEASED,
)
SLICE_SOURCE_NOT_RESIDENT = _d(
    "slice_source_not_resident",
    "The mask table source is not resident in memory.",
    since=UNRELEASED,
)
SLICE_DUPLICATE_RESIDENT_FIELD = _d(
    "slice_duplicate_resident_field",
    "The resident table repeats a field name.",
    since=UNRELEASED,
)
SLICE_TABLE_TRANSFORMS_PRESENT = _d(
    "slice_table_transforms_present",
    "The table declares transforms.",
    since=UNRELEASED,
)
SLICE_COLUMNS_MALFORMED = _d(
    "slice_columns_malformed",
    "The table columns are missing, malformed or repeated.",
    since=UNRELEASED,
)
SLICE_CONFIG_NAMES_MISMATCH = _d(
    "slice_config_names_mismatch",
    "The configured columns differ from the resident columns.",
    since=UNRELEASED,
)
SLICE_VAULT_COLUMN_PRESENT = _d(
    "slice_vault_column_present",
    "A column writes to a vault.",
    since=UNRELEASED,
)
SLICE_WHEN_NAME_COLLISION = _d(
    "slice_when_name_collision",
    "Two column names collide in a when: expression.",
    since=UNRELEASED,
)
SLICE_WHEN_REFERENCE_MISSING = _d(
    "slice_when_reference_missing",
    "A when: expression reads a column the source lacks.",
    since=UNRELEASED,
)
SLICE_SOURCE_MALFORMED = _d(
    "slice_source_malformed",
    "The resident table fails full validation.",
    since=UNRELEASED,
)
SLICE_SOURCE_STORED_INDEX = _d(
    "slice_source_stored_index",
    "The resident table stores a pandas index.",
    since=UNRELEASED,
)
SLICE_SOURCE_NULL_TYPED_FIELD = _d(
    "slice_source_null_typed_field",
    "The resident table has a null-typed field.",
    since=UNRELEASED,
)
SLICE_FRAME_CONVERSION_FAILED = _d(
    "slice_frame_conversion_failed",
    "The resident table does not convert to a frame.",
    since=UNRELEASED,
)
SLICE_FRAME_INDEX_MISMATCH = _d(
    "slice_frame_index_mismatch",
    "The converted frame has a non-default index.",
    since=UNRELEASED,
)
SLICE_FRAME_COLUMNS_MISMATCH = _d(
    "slice_frame_columns_mismatch",
    "The converted frame columns differ from the resident columns.",
    since=UNRELEASED,
)
SLICE_FRAME_ROUND_TRIP_FAILED = _d(
    "slice_frame_round_trip_failed",
    "The converted frame does not convert back to Arrow.",
    since=UNRELEASED,
)
SLICE_FRAME_ROUND_TRIP_MISMATCH = _d(
    "slice_frame_round_trip_mismatch",
    "The converted frame does not match the resident values.",
    since=UNRELEASED,
)
SLICE_TABLE_NOT_FULL_FRAME = _d(
    "slice_table_not_full_frame",
    "The physical plan does not run the table on the full-frame driver.",
    since=UNRELEASED,
)
SLICE_NODE_SET_INVALID = _d(
    "slice_node_set_invalid",
    "The physical plan has no nodes or repeats a node.",
    since=UNRELEASED,
)
SLICE_NODE_NOT_SCALAR = _d(
    "slice_node_not_scalar",
    "A node is not a single-column scalar node.",
    since=UNRELEASED,
)
SLICE_OPERATOR_OBLIGATION_NOT_ROUTED = _d(
    "slice_operator_obligation_not_routed",
    "An operator needs a prepass or diagnostic the slice does not route.",
    since=UNRELEASED,
)
SLICE_RESIDENT_TYPE_NOT_ADMITTED = _d(
    "slice_resident_type_not_admitted",
    "The resident column type is outside the operator's admitted types.",
    since=UNRELEASED,
)
SLICE_NAMESPACE_NOT_UTF8 = _d(
    "slice_namespace_not_utf8",
    "A namespace does not encode as UTF-8.",
    since=UNRELEASED,
)
SLICE_KEY_BINDING_MISSING = _d(
    "slice_key_binding_missing",
    "A keyed operator has no key binding.",
    since=UNRELEASED,
)
SLICE_NODE_COVERAGE_MISMATCH = _d(
    "slice_node_coverage_mismatch",
    "The nodes do not cover the resident columns one to one.",
    since=UNRELEASED,
)
SLICE_NULL_BEARING_INTEGER = _d(
    "slice_null_bearing_integer",
    "A column holds integers with nulls that the oracle refuses.",
    since=UNRELEASED,
)
SLICE_STRATEGY_NOT_BOUND = _d(
    "slice_strategy_not_bound",
    "The strategy has no slice binding.",
    since=UNRELEASED,
)
SLICE_OUTPUT_TYPE_INDETERMINATE = _d(
    "slice_output_type_indeterminate",
    "The node output type is not known before the run.",
    since=UNRELEASED,
)
SLICE_SOURCE_IDENTITY_CHANGED = _d(
    "slice_source_identity_changed",
    "The resident table changed between planning and admission.",
    since=UNRELEASED,
)
SLICE_RUNTIME_REROUTE = _d(
    "slice_runtime_reroute",
    "The unified slice stopped at run time and the table ran on the pandas oracle.",
    since=UNRELEASED,
)
SLICE_QUARANTINE_PRESENT = _d(
    "slice_quarantine_present",
    "The job quarantines rows.",
    since=UNRELEASED,
)
