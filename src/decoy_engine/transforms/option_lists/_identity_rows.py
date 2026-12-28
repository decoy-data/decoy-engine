"""The options of the strategies that hide, replace or tokenize a value."""

from __future__ import annotations

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import (
    Checked,
    NullMeans,
    OptionRow,
    OptionSpec,
    OptionType,
    joined_names,
    option_row,
)
from decoy_engine.reference_tables._registry import JOINT_MASK_TABLE_NAMES
from decoy_engine.transforms._codeset_config_checks import (
    CORPUS_MODE_NAMES,
    code_set_name_problem,
)
from decoy_engine.transforms._codeset_loader import SHIPPED_CORPUS_LABELS
from decoy_engine.transforms._fpe_checksum import KEEP_BIN_NAME
from decoy_engine.transforms.date_shift import WINDOW_BOUND_NAMES
from decoy_engine.transforms.fpe_options import validate_luhn_problem
from decoy_engine.transforms.geo_generalize import (
    GEO_TYPE_NAMES,
    H3_LEVEL_NAMES,
    HIPAA_K_THRESHOLD,
    ZIP_LEVEL_NAMES,
    cascade_problem,
)
from decoy_engine.transforms.joint_mask import joint_mask_reference_problem

__all__ = ["IDENTITY_ROWS", "NER_OPTION_KEYS"]

_BOOLEAN = (OptionType.BOOLEAN,)
_TEXT = (OptionType.TEXT,)
_WHOLE = (OptionType.WHOLE_NUMBER,)
_LIST = (OptionType.LIST,)
_MAPPING = (OptionType.MAPPING,)

_REDACT_RULE = "decoy_engine.transforms.text_options:text_redact_option_finding"
_TEXT_MASK_RULE = "decoy_engine.transforms.text_options:text_mask_option_finding"
_TRUNCATE_RULE = "decoy_engine.plan._checks_truncate:check_truncate_config"
_NESTED_RULE = "decoy_engine.plan.checks._nested_rules:check_nested_rules"

# The `ner` option of `text_redact` and `text_mask` is a mapping of its own.
NER_OPTION_KEYS: OptionRow = option_row(
    SafeText.const("The ner option"),
    OptionSpec(
        SafeText.const("model"),
        _TEXT,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.transforms.text_options:ner_option_finding",
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("entities"),
        _LIST,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.transforms.text_options:NER_ENTITY_IDS",
        checked=Checked.OWNER,
    ),
)

_REDACT = option_row(
    SafeText.const("redact"),
    # Any literal is written as it is; a list too (compatibility contract). A null empties the cell.
    OptionSpec(
        SafeText.const("redact_with"),
        (OptionType.ANY,),
        default="REDACTED",
        null=NullMeans.OWN_EFFECT,
    ),
)
_TRUNCATE = option_row(
    SafeText.const("truncate"),
    OptionSpec(SafeText.const("length"), _WHOLE, required=True, minimum=1, owner=_TRUNCATE_RULE),
    OptionSpec(
        SafeText.const("keep"),
        _TEXT,
        default="head",
        null=NullMeans.NOT_SET,
        choices=("head", "tail"),
        owner=_TRUNCATE_RULE,
    ),
    # `keep` wins over it.
    OptionSpec(
        SafeText.const("from_end"),
        _BOOLEAN,
        default=False,
        null=NullMeans.NOT_SET,
        checked=Checked.ROW,
        weakens=True,
    ),
    OptionSpec(SafeText.const("mask_char"), _TEXT, null=NullMeans.NOT_SET, owner=_TRUNCATE_RULE),
)
# More than 64 keeps the whole digest.
_HASH = option_row(
    SafeText.const("hash"),
    OptionSpec(SafeText.const("truncate"), _WHOLE, null=NullMeans.NOT_SET, minimum=1),
)
_FPE = option_row(
    SafeText.const("fpe"),
    # A name of a set, else the literal alphabet.
    OptionSpec(
        SafeText.const("charset"),
        _TEXT,
        default="digits",
        owner="decoy_engine.plan._checks_fpe:check_fpe_charset_config",
    ),
    OptionSpec(
        SafeText.const("preserve_separators"),
        _BOOLEAN,
        default=True,
        checked=Checked.ROW,
        weakens=True,
    ),
    # `checksum` wins over it.
    OptionSpec(
        SafeText.const("validate_luhn"),
        _BOOLEAN,
        default=False,
        null=NullMeans.NOT_SET,
        valid=SafeText.const("true or false, and true needs a charset of digits only"),
        rule=validate_luhn_problem,
        checked=Checked.ROW,
    ),
    OptionSpec(
        SafeText.const("checksum"),
        _TEXT,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.checksums:classify_fpe_scheme",
    ),
    OptionSpec(
        SafeText.const("fpe_join_group"),
        _TEXT,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.plan._checks_fpe_join:check_fpe_join_groups",
    ),
    OptionSpec(
        KEEP_BIN_NAME,
        _WHOLE,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.transforms._fpe_checksum:keep_bin_problem",
        checked=Checked.OWNER,
    ),
)
_TEXT_REDACT = option_row(
    SafeText.const("text_redact"),
    OptionSpec(
        SafeText.const("token"),
        _TEXT,
        default="[REDACTED]",
        owner=_REDACT_RULE,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("label_token"),
        _BOOLEAN,
        default=False,
        owner=_REDACT_RULE,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("detectors"),
        _LIST,
        null=NullMeans.NOT_SET,
        owner=_REDACT_RULE,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("ner"),
        (OptionType.BOOLEAN, OptionType.MAPPING),
        default=False,
        null=NullMeans.NOT_SET,
        owner=_REDACT_RULE,
        checked=Checked.OWNER,
    ),
)
_TEXT_MASK = option_row(
    SafeText.const("text_mask"),
    OptionSpec(SafeText.const("token"), _TEXT, default="[REDACTED]", null=NullMeans.OWN_EFFECT),
    OptionSpec(
        SafeText.const("detectors"),
        _LIST,
        null=NullMeans.NOT_SET,
        owner=_TEXT_MASK_RULE,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("per_detector_strategy"),
        _MAPPING,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.plan.checks._text_mask_strategy:check_text_mask_strategies",
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("unmatched_span_policy"),
        _TEXT,
        default="redact",
        null=NullMeans.NOT_SET,
        owner="decoy_engine.transforms.text_options:UNMATCHED_SPAN_POLICIES",
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("sub_floor_span"),
        _TEXT,
        null=NullMeans.NOT_SET,
        owner="decoy_engine.transforms.text_options:SUB_FLOOR_SPAN_POLICIES",
        checked=Checked.OWNER,
    ),
    *(
        OptionSpec(
            name,
            _WHOLE,
            owner="decoy_engine.transforms.date_shift:shift_window_problem",
            checked=Checked.OWNER,
        )
        for name in WINDOW_BOUND_NAMES
    ),
    OptionSpec(
        SafeText.const("ner"),
        (OptionType.BOOLEAN, OptionType.MAPPING),
        default=False,
        null=NullMeans.NOT_SET,
        owner=_TEXT_MASK_RULE,
        checked=Checked.OWNER,
    ),
)
_ONE_CHILD = ("target", "strategy", "strategy_config", "namespace")
_NESTED = option_row(
    SafeText.const("nested"),
    # Required, unless the column uses `rules`.
    OptionSpec(
        SafeText.const("target"),
        _TEXT,
        excludes=("rules",),
        owner="decoy_engine.plan.checks._nested_target:check_nested_targets",
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("strategy"),
        _TEXT,
        excludes=("rules",),
        owner="decoy_engine.contracts.strategy_requirements:REQUIREMENTS_BY_STRATEGY",
    ),
    OptionSpec(
        SafeText.const("strategy_config"),
        _MAPPING,
        null=NullMeans.NOT_SET,
        excludes=("rules",),
        owner=_NESTED_RULE,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("namespace"),
        _TEXT,
        excludes=("rules",),
        owner=_NESTED_RULE,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("rules"),
        _LIST,
        excludes=_ONE_CHILD,
        owner=_NESTED_RULE,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("pool_size"),
        _WHOLE,
        null=NullMeans.NOT_SET,
        minimum=1,
        owner="decoy_engine.plan._pool_size:resolve_pool_size",
    ),
)
_JOINT_MASK = option_row(
    SafeText.const("joint_mask"),
    OptionSpec(
        SafeText.const("columns"),
        _LIST,
        required=True,
        valid=SafeText.const("a list of the columns that one row of the reference fills"),
        owner="decoy_engine.transforms.joint_mask:joint_mask_columns_problem",
        missing=reasons.plan.JOINT_MASK_COLUMNS_MISSING,
    ),
    OptionSpec(
        SafeText.const("reference"),
        _TEXT,
        required=True,
        valid=SafeText.literal_template(
            "one of {tables}, or customer: and the path of your own table",
            texts={"tables": joined_names(JOINT_MASK_TABLE_NAMES)},
        ),
        rule=joint_mask_reference_problem,
        checked=Checked.ROW,
        missing=reasons.plan.JOINT_MASK_REFERENCE_MISSING,
    ),
    # The run needs the option in both modes and reads the column in mode `mask` only.
    OptionSpec(
        SafeText.const("key_by"),
        _TEXT,
        required=True,
        valid=SafeText.const("text that names a column of the table"),
        names_column=True,
        any_text_when=("mode", "gen"),
        checked=Checked.ROW,
        missing=reasons.plan.JOINT_MASK_KEY_BY_MISSING,
    ),
    OptionSpec(SafeText.const("mode"), _TEXT, default="mask", choices=("mask", "gen")),
)
_GEO_GENERALIZE = option_row(
    SafeText.const("geo_generalize"),
    OptionSpec(
        SafeText.const("type"),
        _TEXT,
        required=True,
        choices=GEO_TYPE_NAMES,
        checked=Checked.ROW,
        reason=reasons.plan.GEO_GENERALIZE_UNSUPPORTED_TYPE,
    ),
    OptionSpec(
        SafeText.const("cascade"),
        _LIST,
        required=True,
        valid=SafeText.literal_template(
            "a list of levels that ends with suppress. The levels of type zip are {zip}, and those "
            "of type lat_lng are {h3}",
            texts={"zip": joined_names(ZIP_LEVEL_NAMES), "h3": joined_names(H3_LEVEL_NAMES)},
        ),
        rule=cascade_problem,
        checked=Checked.ROW,
        reason=reasons.plan.GEO_GENERALIZE_INVALID_CASCADE,
    ),
    # A group of one row is every row, so the lowest count that hides anything is 2.
    OptionSpec(
        SafeText.const("k_threshold"),
        _WHOLE,
        default=HIPAA_K_THRESHOLD,
        minimum=2,
        valid=SafeText.const("a whole number of 2 or more"),
        checked=Checked.ROW,
        weakens=True,
    ),
)
_CORPUS_ROW = option_row(
    SafeText.const("code_set"),
    OptionSpec(
        SafeText.const("code_set"),
        _TEXT,
        required=True,
        valid=SafeText.literal_template(
            "one of {names}, or a name for your own set when corpus_source is customer: and its path",
            texts={"names": joined_names(SHIPPED_CORPUS_LABELS)},
        ),
        rule=code_set_name_problem,
        checked=Checked.ROW,
        missing=reasons.plan.CODE_SET_NAME_MISSING,
    ),
    OptionSpec(
        SafeText.const("chapter_preserve"),
        _BOOLEAN,
        default=False,
        null=NullMeans.NOT_SET,
        checked=Checked.ROW,
        weakens=True,
    ),
    OptionSpec(
        SafeText.const("corpus_source"),
        _TEXT,
        default="shipped",
        null=NullMeans.NOT_SET,
        owner="decoy_engine.plan.checks._code_set_locator:check_code_set_corpus_locators",
    ),
    OptionSpec(
        SafeText.const("corpus_source_version"),
        (OptionType.TEXT, OptionType.WHOLE_NUMBER),
        null=NullMeans.NOT_SET,
        owner="decoy_engine.transforms._codeset_config_checks:validate_code_set_config",
    ),
    OptionSpec(
        SafeText.const("mode"),
        _TEXT,
        default="mask",
        choices=CORPUS_MODE_NAMES,
        checked=Checked.ROW,
    ),
)
# The pool settings; the provider's own options are in `PROVIDER_OPTION_KEYS`.
_FAKER = option_row(
    SafeText.const("faker"),
    OptionSpec(
        SafeText.const("pool_size"),
        _WHOLE,
        null=NullMeans.NOT_SET,
        minimum=1,
        owner="decoy_engine.plan._pool_size:resolve_pool_size",
    ),
    # An empty text means not set. Which locales a provider has is a question for its adapter.
    OptionSpec(
        SafeText.const("locale"),
        _TEXT,
        null=NullMeans.NOT_SET,
        valid=SafeText.const("a locale that the provider has. Each built-in provider has en_US"),
        owner="decoy_engine.providers_v2:locale_is_served",
        checked=Checked.ROW,
    ),
)

IDENTITY_ROWS: tuple[OptionRow, ...] = (
    _REDACT,
    _TRUNCATE,
    _HASH,
    _FPE,
    _TEXT_REDACT,
    _TEXT_MASK,
    _NESTED,
    _JOINT_MASK,
    _GEO_GENERALIZE,
    _CORPUS_ROW,
    _FAKER,
)
