"""The options of the strategies that hide, replace or tokenize a value."""

from __future__ import annotations

from decoy_engine import reasons
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.keep_part.email_keep import KEEP_CHOICES
from decoy_engine.contracts.keep_part.ip_keep import KEEP_V4_MAX, KEEP_V6_MAX
from decoy_engine.contracts.label_text import KEEP_SIDE_NAMES
from decoy_engine.contracts.letter_case import LETTER_CASES
from decoy_engine.contracts.option_row import (
    Checked,
    NullMeans,
    OptionRow,
    OptionSpec,
    OptionType,
    option_row,
)
from decoy_engine.transforms._codeset_config_checks import (
    CHAPTER_PRESERVE_OPTION,
    CORPUS_MODE_NAMES,
    CORPUS_NAME_OPTION,
    CORPUS_SOURCE_OPTION,
)
from decoy_engine.transforms._fpe_checksum import KEEP_BIN_NAME
from decoy_engine.transforms.date_shift import WINDOW_BOUND_NAMES
from decoy_engine.transforms.fpe_options import (
    fpe_charset_problem,
    fpe_checksum_problem,
    validate_luhn_problem,
)
from decoy_engine.transforms.geo_options import GEO_GENERALIZE_OPTIONS
from decoy_engine.transforms.joint_mask import (
    JOINT_MASK_KEY_BY_OPTION,
    JOINT_MASK_REFERENCE_OPTION,
    joint_mask_columns_missing,
)

__all__ = ["IDENTITY_ROWS", "NER_OPTION_KEYS"]

_BOOLEAN = (OptionType.BOOLEAN,)
_TEXT = (OptionType.TEXT,)
_WHOLE = (OptionType.WHOLE_NUMBER,)
_LIST = (OptionType.LIST,)
_MAPPING = (OptionType.MAPPING,)

_REDACT_RULE = "decoy_engine.transforms.text_options:text_redact_option_finding"
_TEXT_MASK_RULE = "decoy_engine.transforms.text_options:text_mask_option_finding"
_TEXT_MASK_STRATEGIES = "decoy_engine.plan.checks._text_mask_strategy:check_text_mask_strategies"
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

_EMAIL_MASK = option_row(
    SafeText.const("email_mask"),
    OptionSpec(
        SafeText.const("keep"),
        _TEXT,
        required=True,
        choices=KEEP_CHOICES,
        owner="decoy_engine.contracts.keep_part.email_keep:keep_problem",
        checked=Checked.OWNER,
    ),
)
_IP_PREFIX = option_row(
    SafeText.const("ip_prefix"),
    *(
        OptionSpec(
            name,
            _WHOLE,
            required=True,
            minimum=0,
            maximum=highest,
            owner="decoy_engine.contracts.keep_part.ip_keep:keep_problem",
            checked=Checked.OWNER,
        )
        for name, highest in (
            (SafeText.const("keep_bits_v4"), KEEP_V4_MAX),
            (SafeText.const("keep_bits_v6"), KEEP_V6_MAX),
        )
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
    OptionSpec(
        SafeText.const("length"),
        _WHOLE,
        required=True,
        minimum=1,
        valid=SafeText.const("a whole number of 1 or more"),
        checked=Checked.ROW,
        reason=reasons.plan.TRUNCATE_LENGTH_INVALID,
    ),
    OptionSpec(
        SafeText.const("keep"),
        _TEXT,
        default="head",
        null=NullMeans.NOT_SET,
        choices=KEEP_SIDE_NAMES,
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
    OptionSpec(
        SafeText.const("truncate"),
        _WHOLE,
        null=NullMeans.NOT_SET,
        minimum=1,
        valid=SafeText.const("a whole number of 1 or more"),
        checked=Checked.ROW,
    ),
)
_FPE = option_row(
    SafeText.const("fpe"),
    # A name of a set, else the literal alphabet.
    OptionSpec(
        SafeText.const("charset"),
        _TEXT,
        default="digits",
        valid=SafeText.const(
            "text: digits, alpha, ALPHA, alphanum, ALPHANUM, or 2 or more different characters of "
            "printable ASCII. It covers the characters that the checksum needs"
        ),
        rule=fpe_charset_problem,
        checked=Checked.ROW,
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
        valid=SafeText.const(
            "true or false. Without a checksum, true needs a charset of digits only"
        ),
        rule=validate_luhn_problem,
        checked=Checked.ROW,
    ),
    OptionSpec(
        SafeText.const("checksum"),
        _TEXT,
        null=NullMeans.NOT_SET,
        valid=SafeText.const("one of luhn, npi, vin, isbn13, ean13, gtin"),
        rule=fpe_checksum_problem,
        checked=Checked.ROW,
    ),
    OptionSpec(
        SafeText.const("fpe_join_group"),
        _TEXT,
        null=NullMeans.NOT_SET,
        valid=SafeText.const("text that two or more fpe columns share"),
        owner="decoy_engine.plan._checks_fpe_join:check_fpe_join_groups",
        checked=Checked.ROW,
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
    OptionSpec(
        SafeText.const("token"),
        _TEXT,
        default="[REDACTED]",
        valid=SafeText.const("text"),
        checked=Checked.ROW,
    ),
    OptionSpec(
        SafeText.const("detectors"),
        _LIST,
        null=NullMeans.NOT_SET,
        owner=_TEXT_MASK_STRATEGIES,
        checked=Checked.OWNER,
    ),
    OptionSpec(
        SafeText.const("per_detector_strategy"),
        _MAPPING,
        null=NullMeans.NOT_SET,
        owner=_TEXT_MASK_STRATEGIES,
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
        is_missing=joint_mask_columns_missing,
        missing=reasons.plan.JOINT_MASK_COLUMNS_MISSING,
    ),
    JOINT_MASK_REFERENCE_OPTION,
    JOINT_MASK_KEY_BY_OPTION,
    OptionSpec(SafeText.const("mode"), _TEXT, default="mask", choices=("mask", "gen")),
)
_GEO_GENERALIZE = option_row(SafeText.const("geo_generalize"), *GEO_GENERALIZE_OPTIONS)
_CORPUS_ROW = option_row(
    SafeText.const("code_set"),
    CORPUS_NAME_OPTION,
    CHAPTER_PRESERVE_OPTION,
    CORPUS_SOURCE_OPTION,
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
    OptionSpec(
        SafeText.const("letter_case"),
        _TEXT,
        choices=LETTER_CASES,
        owner="decoy_engine.plan.checks._letter_case:check_letter_case",
        checked=Checked.OWNER,
    ),
)

IDENTITY_ROWS: tuple[OptionRow, ...] = (
    _EMAIL_MASK,
    _IP_PREFIX,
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
