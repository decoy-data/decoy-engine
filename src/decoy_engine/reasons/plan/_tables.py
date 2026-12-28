"""Finite code families of the ``plan`` namespace: one explicit entry per member."""

from __future__ import annotations

from collections.abc import Mapping

from decoy_engine.reasons import plan
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED
from decoy_engine.reasons._types import ReasonCode

__all__ = ["GROUPED_SERIES_MISSING_REF_BY_KEY", "STRATEGY_OPTION_VALUE_REASONS"]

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
        plan.STRATEGY_OPTION_VALUE_INVALID,
    )
}
