"""Finite code families of the ``plan`` namespace: one explicit entry per member."""

from __future__ import annotations

from collections.abc import Mapping

from decoy_engine.reasons import plan
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED
from decoy_engine.reasons._types import ReasonCode

__all__ = [
    "COMPOSITE_BUNDLE_REASONS",
    "GROUPED_SERIES_MISSING_REF_BY_KEY",
    "STRATEGY_OPTION_VALUE_REASONS",
]

# Every reason that a `composite_custom` bundle cannot be drawn, whatever the registry holds.
COMPOSITE_BUNDLE_REASONS: Mapping[str, ReasonCode] = {
    str(code): code
    for code in (
        plan.COMPOSITE_CUSTOM_BUNDLE_ITEM_MISSING_KEYS,
        plan.COMPOSITE_CUSTOM_BUNDLE_ITEM_SHAPE,
        plan.COMPOSITE_CUSTOM_BUNDLE_SIZE,
        plan.COMPOSITE_CUSTOM_DUPLICATE_COLUMNS,
        plan.COMPOSITE_CUSTOM_NO_NESTING,
    )
}

# The only two reference keys a grouped_series column carries.
GROUPED_SERIES_MISSING_REF_BY_KEY: Mapping[str, ReasonCode] = {
    "group_by": plan.GROUPED_SERIES_MISSING_GROUP_BY_REF,
    "order_by": plan.GROUPED_SERIES_MISSING_ORDER_BY_REF,
}

# Every reason a wrong value of a strategy option can have. A description or a rule that names
# another one fails at this table.
STRATEGY_OPTION_VALUE_REASONS: Mapping[str, ReasonCode] = {
    str(code): code
    for code in (
        plan.CODE_SET_CORPUS_NOT_FOUND,
        plan.CODE_SET_NAME_MISSING,
        plan.CODE_SET_RESERVED_LICENSED_NAME,
        plan.GEO_GENERALIZE_INVALID_CASCADE,
        plan.GEO_GENERALIZE_INVALID_CASCADE_LEVEL,
        plan.GEO_GENERALIZE_MISSING_SUPPRESS,
        plan.GEO_GENERALIZE_UNSUPPORTED_TYPE,
        plan.JOINT_MASK_COLUMNS_MISSING,
        plan.JOINT_MASK_KEY_BY_MISSING,
        plan.JOINT_MASK_REFERENCE_MISSING,
        plan.JOINT_MASK_REFERENCE_NOT_FOUND,
        plan.DATE_SHIFT_MISSING_GROUP_BY_REF,
        plan.DERIVED_AGGREGATE_COLUMN_MISSING,
        plan.DERIVED_AGGREGATE_MISSING_COLUMN_REF,
        plan.DERIVED_BOUNDS_INVALID,
        plan.DERIVED_BOUNDS_INVERTED,
        plan.DERIVED_EXPRESSION_MISSING,
        plan.EMPTY_DOMAIN_POOL,
        plan.FPE_CHARSET_DEGENERATE,
        plan.FPE_CHARSET_DUPLICATE_SYMBOLS,
        plan.FPE_CHARSET_NON_ASCII,
        plan.FPE_CHECKSUM_CHARSET_INCOMPATIBLE,
        plan.FPE_CHECKSUM_IBAN_UNSUPPORTED,
        plan.FPE_CHECKSUM_UNKNOWN_SCHEME,
        plan.GROUPED_SERIES_GROUP_BY_EQUALS_ORDER_BY,
        plan.GROUPED_SERIES_GROUP_BY_MISSING,
        plan.GROUPED_SERIES_MISSING_GROUP_BY_REF,
        plan.GROUPED_SERIES_MISSING_ORDER_BY_REF,
        plan.GROUPED_SERIES_ORDER_BY_MISSING,
        plan.GROUPED_SERIES_STEP_OUT_OF_RANGE,
        plan.GROUP_KEY_GROUP_BY_MISSING,
        plan.GROUP_KEY_LENGTH_ODD,
        plan.GROUP_KEY_LENGTH_OUT_OF_RANGE,
        plan.GROUP_KEY_MISSING_GROUP_BY_REF,
        plan.TRUNCATE_LENGTH_INVALID,
        plan.WINDOWED_DATE_ANCHOR_MISSING,
        plan.WINDOWED_DATE_MISSING_ANCHOR_REF,
        plan.STRATEGY_OPTION_VALUE_INVALID,
    )
}
