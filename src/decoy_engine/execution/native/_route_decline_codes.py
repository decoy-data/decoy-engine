"""Structured, leak-safe route-decline records for the chunked native route (OBS-2b).

`NativeRouteEvidence.reroute_reason` is a composite free-text string that embeds column,
strategy and type text, so a consumer cannot attribute a decline to a column without
parsing identifiers that may contain the delimiter. This module defines the closed code
vocabulary and the one record shape that rides next to it: a code, the table, the column
(when the cause is inherently per-column) and `table_wide` (the CAUSAL scope of the cause,
independent of the routing consequence that every decline sends the whole table to the
oracle).

Records are emitted at each decision source, where the column is known, never at the
generic `_downgrade_to_oracle` helper, which erases per-column attribution. The record
holds an enum code and schema identifiers only: no provider, expression, exception or
type text.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping
from dataclasses import dataclass

from decoy_engine import reasons


class RouteDeclineCode(str, enum.Enum):
    """One member per distinct decline cause. The string values are the serialized form and
    are stable: rename a member, never its value. `OTHER` is for genuinely unknown input only."""

    # Table-wide causes.
    FK_RELATIONSHIP = reasons.route.FK_RELATIONSHIP
    NO_MASK_NODES = reasons.route.NO_MASK_NODES
    NON_SCALAR_NODE = reasons.route.NON_SCALAR_NODE
    ADAPTER_REQUESTED = reasons.route.ADAPTER_REQUESTED
    NATIVE_OFF_REQUESTED = reasons.route.NATIVE_OFF_REQUESTED
    UNCOVERED_OR_MISSING_COLUMNS = reasons.route.UNCOVERED_OR_MISSING_COLUMNS
    CRYPTO_EXT_UNAVAILABLE = reasons.route.CRYPTO_EXT_UNAVAILABLE
    FPE_EXT_UNAVAILABLE = reasons.route.FPE_EXT_UNAVAILABLE
    INDEX_EXT_UNAVAILABLE = reasons.route.INDEX_EXT_UNAVAILABLE
    RAW_HEX_EXT_UNAVAILABLE = reasons.route.RAW_HEX_EXT_UNAVAILABLE
    UNCONFIGURED_SET_MISMATCH = reasons.route.UNCONFIGURED_SET_MISMATCH
    # Defined for completeness but never surfaced publicly: an empty source reaches no
    # per-chunk builder, and its reroute reason is the unchanged `empty_input` string.
    EMPTY_INPUT = reasons.route.EMPTY_INPUT
    # Column-attributable causes.
    STRATEGY_VETOED_CHUNKED = reasons.route.STRATEGY_VETOED_CHUNKED
    GROUP_KEY_SELF_ANCHOR = reasons.route.GROUP_KEY_SELF_ANCHOR
    GROUP_KEY_MASKED_SIBLING = reasons.route.GROUP_KEY_MASKED_SIBLING
    FALLBACK_POLICY_NOT_NATIVE = reasons.route.FALLBACK_POLICY_NOT_NATIVE
    NO_NATIVE_KERNEL_OR_POOL = reasons.route.NO_NATIVE_KERNEL_OR_POOL
    WHEN_PREDICATE_NOT_NATIVE = reasons.route.WHEN_PREDICATE_NOT_NATIVE
    WHEN_OUTSIDE_SUBSET = reasons.route.WHEN_OUTSIDE_SUBSET
    FAKER_SOURCE_NOT_STRING = reasons.route.FAKER_SOURCE_NOT_STRING
    FAKER_SCHEMA_NOT_GUARANTEED = reasons.route.FAKER_SCHEMA_NOT_GUARANTEED
    FAKER_METADATA_NOT_ALLOWLISTED = reasons.route.FAKER_METADATA_NOT_ALLOWLISTED
    FPE_CHECKSUM_NOT_NATIVE = reasons.route.FPE_CHECKSUM_NOT_NATIVE
    HASH_CONFIG_REJECTED = reasons.route.HASH_CONFIG_REJECTED
    FAKER_PROVIDER_NOT_NATIVE = reasons.route.FAKER_PROVIDER_NOT_NATIVE
    FAKER_COMPUTED_OUTPUT_TYPE_UNSUPPORTED = reasons.route.FAKER_COMPUTED_OUTPUT_TYPE_UNSUPPORTED
    SOURCE_TYPE_NOT_STRING = reasons.route.SOURCE_TYPE_NOT_STRING
    SOURCE_TYPE_NOT_NUMERIC = reasons.route.SOURCE_TYPE_NOT_NUMERIC
    GROUP_KEY_SIBLING_MISSING = reasons.route.GROUP_KEY_SIBLING_MISSING
    GROUP_KEY_SIBLING_TYPE_NOT_NATIVE = reasons.route.GROUP_KEY_SIBLING_TYPE_NOT_NATIVE
    FAKER_PROVIDER_OUTPUT_NOT_STRING = reasons.route.FAKER_PROVIDER_OUTPUT_NOT_STRING
    # Kernel-less families and the no-operator fallback (`column_decline_code`).
    KERNEL_LESS_WHOLE_COLUMN = reasons.route.KERNEL_LESS_WHOLE_COLUMN
    KERNEL_LESS_EXPRESSION = reasons.route.KERNEL_LESS_EXPRESSION
    KERNEL_LESS_MULTI_COLUMN = reasons.route.KERNEL_LESS_MULTI_COLUMN
    KERNEL_LESS_VAULT = reasons.route.KERNEL_LESS_VAULT
    KERNEL_LESS_PER_ROW_FAKER = reasons.route.KERNEL_LESS_PER_ROW_FAKER
    KERNEL_LESS_PER_ROW_TEXT = reasons.route.KERNEL_LESS_PER_ROW_TEXT
    NO_NATIVE_OPERATOR = reasons.route.NO_NATIVE_OPERATOR
    # Config-rejection causes of the native operators.
    CATEGORICAL_NOT_DETERMINISTIC = reasons.route.CATEGORICAL_NOT_DETERMINISTIC
    CATEGORICAL_REQUIRES_NAMESPACE = reasons.route.CATEGORICAL_REQUIRES_NAMESPACE
    CATEGORICAL_CATEGORIES_NOT_NONEMPTY_LIST = (
        reasons.route.CATEGORICAL_CATEGORIES_NOT_NONEMPTY_LIST
    )
    CATEGORICAL_CATEGORIES_NOT_ALL_STRING = reasons.route.CATEGORICAL_CATEGORIES_NOT_ALL_STRING
    CATEGORICAL_WEIGHTS_SHAPE = reasons.route.CATEGORICAL_WEIGHTS_SHAPE
    CATEGORICAL_WEIGHTS_NOT_NUMERIC = reasons.route.CATEGORICAL_WEIGHTS_NOT_NUMERIC
    CATEGORICAL_WEIGHTS_NEGATIVE = reasons.route.CATEGORICAL_WEIGHTS_NEGATIVE
    CATEGORICAL_WEIGHTS_UNBUILDABLE_CDF = reasons.route.CATEGORICAL_WEIGHTS_UNBUILDABLE_CDF
    CATEGORICAL_FROM_PROFILE_NOT_CHUNK_SAFE = reasons.route.CATEGORICAL_FROM_PROFILE_NOT_CHUNK_SAFE
    BUCKET_PERTURB_REQUIRES_NAMESPACE = reasons.route.BUCKET_PERTURB_REQUIRES_NAMESPACE
    BUCKET_PERTURB_UNSUPPORTED_BUCKET = reasons.route.BUCKET_PERTURB_UNSUPPORTED_BUCKET
    BUCKET_PERTURB_REQUIRES_DATE_FORMAT = reasons.route.BUCKET_PERTURB_REQUIRES_DATE_FORMAT
    BUCKET_PERTURB_TIMEZONE_DIRECTIVE = reasons.route.BUCKET_PERTURB_TIMEZONE_DIRECTIVE
    BUCKET_PERTURB_SPECIAL_DATE_FORMAT = reasons.route.BUCKET_PERTURB_SPECIAL_DATE_FORMAT
    BUCKET_PERTURB_DATE_FORMAT_UNSUPPORTED = reasons.route.BUCKET_PERTURB_DATE_FORMAT_UNSUPPORTED
    BUCKET_PERTURB_PRESERVE_VALUES_INVALID = reasons.route.BUCKET_PERTURB_PRESERVE_VALUES_INVALID
    DATE_SHIFT_REQUIRES_NAMESPACE = reasons.route.DATE_SHIFT_REQUIRES_NAMESPACE
    DATE_SHIFT_GROUP_BY_NOT_NATIVE = reasons.route.DATE_SHIFT_GROUP_BY_NOT_NATIVE
    DATE_SHIFT_REQUIRES_DATE_FORMAT = reasons.route.DATE_SHIFT_REQUIRES_DATE_FORMAT
    DATE_SHIFT_SPECIAL_DATE_FORMAT = reasons.route.DATE_SHIFT_SPECIAL_DATE_FORMAT
    DATE_SHIFT_TIMEZONE_DIRECTIVE = reasons.route.DATE_SHIFT_TIMEZONE_DIRECTIVE
    DATE_SHIFT_PRESERVE_VALUES_INVALID = reasons.route.DATE_SHIFT_PRESERVE_VALUES_INVALID
    DATE_SHIFT_MIN_DAYS_NOT_INT = reasons.route.DATE_SHIFT_MIN_DAYS_NOT_INT
    DATE_SHIFT_MAX_DAYS_NOT_INT = reasons.route.DATE_SHIFT_MAX_DAYS_NOT_INT
    DATE_SHIFT_JITTER_DAYS_WITH_BOUNDS = reasons.route.DATE_SHIFT_JITTER_DAYS_WITH_BOUNDS
    DATE_SHIFT_JITTER_DAYS_INVALID = reasons.route.DATE_SHIFT_JITTER_DAYS_INVALID
    DATE_SHIFT_JITTER_DAYS_OUT_OF_RANGE = reasons.route.DATE_SHIFT_JITTER_DAYS_OUT_OF_RANGE
    DATE_SHIFT_MIN_DAYS_INVALID = reasons.route.DATE_SHIFT_MIN_DAYS_INVALID
    DATE_SHIFT_MAX_DAYS_INVALID = reasons.route.DATE_SHIFT_MAX_DAYS_INVALID
    DATE_SHIFT_MIN_DAYS_OUT_OF_RANGE = reasons.route.DATE_SHIFT_MIN_DAYS_OUT_OF_RANGE
    DATE_SHIFT_MAX_DAYS_OUT_OF_RANGE = reasons.route.DATE_SHIFT_MAX_DAYS_OUT_OF_RANGE
    DATE_SHIFT_WINDOW_ZERO = reasons.route.DATE_SHIFT_WINDOW_ZERO
    DATE_SHIFT_TYPED_TYPE_NOT_NATIVE = reasons.route.DATE_SHIFT_TYPED_TYPE_NOT_NATIVE
    GROUP_KEY_REQUIRES_GROUP_BY = reasons.route.GROUP_KEY_REQUIRES_GROUP_BY
    GROUP_KEY_LENGTH_NOT_INT = reasons.route.GROUP_KEY_LENGTH_NOT_INT
    GROUP_KEY_LENGTH_OUT_OF_RANGE = reasons.route.GROUP_KEY_LENGTH_OUT_OF_RANGE
    TEXT_REDACT_NER_NOT_NATIVE = reasons.route.TEXT_REDACT_NER_NOT_NATIVE
    TEXT_REDACT_TOKEN_NOT_STRING = reasons.route.TEXT_REDACT_TOKEN_NOT_STRING
    TEXT_REDACT_DETECTORS_MALFORMED = reasons.route.TEXT_REDACT_DETECTORS_MALFORMED
    TEXT_MASK_NER_NOT_NATIVE = reasons.route.TEXT_MASK_NER_NOT_NATIVE
    BUCKETIZE_INTEGER_WIDTH_OUT_OF_RANGE = reasons.route.BUCKETIZE_INTEGER_WIDTH_OUT_OF_RANGE
    BUCKETIZE_DECLARED_INTEGER_OUTPUT = reasons.route.BUCKETIZE_DECLARED_INTEGER_OUTPUT
    TRUNCATE_LENGTH_INVALID = reasons.route.TRUNCATE_LENGTH_INVALID
    TRUNCATE_KEEP_INVALID = reasons.route.TRUNCATE_KEEP_INVALID
    TRUNCATE_MASK_CHAR_INVALID = reasons.route.TRUNCATE_MASK_CHAR_INVALID
    REDACT_WITH_NOT_STRING = reasons.route.REDACT_WITH_NOT_STRING
    SLICE_SOURCE_LOADER_PRESENT = reasons.route.SLICE_SOURCE_LOADER_PRESENT
    SLICE_NOT_SINGLE_MASK_TABLE = reasons.route.SLICE_NOT_SINGLE_MASK_TABLE
    SLICE_SOURCE_NOT_ADMITTED_FILE = reasons.route.SLICE_SOURCE_NOT_ADMITTED_FILE
    SLICE_RESIDENT_SOURCES_MISMATCH = reasons.route.SLICE_RESIDENT_SOURCES_MISMATCH
    SLICE_SOURCE_NOT_RESIDENT = reasons.route.SLICE_SOURCE_NOT_RESIDENT
    SLICE_DUPLICATE_RESIDENT_FIELD = reasons.route.SLICE_DUPLICATE_RESIDENT_FIELD
    SLICE_TABLE_TRANSFORMS_PRESENT = reasons.route.SLICE_TABLE_TRANSFORMS_PRESENT
    # Unified-slice causes: cheap admission, then resident-contract admission and run time.
    SLICE_COLUMNS_MALFORMED = reasons.route.SLICE_COLUMNS_MALFORMED
    SLICE_CONFIG_NAMES_MISMATCH = reasons.route.SLICE_CONFIG_NAMES_MISMATCH
    SLICE_VAULT_COLUMN_PRESENT = reasons.route.SLICE_VAULT_COLUMN_PRESENT
    SLICE_WHEN_NAME_COLLISION = reasons.route.SLICE_WHEN_NAME_COLLISION
    SLICE_WHEN_REFERENCE_MISSING = reasons.route.SLICE_WHEN_REFERENCE_MISSING
    SLICE_SOURCE_MALFORMED = reasons.route.SLICE_SOURCE_MALFORMED
    SLICE_SOURCE_STORED_INDEX = reasons.route.SLICE_SOURCE_STORED_INDEX
    SLICE_SOURCE_NULL_TYPED_FIELD = reasons.route.SLICE_SOURCE_NULL_TYPED_FIELD
    SLICE_FRAME_CONVERSION_FAILED = reasons.route.SLICE_FRAME_CONVERSION_FAILED
    SLICE_FRAME_INDEX_MISMATCH = reasons.route.SLICE_FRAME_INDEX_MISMATCH
    SLICE_FRAME_COLUMNS_MISMATCH = reasons.route.SLICE_FRAME_COLUMNS_MISMATCH
    SLICE_FRAME_ROUND_TRIP_FAILED = reasons.route.SLICE_FRAME_ROUND_TRIP_FAILED
    SLICE_FRAME_ROUND_TRIP_MISMATCH = reasons.route.SLICE_FRAME_ROUND_TRIP_MISMATCH
    SLICE_TABLE_NOT_FULL_FRAME = reasons.route.SLICE_TABLE_NOT_FULL_FRAME
    SLICE_NODE_SET_INVALID = reasons.route.SLICE_NODE_SET_INVALID
    SLICE_NODE_NOT_SCALAR = reasons.route.SLICE_NODE_NOT_SCALAR
    SLICE_OPERATOR_OBLIGATION_NOT_ROUTED = reasons.route.SLICE_OPERATOR_OBLIGATION_NOT_ROUTED
    SLICE_RESIDENT_TYPE_NOT_ADMITTED = reasons.route.SLICE_RESIDENT_TYPE_NOT_ADMITTED
    SLICE_NAMESPACE_NOT_UTF8 = reasons.route.SLICE_NAMESPACE_NOT_UTF8
    SLICE_KEY_BINDING_MISSING = reasons.route.SLICE_KEY_BINDING_MISSING
    SLICE_NODE_COVERAGE_MISMATCH = reasons.route.SLICE_NODE_COVERAGE_MISMATCH
    SLICE_NULL_BEARING_INTEGER = reasons.route.SLICE_NULL_BEARING_INTEGER
    SLICE_STRATEGY_NOT_BOUND = reasons.route.SLICE_STRATEGY_NOT_BOUND
    SLICE_OUTPUT_TYPE_INDETERMINATE = reasons.route.SLICE_OUTPUT_TYPE_INDETERMINATE
    SLICE_SOURCE_IDENTITY_CHANGED = reasons.route.SLICE_SOURCE_IDENTITY_CHANGED
    SLICE_RUNTIME_REROUTE = reasons.route.SLICE_RUNTIME_REROUTE
    SLICE_QUARANTINE_PRESENT = reasons.route.SLICE_QUARANTINE_PRESENT
    # Existing route reasons the first checks of the slice already had; reused, not duplicated.
    NON_PANDAS_SUBSTRATE_REQUESTED = reasons.route.NON_PANDAS_SUBSTRATE_REQUESTED
    FIDELITY_REPORT_REQUESTED = reasons.route.FIDELITY_REPORT_REQUESTED
    POST_VALIDATION_REQUESTED = reasons.route.POST_VALIDATION_REQUESTED
    VAULT_WRITER_REQUESTED = reasons.route.VAULT_WRITER_REQUESTED
    POST_SCAN_MODELS_RESIDENT = reasons.route.POST_SCAN_MODELS_RESIDENT
    # A declared casting contract kept the table off the slice (`declared_route_guard`).
    DECLARED_CAST_ROUTE_UNSUPPORTED = reasons.route.DECLARED_CAST_ROUTE_UNSUPPORTED
    DECLARED_CAST_INPUT_TYPE_INCOMPATIBLE = reasons.route.DECLARED_CAST_INPUT_TYPE_INCOMPATIBLE
    PROTECTED_QUARANTINE_UNAVAILABLE = reasons.route.PROTECTED_QUARANTINE_UNAVAILABLE
    OTHER = reasons.route.OTHER


@dataclass(frozen=True)
class RouteDeclineRecord:
    """One decline cause. `column is None` exactly when `table_wide`."""

    code: RouteDeclineCode
    table: str
    column: str | None
    table_wide: bool

    def __post_init__(self) -> None:
        if (self.column is None) != self.table_wide:
            raise ValueError("RouteDeclineRecord: column is None if and only if table_wide")

    def to_payload(self) -> dict[str, object]:
        """The JSON-safe public form: exactly code, table, column, table_wide."""
        return {
            "code": self.code.value,
            "table": self.table,
            "column": self.column,
            "table_wide": self.table_wide,
        }


@dataclass(frozen=True)
class ConfigRejection:
    """A config gate's unlocated verdict: the legacy reason string (unchanged) and its code.

    The record needs a table and column, which a gate that serves table-free callers does not
    have. A caller that knows them passes `reason` and `code` to `coded()`."""

    reason: str
    code: RouteDeclineCode


@dataclass(frozen=True)
class CodedDecline:
    """A decision source's verdict: the legacy reason string (unchanged) plus its record."""

    reason: str
    record: RouteDeclineRecord


def table_decline(code: RouteDeclineCode, table: str) -> RouteDeclineRecord:
    return RouteDeclineRecord(code, table, None, True)


def column_decline(code: RouteDeclineCode, table: str, column: str) -> RouteDeclineRecord:
    return RouteDeclineRecord(code, table, column, False)


def coded(
    reason: str, code: RouteDeclineCode, table: str, column: str | None = None
) -> CodedDecline:
    """Pair a legacy reason with its record; a `None` column is a table-wide cause."""
    record = table_decline(code, table) if column is None else column_decline(code, table, column)
    return CodedDecline(reason, record)


# A strategy with no native kernel, by the family that names why. Beside the enum it uses so the
# operator registry stays a stdlib-and-pyarrow leaf. `tests/sentry/defects/test_kernel_less_families.py`
# checks it against the capability table, the chunk-safe vocabulary and the operator registry.
KERNEL_LESS_FAMILY: Mapping[str, RouteDeclineCode] = {
    "shuffle": RouteDeclineCode.KERNEL_LESS_WHOLE_COLUMN,
    "geo_generalize": RouteDeclineCode.KERNEL_LESS_WHOLE_COLUMN,
    "formula": RouteDeclineCode.KERNEL_LESS_EXPRESSION,
    "derived": RouteDeclineCode.KERNEL_LESS_EXPRESSION,
    "derived_aggregate": RouteDeclineCode.KERNEL_LESS_EXPRESSION,
    "grouped_series": RouteDeclineCode.KERNEL_LESS_EXPRESSION,
    "nested": RouteDeclineCode.KERNEL_LESS_MULTI_COLUMN,
    "joint_mask": RouteDeclineCode.KERNEL_LESS_MULTI_COLUMN,
    "tokenize": RouteDeclineCode.KERNEL_LESS_VAULT,
    "email_mask": RouteDeclineCode.KERNEL_LESS_PER_ROW_TEXT,
    "ip_prefix": RouteDeclineCode.KERNEL_LESS_PER_ROW_TEXT,
}

# Provider classes (`_provider_class.classify_provider`) with no bounded pool and no kernel.
_PER_ROW_PROVIDER_CLASSES = frozenset({"python_only", "reject_large"})


def column_decline_code(
    strategy: str, *, provider_class: str | None = None, own_cell: bool = False
) -> RouteDeclineCode:
    """The decline code for a column whose strategy has no native operator, from one place.

    A Faker column reads its provider class: a provider with no pool is per-row work, and a pool
    provider outside the allowlist keeps `faker_provider_not_native`. A composite bundle is
    per-row work too. Any other strategy is in `KERNEL_LESS_FAMILY` or has no operator yet.
    `own_cell` is a column of a whole-column family whose config needs its own cell only."""
    if own_cell:
        return RouteDeclineCode.NO_NATIVE_OPERATOR
    if strategy == "faker":
        if provider_class in _PER_ROW_PROVIDER_CLASSES:
            return RouteDeclineCode.KERNEL_LESS_PER_ROW_FAKER
        return RouteDeclineCode.FAKER_PROVIDER_NOT_NATIVE
    if strategy == "<composite>":
        return RouteDeclineCode.KERNEL_LESS_PER_ROW_FAKER
    return KERNEL_LESS_FAMILY.get(strategy, RouteDeclineCode.NO_NATIVE_OPERATOR)


def node_rejection(
    strategy: str,
    *,
    native: bool,
    kernel_refused: bool,
    config: ConfigRejection | None,
    provider: str | None,
    own_cell: bool = False,
) -> RouteDeclineCode | None:
    """Why a node is not native, from one source: the kernel or pool refusal first, then the
    config refusal, then a refusal by capability alone. None exactly when the node is native."""
    if native:
        return None
    if config is not None and not kernel_refused:
        return config.code
    provider_class = None
    if strategy == "faker":
        # Lazy: the provider registry is heavy and this module stays a leaf.
        from decoy_engine.execution.native._provider_class import classify_provider

        provider_class = classify_provider(provider or "", None)
    return column_decline_code(strategy, provider_class=provider_class, own_cell=own_cell)


# The plan error code a failed truncate config carries, to the route member that names it. A
# code outside the table fails closed to `OTHER`; the sentry compares the keys with the codes
# `check_truncate_config` raises.
TRUNCATE_PLAN_CODES: Mapping[str, RouteDeclineCode] = {
    str(reasons.plan.TRUNCATE_LENGTH_INVALID): RouteDeclineCode.TRUNCATE_LENGTH_INVALID,
    str(reasons.plan.TRUNCATE_KEEP_INVALID): RouteDeclineCode.TRUNCATE_KEEP_INVALID,
    str(reasons.plan.TRUNCATE_MASK_CHAR_INVALID): RouteDeclineCode.TRUNCATE_MASK_CHAR_INVALID,
}

# `transforms.date_shift.WINDOW_PROBLEMS` key to route member. Each key is its member's value
# without the `date_shift_` prefix; the sentry compares the keys with `WINDOW_PROBLEMS`.
DATE_SHIFT_PROBLEM_CODES: Mapping[str, RouteDeclineCode] = {
    member.value.removeprefix("date_shift_"): member
    for member in (
        RouteDeclineCode.DATE_SHIFT_JITTER_DAYS_WITH_BOUNDS,
        RouteDeclineCode.DATE_SHIFT_JITTER_DAYS_INVALID,
        RouteDeclineCode.DATE_SHIFT_JITTER_DAYS_OUT_OF_RANGE,
        RouteDeclineCode.DATE_SHIFT_MIN_DAYS_INVALID,
        RouteDeclineCode.DATE_SHIFT_MAX_DAYS_INVALID,
        RouteDeclineCode.DATE_SHIFT_MIN_DAYS_OUT_OF_RANGE,
        RouteDeclineCode.DATE_SHIFT_MAX_DAYS_OUT_OF_RANGE,
        RouteDeclineCode.DATE_SHIFT_WINDOW_ZERO,
    )
}


def decline_payload(records: tuple[RouteDeclineRecord, ...]) -> list[dict[str, object]]:
    return [r.to_payload() for r in records]


__all__ = [
    "DATE_SHIFT_PROBLEM_CODES",
    "KERNEL_LESS_FAMILY",
    "TRUNCATE_PLAN_CODES",
    "CodedDecline",
    "ConfigRejection",
    "RouteDeclineCode",
    "RouteDeclineRecord",
    "coded",
    "column_decline",
    "column_decline_code",
    "decline_payload",
    "node_rejection",
    "table_decline",
]
