"""The options of the strategies that coarsen, move or compute a number, a date or a category."""

from __future__ import annotations

from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.category_weights import weights_problem
from decoy_engine.contracts.option_row import (
    Checked,
    NullMeans,
    OptionRow,
    OptionSpec,
    OptionType,
    option_row,
)
from decoy_engine.transforms.bucket_perturb import BUCKET_NAMES, DEFAULT_BUCKET
from decoy_engine.transforms.date_shift import (
    DEFAULT_MAX_DAYS,
    DEFAULT_MIN_DAYS,
    WINDOW_BOUND_NAMES,
    WINDOW_OPTION_NAMES,
)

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
    # Any letter case is read.
    OptionSpec(
        SafeText.const("format"),
        _TEXT,
        default="lower",
        null=NullMeans.NOT_SET,
        owner="decoy_engine.contracts.bucketize_width:BUCKETIZE_FORMATS",
    ),
    # The engine sets it from the column's `logical_type`; it is not for a config.
    OptionSpec(
        SafeText.const("declared_integer_output"),
        _BOOLEAN,
        default=False,
        null=NullMeans.NOT_SET,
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
        names_column=True,
        owner="decoy_engine.plan._checks_date_shift:check_date_shift_group_by_refs",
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
        owner="decoy_engine.expressions:compile_expr",
    ),
    OptionSpec(
        SafeText.const("bounds"),
        (OptionType.MAPPING,),
        null=NullMeans.NOT_SET,
        owner="decoy_engine.internal.exact_values:bounds_inverted",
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
        names_column=True,
        owner="decoy_engine.plan._checks_derived_aggregate:check_derived_aggregate_refs",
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
        SafeText.const("group_by"), _TEXT, required=True, names_column=True, owner=_SERIES_RULE
    ),
    OptionSpec(
        SafeText.const("order_by"), _TEXT, required=True, names_column=True, owner=_SERIES_RULE
    ),
    # 0 for `cumcount`, 1 for `monotone_walk`.
    OptionSpec(SafeText.const("start"), _WHOLE),
    OptionSpec(SafeText.const("step"), _WHOLE, default=1, minimum=0),
    OptionSpec(SafeText.const("max_step"), _WHOLE, default=10, minimum=0),
)
_WINDOWED_DATE = option_row(
    SafeText.const("windowed_date"),
    OptionSpec(
        SafeText.const("anchor"),
        _TEXT,
        required=True,
        names_column=True,
        owner="decoy_engine.plan._checks_windowed_date:check_windowed_date_refs",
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
        names_column=True,
        owner="decoy_engine.plan._checks_group_key:check_group_key_refs",
    ),
    # Even numbers only.
    OptionSpec(
        SafeText.const("length"),
        _WHOLE,
        default=16,
        minimum=8,
        maximum=64,
        owner="decoy_engine.transforms.group_key:GroupKeyConfig",
    ),
    OptionSpec(SafeText.const("prefix"), _TEXT, default="", null=NullMeans.OWN_EFFECT),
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
