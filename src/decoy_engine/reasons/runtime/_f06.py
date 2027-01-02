"""Catalog of the ``runtime`` namespace: F06 value failures and protected quarantine outcomes."""

from __future__ import annotations

from typing import Any

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED
from decoy_engine.reasons._types import Phase, RetryClass

__all__ = [
    "DECLARED_BOOLEAN_INVALID",
    "DECLARED_COBOL_INVALID",
    "DECLARED_CURRENCY_INVALID",
    "DECLARED_DATE_INVALID",
    "DECLARED_DECIMAL_INVALID",
    "DECLARED_DECIMAL_OVERFLOW",
    "DECLARED_DECIMAL_PRECISION_LOSS",
    "DECLARED_INTEGER_INVALID",
    "DECLARED_INTEGER_OVERFLOW",
    "DECLARED_OUTPUT_WIDTH_OVERFLOW",
    "DERIVE_RESULT_LENGTH_MISMATCH",
    "FIXED_WIDTH_BYTE_POSITIONS",
    "FIXED_WIDTH_OUTSIDE_COLUMNS_NOT_BLANK",
    "FIXED_WIDTH_PARSE_ERROR",
    "FIXED_WIDTH_RECORD_OVERLONG",
    "PROTECTED_QUARANTINE_ACCESS_DENIED",
    "PROTECTED_QUARANTINE_CLEANUP_FAILED",
    "PROTECTED_QUARANTINE_EXPIRED",
    "PROTECTED_QUARANTINE_SEAL_FAILED",
    "PROTECTED_QUARANTINE_WRITE_FAILED",
    "TRANSFORM_FAILED",
]

_d = _catalog.runtime("decoy_engine.declared_casting")
# A value failure is repaired in the data, never by retrying the operation.
_VALUE: dict[str, Any] = {
    "retry": RetryClass.NEVER,
    "phases": (Phase.MASK, Phase.FINALIZE, Phase.UNKNOWN),
    "since": "1.4.0",
}
_STORE: dict[str, Any] = {
    "retry": RetryClass.ENVIRONMENT_REPAIR,
    "phases": (Phase.FINALIZE, Phase.PUBLISH, Phase.UNKNOWN),
    "since": "1.4.0",
}
_ACCESS: dict[str, Any] = {
    "retry": RetryClass.NEVER,
    "phases": (Phase.FINALIZE, Phase.UNKNOWN),
    "since": "1.4.0",
}

DECLARED_INTEGER_INVALID = _d(
    "declared_integer_invalid",
    "A value does not match the declared integer grammar. If it is a word for no value, such as "
    "NA, list it in sentinel_to_null.",
    **_VALUE,
)
DECLARED_INTEGER_OVERFLOW = _d(
    "declared_integer_overflow", "A value is outside the declared integer range.", **_VALUE
)
DECLARED_BOOLEAN_INVALID = _d(
    "declared_boolean_invalid",
    "A value is not a boolean under the declared format.",
    **{**_VALUE, "since": "1.23.0"},
)
DECLARED_DECIMAL_INVALID = _d(
    "declared_decimal_invalid",
    "A value does not match the declared decimal grammar. If it is a word for no value, such as "
    "NA, list it in sentinel_to_null.",
    **_VALUE,
)
DECLARED_DECIMAL_PRECISION_LOSS = _d(
    "declared_decimal_precision_loss",
    "A value would lose digits under the declared decimal scale.",
    **_VALUE,
)
DECLARED_DECIMAL_OVERFLOW = _d(
    "declared_decimal_overflow", "A value exceeds the declared decimal precision.", **_VALUE
)
DECLARED_DATE_INVALID = _d(
    "declared_date_invalid",
    "A value is not a valid date under the declared format. If it is a word for no value, such as "
    "NA, list it in sentinel_to_null.",
    **_VALUE,
)
DECLARED_CURRENCY_INVALID = _d(
    "declared_currency_invalid",
    "A value does not match the declared currency format. If it is a word for no value, such as "
    "NA, list it in sentinel_to_null.",
    **_VALUE,
)
DECLARED_COBOL_INVALID = _d(
    "declared_cobol_invalid", "A value does not match the declared COBOL field encoding.", **_VALUE
)
DECLARED_OUTPUT_WIDTH_OVERFLOW = _d(
    "declared_output_width_overflow",
    "A rendered value exceeds the declared output width.",
    **_VALUE,
)
FIXED_WIDTH_PARSE_ERROR = _d(
    "fixed_width_parse_error",
    "A fixed-width line does not match its layout: it is too short, holds a value that cannot be "
    "read as the column's type, or is not UTF-8. Check the line, and the layout's start, width and "
    "type values.",
    retry=RetryClass.NEVER,
    phases=(Phase.RESOLVE, Phase.UNKNOWN),
    since="1.57.0",
)
FIXED_WIDTH_BYTE_POSITIONS = _d(
    "fixed_width_byte_positions",
    "Every line of a fixed-width file has the same length in bytes but not in characters, so the "
    "file looks written by byte positions. Layout positions count characters. Save the file with "
    "positions in characters, or in a one-byte encoding converted to UTF-8 by position.",
    retry=RetryClass.NEVER,
    phases=(Phase.RESOLVE, Phase.UNKNOWN),
    since="1.59.0",
)
FIXED_WIDTH_OUTSIDE_COLUMNS_NOT_BLANK = _d(
    "fixed_width_outside_columns_not_blank",
    "A fixed-width line holds a character that is not a space before the first column, between two "
    "columns or after the last one. A value may have shifted out of its column. Fix the line or the layout, declare "
    "the extra field as a column, or set exact_record_width to false.",
    retry=RetryClass.NEVER,
    phases=(Phase.RESOLVE, Phase.UNKNOWN),
    since="1.59.0",
)
FIXED_WIDTH_RECORD_OVERLONG = _d(
    "fixed_width_record_overlong",
    "A fixed-width record is longer than the layout's declared record width.",
    retry=RetryClass.NEVER,
    phases=(Phase.RESOLVE, Phase.UNKNOWN),
    since="1.4.0",
)
PROTECTED_QUARANTINE_WRITE_FAILED = _d(
    "protected_quarantine_write_failed",
    "A row could not be written to the protected quarantine store.",
    **_STORE,
)
PROTECTED_QUARANTINE_SEAL_FAILED = _d(
    "protected_quarantine_seal_failed",
    "The protected quarantine artifact could not be sealed.",
    **_STORE,
)
PROTECTED_QUARANTINE_CLEANUP_FAILED = _d(
    "protected_quarantine_cleanup_failed",
    "A sealed protected quarantine artifact of a failed run could not be removed and needs reconciliation.",
    **{**_STORE, "phases": (Phase.CLEANUP, Phase.FINALIZE, Phase.UNKNOWN)},
)
PROTECTED_QUARANTINE_ACCESS_DENIED = _d(
    "protected_quarantine_access_denied",
    "Access to the protected quarantine artifact was denied.",
    **_ACCESS,
)
PROTECTED_QUARANTINE_EXPIRED = _d(
    "protected_quarantine_expired",
    "The protected quarantine artifact is past its retention period.",
    **_ACCESS,
)

_d = _catalog.runtime("decoy_engine.execution._transforms_table")

DERIVE_RESULT_LENGTH_MISMATCH = _d(
    "derive_result_length_mismatch", "Derive result length mismatch.", since="1.46.0"
)
TRANSFORM_FAILED = _d("transform_failed", "Transform failed.", since="1.46.0")
