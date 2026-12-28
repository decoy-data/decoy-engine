"""The options of the strategies that coarsen, move or compute a number, a date or a category."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.bucketize_width import BUCKETIZE_FORMAT_NAMES, BUCKETIZE_FORMATS
from decoy_engine.contracts.category_weights import weights_problem
from decoy_engine.contracts.option_row import (
    Checked,
    NullMeans,
    OptionRow,
    OptionSpec,
    OptionType,
    falsy,
    joined_names,
    option_row,
)
from decoy_engine.transforms.bucket_perturb import BUCKET_NAMES, DEFAULT_BUCKET
from decoy_engine.transforms.date_shift import (
    DEFAULT_MAX_DAYS,
    DEFAULT_MIN_DAYS,
    WINDOW_BOUND_NAMES,
    WINDOW_OPTION_NAMES,
)
from decoy_engine.transforms.option_lists._bounds import bounds_problem

__all__ = ["COMPUTED_ROWS", "DERIVED_BOUNDS_KEYS"]

_TEXT = (OptionType.TEXT,)
_WHOLE = (OptionType.WHOLE_NUMBER,)
_NUMBER = (OptionType.WHOLE_NUMBER, OptionType.NUMBER)
_LIST = (OptionType.LIST,)
_BOOLEAN = (OptionType.BOOLEAN,)

# `jitter_days` stands in place of both bounds.
_BOUNDS = tuple(map(str, WINDOW_BOUND_NAMES))
_JITTER = str(WINDOW_OPTION_NAMES[-1])

_WIDTH_RULE = "decoy_engine.contracts.bucketize_width:resolve_bucketize_width"
_CAP_RULE = "decoy_engine.plan._checks_top_code:check_top_code_config"
_SHIFT_RULE = "decoy_engine.transforms.date_shift:shift_window_problem"
_WINDOW_RULE = "decoy_engine.transforms.date_shift:window_days_problem"
_FORMAT_RULE = "decoy_engine.transforms.dates._format_rule:date_format_problem"
_PRESERVE_RULE = "decoy_engine.transforms.date_preserve:preserve_config_problem"
_SERIES_RULE = "decoy_engine.plan._checks_grouped_series:check_grouped_series_refs"

_COLUMN = SafeText.const("text that names a column of the table")

# The `step` settings of `grouped_series` when a column leaves them out.
DEFAULT_STEP = 1
DEFAULT_MAX_STEP = 10


def _format_problem(cfg: Mapping[str, Any]) -> str | None:
    known = str(cfg.get("format")).lower() in BUCKETIZE_FORMATS
    return None if known else reasons.plan.STRATEGY_OPTION_VALUE_INVALID


def _engine_setting_problem(cfg: Mapping[str, Any]) -> str | None:
    written = cfg.get("declared_integer_output")
    return reasons.plan.STRATEGY_OPTION_VALUE_INVALID if written else None


def _same_column_problem(cfg: Mapping[str, Any]) -> str | None:
    if cfg.get("group_by") == cfg.get("order_by"):
        return reasons.plan.GROUPED_SERIES_GROUP_BY_EQUALS_ORDER_BY
    return None


def _step_problem(cfg: Mapping[str, Any]) -> str | None:
    step, max_step = cfg.get("step", DEFAULT_STEP), cfg.get("max_step", DEFAULT_MAX_STEP)
    if type(step) is int and type(max_step) is int and step > max_step:
        return reasons.plan.GROUPED_SERIES_STEP_OUT_OF_RANGE
    return None


def _no_expression(cfg: Mapping[str, Any]) -> bool:
    """`0` is an expression; every other empty or false value is none."""
    expression = cfg.get("expression")
    return not expression and type(expression) not in (int, float)


def _odd_problem(cfg: Mapping[str, Any]) -> str | None:
    return reasons.plan.GROUP_KEY_LENGTH_ODD if cfg["length"] % 2 else None


# The `bounds` option of `derived` is a mapping of its own. A bound may be the text of a number, so
# that it stays exact.
DERIVED_BOUNDS_KEYS: OptionRow = option_row(
    SafeText.const("The bounds option of the derived strategy"),
    *(
        OptionSpec(
            name,
            (*_NUMBER, OptionType.TEXT),
            null=NullMeans.NOT_SET,
            owner="decoy_engine.internal.exact_values:parse_bound",
        )
        for name in (SafeText.const("min"), SafeText.const("max"))
    ),
)

_BUCKETIZE = option_row(
    SafeText.const("bucketize"),
    # Required, unless `preset` is set, which wins.
    OptionSpec(
        SafeText.const("width"),
        _NUMBER,
        null=NullMeans.NOT_SET,
        owner=_WIDTH_RULE,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("preset"),
        _TEXT,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.contracts.bucketize_width:BUCKETIZE_PRESETS",
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("format"),
        _TEXT,
        default="lower",
        null=NullMeans.NOT_SET,
        valid=SafeText.literal_template(
            "one of {formats}, in any letter case",
            texts={"formats": joined_names(BUCKETIZE_FORMAT_NAMES)},
        ),
        rule=_format_problem,
        checked=Checked.ROW,
    ),
    # The engine sets it from the column's `logical_type`; it is not for a config.
    OptionSpec(
        SafeText.const("declared_integer_output"),
        _BOOLEAN,
        default=False,
        null=NullMeans.NOT_SET,
        valid=SafeText.const("left out. The engine sets it from the logical_type of the column"),
        rule=_engine_setting_problem,
        checked=Checked.ROW,
    ),
)
_CAP_ROW = option_row(
    SafeText.const("top_code"),
    # It wins over `cap`.
    OptionSpec(
        SafeText.const("preset"),
        _TEXT,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.plan._checks_top_code:KNOWN_PRESETS",
        checked=Checked.OWNER,
    ),
    OptionSpec(SafeText.const("cap"), _NUMBER, owner=_CAP_RULE, checked=Checked.OWNER),
    OptionSpec(SafeText.const("over_label"), _TEXT, owner=_CAP_RULE, checked=Checked.OWNER),
    OptionSpec(SafeText.const("floor"), _NUMBER, owner=_CAP_RULE, checked=Checked.OWNER),
    OptionSpec(
        SafeText.const("under_label"),
        _TEXT,
        null=NullMeans.NOT_SET,
        null_refused_beside=("floor",),
        owner=_CAP_RULE,
        checked=Checked.OWNER,
    ),
)
_CATEGORICAL = option_row(
    SafeText.const("categorical"),
    OptionSpec(
        SafeText.const("categories"),
        _LIST,
        required=True,
        owner="decoy_engine.contracts.value_keyed:category_label_kind",
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("weights"),
        _LIST,
        null=NullMeans.NOT_SET,
        valid=SafeText.const(
            "a list with one number for each category. The numbers are finite and not negative, their "
            "sum is finite and above 0. A positive weight so small that it gets no slot of the draw, "
            "below about one millionth of the total, is refused"
        ),
        rule=weights_problem,
        checked=Checked.ROW,
    ),
    # A mask refuses `true`.
    OptionSpec(
        SafeText.const("from_profile"),
        _BOOLEAN,
        default=False,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.plan._checks_categorical:check_categorical_categories",
        checked=Checked.OWNER,
    ),
)


def _preserve_values() -> OptionSpec:
    return OptionSpec(
        SafeText.const("preserve_values"),
        _LIST,
        null=NullMeans.NOT_SET,
        owner=_PRESERVE_RULE,
        checked=Checked.OWNER,
    )


def _date_format() -> OptionSpec:
    # Required for text; a typed date does not use it.
    return OptionSpec(
        SafeText.const("date_format"),
        _TEXT,
        null=NullMeans.NOT_SET,
        owner=_FORMAT_RULE,
        checked=Checked.OWNER,
    )


_DATE_SHIFT = option_row(
    SafeText.const("date_shift"),
    *(
        OptionSpec(
            name,
            _WHOLE,
            default=default,
            null=null,
            excludes=excludes,
            owner=_SHIFT_RULE,
            checked=Checked.OWNER,
        )
        for name, default, null, excludes in zip(
            WINDOW_OPTION_NAMES,
            (DEFAULT_MIN_DAYS, DEFAULT_MAX_DAYS, None),
            (NullMeans.REFUSED, NullMeans.REFUSED, NullMeans.NOT_SET),
            ((_JITTER,), (_JITTER,), _BOUNDS),
            strict=True,
        )
    ),
    _date_format(),
    _preserve_values(),
    OptionSpec(
        SafeText.const("group_by"),
        _TEXT,
        null=NullMeans.NOT_SET,
        empty_means_unset=True,
        valid=_COLUMN,
        names_column=True,
        owner="decoy_engine.plan._checks_date_shift:check_date_shift_group_by_refs",
        checked=Checked.ROW,
        reason=reasons.plan.DATE_SHIFT_MISSING_GROUP_BY_REF,
    ),
)
_BUCKET_PERTURB = option_row(
    SafeText.const("bucket_perturb"),
    OptionSpec(
        SafeText.const("bucket"),
        _TEXT,
        default=DEFAULT_BUCKET,
        choices=BUCKET_NAMES,
        checked=Checked.ROW,
    ),
    _date_format(),
    _preserve_values(),
)
_FORMULA = option_row(
    SafeText.const("formula"),
    OptionSpec(
        SafeText.const("formula"),
        _TEXT,
        required=True,
        owner="decoy_engine.plan.checks._formula_types:check_mask_formulas",
        checked=Checked.OWNER,
    ),
)
_DERIVED = option_row(
    SafeText.const("derived"),
    OptionSpec(
        SafeText.const("expression"),
        (OptionType.TEXT, *_NUMBER),
        required=True,
        valid=SafeText.const("the text of an expression, or a number"),
        owner="decoy_engine.expressions:compile_expr",
        checked=Checked.ROW,
        is_missing=_no_expression,
        missing=reasons.plan.DERIVED_EXPRESSION_MISSING,
    ),
    OptionSpec(
        SafeText.const("bounds"),
        (OptionType.MAPPING,),
        null=NullMeans.NOT_SET,
        valid=SafeText.const(
            "a mapping of min and max. Each one is a number, the text of a number or null, and min "
            "is not above max"
        ),
        rule=bounds_problem,
        checked=Checked.ROW,
        reason=reasons.plan.DERIVED_BOUNDS_INVALID,
    ),
    OptionSpec(
        SafeText.const("null_propagation"),
        _TEXT,
        default="explicit_null",
        owner="decoy_engine.transforms.derived:DerivedConfig",
    ),
)
_DERIVED_AGGREGATE = option_row(
    SafeText.const("derived_aggregate"),
    OptionSpec(
        SafeText.const("column"),
        _TEXT,
        required=True,
        valid=_COLUMN,
        names_column=True,
        owner="decoy_engine.plan._checks_derived_aggregate:check_derived_aggregate_refs",
        checked=Checked.ROW,
        is_missing=falsy("column"),
        missing=reasons.plan.DERIVED_AGGREGATE_COLUMN_MISSING,
        reason=reasons.plan.DERIVED_AGGREGATE_MISSING_COLUMN_REF,
    ),
    OptionSpec(
        SafeText.const("op"),
        _TEXT,
        required=True,
        owner="decoy_engine.transforms.derived_aggregate:AGGREGATE_OPS",
    ),
)
_GROUPED_SERIES = option_row(
    SafeText.const("grouped_series"),
    OptionSpec(
        SafeText.const("generator"),
        _TEXT,
        default="cumcount",
        owner="decoy_engine.transforms.grouped_series:GROUPED_SERIES_GENERATORS",
    ),
    OptionSpec(
        SafeText.const("group_by"),
        _TEXT,
        required=True,
        valid=_COLUMN,
        names_column=True,
        owner=_SERIES_RULE,
        checked=Checked.ROW,
        is_missing=falsy("group_by"),
        missing=reasons.plan.GROUPED_SERIES_GROUP_BY_MISSING,
        reason=reasons.plan.GROUPED_SERIES_MISSING_GROUP_BY_REF,
    ),
    OptionSpec(
        SafeText.const("order_by"),
        _TEXT,
        required=True,
        valid=SafeText.const("text that names another column of the table than group_by"),
        rule=_same_column_problem,
        names_column=True,
        owner=_SERIES_RULE,
        checked=Checked.ROW,
        is_missing=falsy("order_by"),
        missing=reasons.plan.GROUPED_SERIES_ORDER_BY_MISSING,
        reason=reasons.plan.GROUPED_SERIES_MISSING_ORDER_BY_REF,
    ),
    # 0 for `cumcount`, 1 for `monotone_walk`.
    OptionSpec(
        SafeText.const("start"),
        _WHOLE,
        valid=SafeText.const("a whole number"),
        checked=Checked.ROW,
    ),
    OptionSpec(
        SafeText.const("step"),
        _WHOLE,
        default=DEFAULT_STEP,
        minimum=0,
        valid=SafeText.const("a whole number from 0 to max_step"),
        rule=_step_problem,
        checked=Checked.ROW,
        range_reason=reasons.plan.GROUPED_SERIES_STEP_OUT_OF_RANGE,
    ),
    OptionSpec(
        SafeText.const("max_step"),
        _WHOLE,
        default=DEFAULT_MAX_STEP,
        minimum=0,
        valid=SafeText.const("a whole number, 0 or more and not below step"),
        rule=_step_problem,
        checked=Checked.ROW,
        range_reason=reasons.plan.GROUPED_SERIES_STEP_OUT_OF_RANGE,
    ),
)
_WINDOWED_DATE = option_row(
    SafeText.const("windowed_date"),
    OptionSpec(
        SafeText.const("anchor"),
        _TEXT,
        required=True,
        valid=_COLUMN,
        names_column=True,
        owner="decoy_engine.plan._checks_windowed_date:check_windowed_date_refs",
        checked=Checked.ROW,
        is_missing=falsy("anchor"),
        missing=reasons.plan.WINDOWED_DATE_ANCHOR_MISSING,
        reason=reasons.plan.WINDOWED_DATE_MISSING_ANCHOR_REF,
    ),
    OptionSpec(WINDOW_BOUND_NAMES[0], _WHOLE, default=0, owner=_WINDOW_RULE, checked=Checked.OWNER),
    OptionSpec(WINDOW_BOUND_NAMES[1], _WHOLE, required=True, owner=_WINDOW_RULE),
    OptionSpec(
        SafeText.const("distribution"),
        _TEXT,
        default="uniform",
        owner="decoy_engine.transforms.windowed_date:WINDOWED_DATE_DISTRIBUTIONS",
        checked=Checked.OWNER,
    ),
    _preserve_values(),
)
_GROUP_KEY = option_row(
    SafeText.const("group_key"),
    OptionSpec(
        SafeText.const("group_by"),
        _TEXT,
        required=True,
        valid=_COLUMN,
        names_column=True,
        owner="decoy_engine.plan._checks_group_key:check_group_key_refs",
        checked=Checked.ROW,
        is_missing=falsy("group_by"),
        missing=reasons.plan.GROUP_KEY_GROUP_BY_MISSING,
        reason=reasons.plan.GROUP_KEY_MISSING_GROUP_BY_REF,
    ),
    OptionSpec(
        SafeText.const("length"),
        _WHOLE,
        default=16,
        minimum=8,
        maximum=64,
        valid=SafeText.const("an even whole number from 8 to 64"),
        rule=_odd_problem,
        checked=Checked.ROW,
        range_reason=reasons.plan.GROUP_KEY_LENGTH_OUT_OF_RANGE,
    ),
    OptionSpec(
        SafeText.const("prefix"),
        _TEXT,
        default="",
        valid=SafeText.const("text"),
        checked=Checked.ROW,
    ),
)

COMPUTED_ROWS: tuple[OptionRow, ...] = (
    _BUCKETIZE,
    _CAP_ROW,
    _CATEGORICAL,
    _DATE_SHIFT,
    _BUCKET_PERTURB,
    _FORMULA,
    _DERIVED,
    _DERIVED_AGGREGATE,
    _GROUPED_SERIES,
    _WINDOWED_DATE,
    _GROUP_KEY,
)
