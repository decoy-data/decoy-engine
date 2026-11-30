"""Catalog of the ``runtime`` namespace, part 3."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED
from decoy_engine.reasons._types import Outcome, Phase, RetryClass

__all__ = [
    "CATEGORICAL_POSITION_OUT_OF_DOMAIN",
    "CATEGORICAL_REQUIRES_CATEGORIES",
    "CATEGORICAL_REQUIRES_NAMESPACE",
    "CATEGORICAL_WEIGHTS_NEGATIVE",
    "CATEGORICAL_WEIGHTS_NONPOSITIVE",
    "CATEGORICAL_WEIGHTS_SHAPE",
    "CATEGORICAL_WEIGHT_BELOW_RESOLUTION",
    "CELL_UNREADABLE",
    "CHECKSUM_INVALID",
    "CODE_SET_GEN_REQUIRES_NAMESPACE",
    "COLUMN_SHAPE_REQUIRED",
    "COMPUTED_DRAW_POSITION_OUT_OF_DOMAIN",
    "CONFIG_REFERENCES_STORED_INDEX",
    "DATE_OUTSIDE_STRATEGY_RANGE",
    "DATE_PRESERVE_VALUES_WITH_GROUP_BY_UNSUPPORTED",
    "DATE_SHIFT_GROUP_ANCHOR_SNAPSHOT_MISALIGNED",
    "DATE_SHIFT_GROUP_ANCHOR_SNAPSHOT_MISSING",
    "DATE_SHIFT_INVALID_CONFIG",
    "DATE_SHIFT_REQUIRES_DATE_FORMAT",
    "DATE_SHIFT_REQUIRES_NAMESPACE",
    "DEDUPE_COLUMN_MISSING",
    "DEDUPE_UNSUPPORTED_TYPE",
    "DERIVE_COLUMN_ALREADY_EXISTS",
    "DERIVE_EXPRESSION_ERROR",
    "DERIVE_RESULT_NOT_CONVERTIBLE",
    "DROP_COLUMN_MISSING",
    "DUPLICATE_SOURCE_FIELD_NAMES",
    "FAKER_POSITIONAL_TABLE_UNKNOWN",
    "FAKER_POSITION_OUT_OF_DOMAIN",
    "FILTER_EXPRESSION_ERROR",
    "FILTER_EXPRESSION_NOT_BOOLEAN",
    "FPE_CHECKSUM_INVALID_SOURCE",
    "FPE_CHECKSUM_UNSUPPORTED_STRATEGY",
    "FPE_UNENCRYPTABLE_DOMAIN",
    "FPE_UNENCRYPTABLE_LENGTH",
    "FPE_UNENCRYPTABLE_VALUE",
    "GENERATION_NOT_REPRODUCIBLE",
    "GENERATION_PROVIDER_FAILED",
    "INVALID_SUBSTRATE",
    "JOINT_MASK_KEY_BY_SNAPSHOT_MISALIGNED",
    "JOINT_MASK_KEY_BY_SNAPSHOT_MISSING",
    "NER_MODEL_VERSION_MISMATCH",
    "NESTED_CHILD_ROW_ERROR_UNMAPPABLE",
    "NESTED_CHILD_STRATEGY_UNKNOWN",
    "NESTED_JSONPATH_PARSE_ERROR",
    "NESTED_RECURSIVE_NESTED_REJECTED",
    "NESTED_STRATEGY_UNSET",
    "NESTED_TARGET_MATCHED_NOTHING",
    "NESTED_TARGET_UNSET",
    "NESTED_TARGET_UNWRITABLE_CONTAINER",
    "NONFK_FULL_FRAME_CAPACITY_EXCEEDED",
    "NUMEXPR_REQUIRED",
    "OUTPUT_ASSEMBLY_COLUMNS_MISMATCH",
    "OUTPUT_ASSEMBLY_ROWS_CHANGED",
    "PARQUET_FIXED_LIST_NULL",
    "POST_SCAN_DISTRIBUTION_DEFERRED",
    "POST_SCAN_INTEGRITY_SINK_UNREADABLE",
    "POST_SCAN_INTEGRITY_TRANSFORMS_UNSUPPORTED",
    "RECORD_CORRUPT",
    "RECORD_INVALID",
    "RECORD_KIND_RESERVED",
    "SCAN_SOURCE_FAILED",
    "SCRATCH_ACL_FAILED",
    "SCRATCH_ROOT_UNUSABLE",
    "SCRATCH_UNSAFE",
    "SHUFFLE_REQUIRES_NAMESPACE",
    "SORT_ASCENDING_LENGTH_MISMATCH",
    "SORT_COLUMN_MISSING",
    "SORT_UNSUPPORTED_TYPE",
    "SOURCE_DATE_TYPE_UNSUPPORTED",
    "SOURCE_DATE_UNREPRESENTABLE",
    "SPOOL_DISK_FULL",
    "SUBSET_CLOSURE_INVARIANT_VIOLATED",
    "SUBSET_CLOSURE_NONTERMINATION",
    "SUBSET_MATERIALIZE_COUNT_MISMATCH",
    "SUB_MINIMUM_DOMAIN",
    "TOKENIZE_REQUIRES_NAMESPACE",
    "TOKENIZE_REQUIRES_STRING_DTYPE",
    "TOKENIZE_REQUIRES_VAULT",
    "TOKENIZE_VAULT_ERROR",
    "TOKENIZE_VAULT_SCOPE_REQUIRED",
    "TOKEN_VAULT_DERIVATION_UNSUPPORTED",
    "TOP_CODE_BOUNDS_UNRESOLVABLE",
    "TOP_CODE_NON_INTEGRAL_OBJECT_COLUMN",
    "TOP_CODE_WITH_WHEN_UNSUPPORTED",
    "TRANSFORM_LINEAGE_MISMATCH",
    "TRUNCATE_KEEP_INVALID",
    "TRUNCATE_LENGTH_INVALID",
    "TRUNCATE_MASK_CHAR_INVALID",
    "UNIFIED_SLICE_INVARIANT_VIOLATION",
    "UNKNOWN_TRANSFORM_OP",
    "VALIDATOR_COLUMN_MISSING",
    "VALIDATOR_CONFIG_NOT_OWNED",
    "VALIDATOR_KEY_STATE_OVER_BUDGET",
    "VALIDATOR_SESSION_UNAVAILABLE",
    "VALIDATOR_SOURCE_PAIRING_MISMATCH",
    "VALIDATOR_SPAN_REPEATED",
    "VALIDATOR_TABLE_NOT_OBSERVED",
    "VAULT_COMMIT_FAILED",
    "VAULT_CRYPTO_NOT_INSTALLED",
    "VAULT_ENTRY_TOO_LARGE",
    "VAULT_EXISTS",
    "VAULT_FORMAT_UNSUPPORTED",
    "VAULT_KEY_MISMATCH",
    "VAULT_PROTOCOL_VERSION_MISMATCH",
    "VAULT_TAMPERED",
    "VAULT_UNREADABLE",
    "VAULT_WRITER_UNSUPPORTED",
    "WEAK_MASK_SECRET",
    "WHEN_EXPRESSION_ERROR",
    "WHEN_EXPRESSION_NOT_BOOLEAN",
    "WHEN_MASKED_REFERENCE_UNSUPPORTED",
    "WHEN_OUTSIDE_CLOSED_GRAMMAR",
    "WHEN_PREDICATE_NOT_NATIVE",
    "WHEN_PREDICATE_OUTSIDE_NATIVE_SUBSET",
    "WHEN_SOURCE_SNAPSHOT_MISSING",
    "WINDOWED_DATE_POSITION_OUT_OF_DOMAIN",
    "WINDOWED_DATE_ROW_NUMBER_OUT_OF_RANGE",
]

_d = _catalog.runtime("StrategyError")

CATEGORICAL_REQUIRES_CATEGORIES = _d(
    "categorical_requires_categories", "Categorical requires categories."
)
CATEGORICAL_REQUIRES_NAMESPACE = _d(
    "categorical_requires_namespace", "Categorical requires namespace."
)
CATEGORICAL_WEIGHT_BELOW_RESOLUTION = _d(
    "categorical_weight_below_resolution", "Categorical weight below resolution."
)
CATEGORICAL_WEIGHTS_NEGATIVE = _d("categorical_weights_negative", "Categorical weights negative.")
CATEGORICAL_WEIGHTS_NONPOSITIVE = _d(
    "categorical_weights_nonpositive", "Categorical weights nonpositive."
)
CATEGORICAL_WEIGHTS_SHAPE = _d("categorical_weights_shape", "Categorical weights shape.")
CODE_SET_GEN_REQUIRES_NAMESPACE = _d(
    "code_set_gen_requires_namespace", "Code set gen requires namespace."
)
COLUMN_SHAPE_REQUIRED = _d(
    "column_shape_required",
    "A strategy reads numbers or dates from text and the plan lists no declaration for the column.",
    since="1.34.0",
)
DATE_PRESERVE_VALUES_WITH_GROUP_BY_UNSUPPORTED = _d(
    "date_preserve_values_with_group_by_unsupported",
    "Date preserve values with group by unsupported.",
)
DATE_SHIFT_GROUP_ANCHOR_SNAPSHOT_MISALIGNED = _d(
    "date_shift_group_anchor_snapshot_misaligned", "Date shift group anchor snapshot misaligned."
)
DATE_SHIFT_GROUP_ANCHOR_SNAPSHOT_MISSING = _d(
    "date_shift_group_anchor_snapshot_missing", "Date shift group anchor snapshot missing."
)
DATE_SHIFT_INVALID_CONFIG = _d("date_shift_invalid_config", "Date shift invalid config.")
DATE_SHIFT_REQUIRES_DATE_FORMAT = _d(
    "date_shift_requires_date_format", "Date shift requires date format.", since="1.32.0"
)
DATE_SHIFT_REQUIRES_NAMESPACE = _d(
    "date_shift_requires_namespace", "Date shift requires namespace."
)
FAKER_POSITIONAL_TABLE_UNKNOWN = _d(
    "faker_positional_table_unknown", "Faker positional table unknown."
)
FPE_UNENCRYPTABLE_DOMAIN = _d("fpe_unencryptable_domain", "FPE unencryptable domain.")
FPE_UNENCRYPTABLE_VALUE = _d(
    "fpe_unencryptable_value",
    "A value cannot be format-preserving-encrypted without leaking cleartext or losing round-trip.",
    since="1.24.0",
)
# The plain symbol FPE_CHECKSUM_UNSUPPORTED is the low-level `fpe.checksum_unsupported`.
FPE_CHECKSUM_UNSUPPORTED_STRATEGY = _d(
    "fpe_checksum_unsupported",
    "The FPE checksum scheme is unsupported or the value's length is invalid for it.",
    symbol="FPE_CHECKSUM_UNSUPPORTED_STRATEGY",
    since="1.24.0",
)
JOINT_MASK_KEY_BY_SNAPSHOT_MISALIGNED = _d(
    "joint_mask_key_by_snapshot_misaligned", "Joint mask key by snapshot misaligned."
)
JOINT_MASK_KEY_BY_SNAPSHOT_MISSING = _d(
    "joint_mask_key_by_snapshot_missing", "Joint mask key by snapshot missing."
)
NER_MODEL_VERSION_MISMATCH = _d("ner_model_version_mismatch", "NER model version mismatch.")
NESTED_CHILD_ROW_ERROR_UNMAPPABLE = _d(
    "nested_child_row_error_unmappable", "Nested child row error unmappable."
)
NESTED_CHILD_STRATEGY_UNKNOWN = _d(
    "nested_child_strategy_unknown", "Nested child strategy unknown."
)
NESTED_JSONPATH_PARSE_ERROR = _d("nested_jsonpath_parse_error", "Nested jsonpath parse error.")
NESTED_RECURSIVE_NESTED_REJECTED = _d(
    "nested_recursive_nested_rejected", "Nested recursive nested rejected."
)
NESTED_STRATEGY_UNSET = _d("nested_strategy_unset", "Nested strategy unset.")
NESTED_TARGET_MATCHED_NOTHING = _d(
    "nested_target_matched_nothing", "Nested target matched nothing."
)
NESTED_TARGET_UNSET = _d("nested_target_unset", "Nested target unset.")
NESTED_TARGET_UNWRITABLE_CONTAINER = _d(
    "nested_target_unwritable_container", "Nested target unwritable container."
)
NUMEXPR_REQUIRED = _d("numexpr_required", "Numexpr required.")
SHUFFLE_REQUIRES_NAMESPACE = _d("shuffle_requires_namespace", "Shuffle requires namespace.")
TOKENIZE_REQUIRES_NAMESPACE = _d("tokenize_requires_namespace", "Tokenize requires namespace.")
TOKENIZE_REQUIRES_STRING_DTYPE = _d(
    "tokenize_requires_string_dtype", "Tokenize requires string dtype."
)
TOKENIZE_REQUIRES_VAULT = _d("tokenize_requires_vault", "Tokenize requires vault.")
TOKENIZE_VAULT_ERROR = _d("tokenize_vault_error", "Tokenize vault error.")
# B-6 D2: the token key is bound to the vault's own derivation scope. A writer with no scope was
# minted under the earlier derivation and is refused (pre-release hard cut, no migration).
TOKENIZE_VAULT_SCOPE_REQUIRED = _d(
    "tokenize_vault_scope_required",
    "The token vault writer has no valid derivation scope (16 to 64 bytes).",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.26.0",
)
TOKEN_VAULT_DERIVATION_UNSUPPORTED = _d(
    "token_vault_derivation_unsupported",
    "The token vault was created before vault-scoped token derivation; use a new vault.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.26.0",
)
TOP_CODE_BOUNDS_UNRESOLVABLE = _d("top_code_bounds_unresolvable", "Top code bounds unresolvable.")
TOP_CODE_NON_INTEGRAL_OBJECT_COLUMN = _d(
    "top_code_non_integral_object_column", "Top code non integral object column."
)
TOP_CODE_WITH_WHEN_UNSUPPORTED = _d(
    "top_code_with_when_unsupported", "Top code with when unsupported."
)
TRUNCATE_KEEP_INVALID = _d("truncate_keep_invalid", "Truncate keep invalid.")
TRUNCATE_LENGTH_INVALID = _d("truncate_length_invalid", "Truncate length invalid.")
TRUNCATE_MASK_CHAR_INVALID = _d("truncate_mask_char_invalid", "Truncate mask char invalid.")
WHEN_EXPRESSION_ERROR = _d("when_expression_error", "When expression error.")
WHEN_EXPRESSION_NOT_BOOLEAN = _d("when_expression_not_boolean", "When expression not boolean.")
WHEN_MASKED_REFERENCE_UNSUPPORTED = _d(
    "when_masked_reference_unsupported",
    "A masked. reference in when: is planned for 1.x; V1 reads original values only.",
    since="1.34.0",
)
WHEN_OUTSIDE_CLOSED_GRAMMAR = _d("when_outside_closed_grammar", "When outside closed grammar.")
WHEN_SOURCE_SNAPSHOT_MISSING = _d(
    "when_source_snapshot_missing",
    "A when: read needs a pre-mask snapshot that the route did not build.",
    since=UNRELEASED,
)

_d = _catalog.runtime("SubsetInternalError")

SUBSET_CLOSURE_INVARIANT_VIOLATED = _d(
    "subset_closure_invariant_violated", "Subset closure invariant violated."
)
SUBSET_CLOSURE_NONTERMINATION = _d(
    "subset_closure_nontermination", "Subset closure nontermination."
)
SUBSET_MATERIALIZE_COUNT_MISMATCH = _d(
    "subset_materialize_count_mismatch", "Subset materialize count mismatch."
)

_d = _catalog.runtime("TransformError")

CONFIG_REFERENCES_STORED_INDEX = _d(
    "config_references_stored_index", "Config references stored index."
)
DEDUPE_COLUMN_MISSING = _d("dedupe_column_missing", "Dedupe column missing.")
DEDUPE_UNSUPPORTED_TYPE = _d("dedupe_unsupported_type", "Dedupe unsupported type.")
DERIVE_COLUMN_ALREADY_EXISTS = _d("derive_column_already_exists", "Derive column already exists.")
DERIVE_EXPRESSION_ERROR = _d("derive_expression_error", "Derive expression error.")
DROP_COLUMN_MISSING = _d("drop_column_missing", "Drop column missing.")
DUPLICATE_SOURCE_FIELD_NAMES = _d("duplicate_source_field_names", "Duplicate source field names.")
FILTER_EXPRESSION_ERROR = _d("filter_expression_error", "Filter expression error.")
FILTER_EXPRESSION_NOT_BOOLEAN = _d(
    "filter_expression_not_boolean", "Filter expression not boolean."
)
SORT_ASCENDING_LENGTH_MISMATCH = _d(
    "sort_ascending_length_mismatch", "Sort ascending length mismatch."
)
SORT_COLUMN_MISSING = _d("sort_column_missing", "Sort column missing.")
SORT_UNSUPPORTED_TYPE = _d("sort_unsupported_type", "Sort unsupported type.")
UNKNOWN_TRANSFORM_OP = _d("unknown_transform_op", "Unknown transform op.")

_d = _catalog.runtime("UnifiedSliceInvariantError")

UNIFIED_SLICE_INVARIANT_VIOLATION = _d(
    "unified_slice_invariant_violation", "Unified slice invariant violation."
)

_d = _catalog.runtime("VaultError")

VAULT_CRYPTO_NOT_INSTALLED = _d(
    "vault_crypto_not_installed",
    "Vault crypto not installed.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
)
VAULT_FORMAT_UNSUPPORTED = _d(
    "vault_format_unsupported",
    "Vault format unsupported.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
)
VAULT_KEY_MISMATCH = _d(
    "vault_key_mismatch",
    "Vault key mismatch.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
)
# B-6 D1: the vault is published durably and exclusively; neither text names a path or errno.
VAULT_COMMIT_FAILED = _d(
    "vault_commit_failed",
    "The vault could not be written durably; publish no output that it would reverse.",
    since="1.26.0",
)
VAULT_EXISTS = _d(
    "vault_exists",
    "A vault already exists at the target; choose a new path or remove it with its outputs.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.26.0",
)
VAULT_PROTOCOL_VERSION_MISMATCH = _d(
    "vault_protocol_version_mismatch",
    "Vault protocol version mismatch.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
)
VAULT_ENTRY_TOO_LARGE = _d(
    "vault_entry_too_large",
    "One vault entry is larger than a vault segment can hold.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.33.0",
)
VAULT_TAMPERED = _d(
    "vault_tampered",
    "The vault file was changed or cut short after it was written.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.33.0",
)
VAULT_UNREADABLE = _d(
    "vault_unreadable",
    "Vault unreadable.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
)
VAULT_WRITER_UNSUPPORTED = _d(
    "vault_writer_unsupported",
    "Vault writer unsupported.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
)

_d = _catalog.runtime("WeakMaskSecret")

WEAK_MASK_SECRET = _d(
    "weak_mask_secret",
    "Weak mask secret.",
    phases=(Phase.RESOLVE,),
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
)

_d = _catalog.runtime("decoy_engine.execution._isolated_common")

INVALID_SUBSTRATE = _d("invalid_substrate", "Invalid substrate.")

_d = _catalog.runtime("decoy_engine.execution._strategies._categorical")

CATEGORICAL_POSITION_OUT_OF_DOMAIN = _d(
    "categorical_position_out_of_domain", "Categorical position out of domain."
)

_d = _catalog.runtime("decoy_engine.execution._strategies._faker_positional")

COMPUTED_DRAW_POSITION_OUT_OF_DOMAIN = _d(
    "computed_draw_position_out_of_domain",
    "Computed draw position out of domain.",
    since="1.35.0",
)
FAKER_POSITION_OUT_OF_DOMAIN = _d("faker_position_out_of_domain", "Faker position out of domain.")

_d = _catalog.runtime("decoy_engine.execution._strategies._fpe")

FPE_CHECKSUM_INVALID_SOURCE = _d("fpe_checksum_invalid_source", "FPE checksum invalid source.")
FPE_UNENCRYPTABLE_LENGTH = _d("fpe_unencryptable_length", "FPE unencryptable length.")

_d = _catalog.runtime("decoy_engine.execution._strategies._windowed_date")

WINDOWED_DATE_POSITION_OUT_OF_DOMAIN = _d(
    "windowed_date_position_out_of_domain", "Windowed date position out of domain."
)

_d = _catalog.runtime("decoy_engine.execution._transforms_table")

DERIVE_RESULT_NOT_CONVERTIBLE = _d(
    "derive_result_not_convertible", "Derive result not convertible."
)
TRANSFORM_LINEAGE_MISMATCH = _d("transform_lineage_mismatch", "Transform lineage mismatch.")

_d = _catalog.runtime("decoy_engine.execution.native._when_admission")

WHEN_PREDICATE_NOT_NATIVE = _d("when_predicate_not_native", "When predicate not native.")
WHEN_PREDICATE_OUTSIDE_NATIVE_SUBSET = _d(
    "when_predicate_outside_native_subset", "When predicate outside native subset."
)

_d = _catalog.runtime("decoy_engine.generation._window_admission")

GENERATION_NOT_REPRODUCIBLE = _d("generation_not_reproducible", "Generation not reproducible.")

_d = _catalog.runtime("decoy_engine.transforms.text_mask")

CHECKSUM_INVALID = _d("checksum_invalid", "Checksum invalid.")
SUB_MINIMUM_DOMAIN = _d("sub_minimum_domain", "Sub minimum domain.")

_d = _catalog.runtime("ProtectedDirAclFailed")

SCRATCH_ACL_FAILED = _d("scratch_acl_failed", "Scratch ACL failed.", since="1.7.0")

_d = _catalog.runtime("ProtectedDirUnsafe")

SCRATCH_UNSAFE = _d("scratch_unsafe", "Scratch unsafe.", since="1.7.0")

_d = _catalog.runtime("ScratchRootUnusable")

SCRATCH_ROOT_UNUSABLE = _d(
    "scratch_root_unusable",
    "The directory a temp variable names cannot hold scratch files.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.35.0",
)

_d = _catalog.runtime("RecordError")

RECORD_CORRUPT = _d("record_corrupt", "Record corrupt.", since="1.20.0")
RECORD_INVALID = _d("record_invalid", "Record invalid.", since="1.20.0")
RECORD_KIND_RESERVED = _d("record_kind_reserved", "Record kind reserved.", since="1.20.0")

_d = _catalog.runtime("ScanSourceError")

SCAN_SOURCE_FAILED = _d("scan_source_failed", "A table could not be scanned.", since="1.10.0")

# A detector or post-scan check met bytes that are not UTF-8; the summary names no cell.
_d = _catalog.runtime("UnreadableCellError")

CELL_UNREADABLE = _d("cell_unreadable", "A cell could not be read as text.", since=UNRELEASED)

# An explicit `post_scan.integrity: true` is never run unchecked: these refuse what it cannot judge.
_d = _catalog.runtime("ExecutionError")

POST_SCAN_INTEGRITY_SINK_UNREADABLE = _d(
    "post_scan_integrity_sink_unreadable",
    "The Post-scan integrity checks cannot read this sink back, so the run is refused.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.27.0",
)
POST_SCAN_INTEGRITY_TRANSFORMS_UNSUPPORTED = _d(
    "post_scan_integrity_transforms_unsupported",
    "The Post-scan integrity checks cannot compare a transformed table with its source.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.27.0",
)
# `post_scan.distribution` needs the run's inputs readable before the route runs; a loader run or
# any other deferred gate cannot give that, so it is refused rather than left unchecked.
POST_SCAN_DISTRIBUTION_DEFERRED = _d(
    "post_scan_distribution_deferred",
    "The Post-scan distribution check cannot read this run's inputs back, so the run is refused.",
    outcome=Outcome.CONFIGURATION,
    retry=RetryClass.CONFIGURATION_REPAIR,
    since="1.30.0",
)
# A non-FK table the full-frame route holds whole: refused when even the input plus one pandas
# copy cannot fit the kill ceiling, or a measured peak clears it by the calibration band.
NONFK_FULL_FRAME_CAPACITY_EXCEEDED = _d(
    "nonfk_full_frame_capacity_exceeded",
    "A job with no foreign keys would hold more memory than this machine can give it.",
    retry=RetryClass.ENVIRONMENT_REPAIR,
    since="1.34.0",
)
# Output assembly checks the masked frame against the source it was read from before it writes.
# Both are engine invariants (no job input can cause them), so there is no retry class to repair.
OUTPUT_ASSEMBLY_ROWS_CHANGED = _d(
    "output_assembly_rows_changed",
    "A masked frame no longer holds the rows of the source it was read from.",
    since="1.34.0",
)
OUTPUT_ASSEMBLY_COLUMNS_MISMATCH = _d(
    "output_assembly_columns_mismatch",
    "A masked frame no longer holds the columns of the source it was read from, in order.",
    since="1.34.0",
)
# A spool is input staging before any output exists, so `decoy.storage_capacity_exhausted`
# (a publication outcome) would name the wrong stage.
SPOOL_DISK_FULL = _d(
    "spool_disk_full",
    "The disk or quota for the local copy of a remote source is too small.",
    retry=RetryClass.ENVIRONMENT_REPAIR,
    since="1.30.0",
)

_d = _catalog.runtime("WindowedDateRowNumberError")

# The draw keys on `2 * row + draw`, so a row number must leave room for the odd draw in int64.
# `windowed_date_position_out_of_domain` (the wider 0 to 2**64 - 1 position domain of the mask
# route) is a different check: this one guards the draw's own domain.
WINDOWED_DATE_ROW_NUMBER_OUT_OF_RANGE = _d(
    "windowed_date_row_number_out_of_range",
    "A windowed_date global row number is below 0 or at or above 2**62.",
    since="1.33.0",
)

_d = _catalog.runtime("GenerationError")

# The one fixed-text translation of an adapter or pool failure on a provider column.
GENERATION_PROVIDER_FAILED = _d(
    "generation_provider_failed",
    "A provider column could not be generated.",
    since="1.32.0",
)

_d = _catalog.runtime("ParquetFixedListNullError")
PARQUET_FIXED_LIST_NULL = _d(
    "parquet_fixed_list_null",
    "Parquet cannot store a null fixed-size list cell.",
    phases=(Phase.MASK, Phase.FINALIZE, Phase.PUBLISH, Phase.UNKNOWN),
    retry=RetryClass.NEVER,
    since="1.35.0",
)

_d = _catalog.runtime("ValidatorStateError")

VALIDATOR_KEY_STATE_OVER_BUDGET = _d(
    "validator_key_state_over_budget",
    "A keyed validator would hold more state than its validation budget allows.",
    since="1.35.0",
)
VALIDATOR_SOURCE_PAIRING_MISMATCH = _d(
    "validator_source_pairing_mismatch",
    "The source rows read for a leak check do not line up with the published rows.",
    since="1.35.0",
)
VALIDATOR_TABLE_NOT_OBSERVED = _d(
    "validator_table_not_observed",
    "A table was marked complete or left to an owner, but no validator ever saw its rows.",
    since=UNRELEASED,
)
VALIDATOR_COLUMN_MISSING = _d(
    "validator_column_missing",
    "A validator needs a parent key or window column that the parent table does not have.",
    since="1.35.0",
)
VALIDATOR_CONFIG_NOT_OWNED = _d(
    "validator_config_not_owned",
    "The validation session bound to a run does not hold the validators the run is configured with.",
    since=UNRELEASED,
)
VALIDATOR_SESSION_UNAVAILABLE = _d(
    "validator_session_unavailable",
    "A table was left to an owner, but no open validation session exists to judge it.",
    since=UNRELEASED,
)
VALIDATOR_SPAN_REPEATED = _d(
    "validator_span_repeated",
    "A validator that can only read a table whole was given the table in several batches.",
    since="1.35.0",
)
_d = _catalog.runtime("SourceDateUnrepresentableError")
_SOURCE_READ: tuple[Phase, ...] = (Phase.RESOLVE, Phase.COMPILE, Phase.MASK)
_SOURCE_READ += (Phase.GENERATE, Phase.FINALIZE, Phase.UNKNOWN)
SOURCE_DATE_UNREPRESENTABLE = _d(
    "source_date_unrepresentable",
    "The source date column holds a date outside the supported calendar range, outside the "
    "nanosecond range, or in an unknown time zone.",
    phases=_SOURCE_READ,
    retry=RetryClass.NEVER,
    since=UNRELEASED,
)
_d = _catalog.runtime("SourceDateTypeUnsupportedError")
SOURCE_DATE_TYPE_UNSUPPORTED = _d(
    "source_date_type_unsupported",
    "The source column holds dates in a type, encoding or pandas metadata the engine does not read.",
    phases=_SOURCE_READ,
    retry=RetryClass.NEVER,
    since=UNRELEASED,
)

_d = _catalog.runtime("DateRangeError")

DATE_OUTSIDE_STRATEGY_RANGE = _d(
    "date_outside_strategy_range",
    "A date is outside the range its strategy can compute, and the column does not declare it.",
    retry=RetryClass.NEVER,
    since=UNRELEASED,
)
