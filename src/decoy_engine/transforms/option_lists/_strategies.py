"""The options each mask strategy reads from its `provider_config`.

Plan compile refuses any other key (`plan/checks/_option_keys.py`). A strategy that starts to read a
new option gets it here first: `tests/sentry/test_strategy_option_readers.py` fails when engine code
reads a name that is not in its row, or when a name here has no reader. The names that one module
owns (the `date_shift` window, `keep_bin`) come from that module.
"""

from __future__ import annotations

from collections.abc import Mapping

from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import OptionRow, option_row, option_table
from decoy_engine.transforms._fpe_checksum import KEEP_BIN_NAME
from decoy_engine.transforms.date_shift import WINDOW_BOUND_NAMES, WINDOW_OPTION_NAMES

__all__ = ["DERIVED_BOUNDS_KEYS", "NER_OPTION_KEYS", "STRATEGY_OPTION_KEYS"]

# The options of each mask strategy.
STRATEGY_OPTION_KEYS: Mapping[str, OptionRow] = option_table(
    option_row(SafeText.const("passthrough")),
    option_row(SafeText.const("shuffle")),
    option_row(SafeText.const("tokenize")),
    option_row(SafeText.const("email_mask"), SafeText.const("keep")),
    option_row(
        SafeText.const("ip_prefix"), SafeText.const("keep_bits_v4"), SafeText.const("keep_bits_v6")
    ),
    option_row(SafeText.const("redact"), SafeText.const("redact_with")),
    option_row(
        SafeText.const("truncate"),
        SafeText.const("length"),
        SafeText.const("keep"),
        SafeText.const("from_end"),
        SafeText.const("mask_char"),
    ),
    option_row(SafeText.const("hash"), SafeText.const("truncate")),
    option_row(
        SafeText.const("bucketize"),
        SafeText.const("width"),
        SafeText.const("preset"),
        SafeText.const("format"),
        SafeText.const("declared_integer_output"),
    ),
    option_row(
        SafeText.const("top_code"),
        SafeText.const("preset"),
        SafeText.const("cap"),
        SafeText.const("over_label"),
        SafeText.const("floor"),
        SafeText.const("under_label"),
    ),
    option_row(
        SafeText.const("categorical"),
        SafeText.const("categories"),
        SafeText.const("weights"),
        SafeText.const("from_profile"),
    ),
    option_row(
        SafeText.const("date_shift"),
        *WINDOW_OPTION_NAMES,
        SafeText.const("date_format"),
        SafeText.const("preserve_values"),
        SafeText.const("group_by"),
    ),
    option_row(
        SafeText.const("bucket_perturb"),
        SafeText.const("bucket"),
        SafeText.const("date_format"),
        SafeText.const("preserve_values"),
    ),
    option_row(SafeText.const("formula"), SafeText.const("formula")),
    option_row(
        SafeText.const("fpe"),
        SafeText.const("charset"),
        SafeText.const("preserve_separators"),
        SafeText.const("validate_luhn"),
        SafeText.const("checksum"),
        SafeText.const("fpe_join_group"),
        KEEP_BIN_NAME,
    ),
    option_row(
        SafeText.const("text_redact"),
        SafeText.const("token"),
        SafeText.const("label_token"),
        SafeText.const("detectors"),
        SafeText.const("ner"),
    ),
    option_row(
        SafeText.const("text_mask"),
        SafeText.const("token"),
        SafeText.const("detectors"),
        SafeText.const("per_detector_strategy"),
        SafeText.const("unmatched_span_policy"),
        SafeText.const("sub_floor_span"),
        *WINDOW_BOUND_NAMES,
        SafeText.const("ner"),
    ),
    option_row(
        SafeText.const("nested"),
        SafeText.const("target"),
        SafeText.const("strategy"),
        SafeText.const("strategy_config"),
        SafeText.const("namespace"),
        SafeText.const("rules"),
        SafeText.const("pool_size"),
    ),
    # A foreign key child takes its values from the parent key.
    option_row(SafeText.const("from_parent")),
    option_row(
        SafeText.const("joint_mask"),
        SafeText.const("columns"),
        SafeText.const("reference"),
        SafeText.const("key_by"),
        SafeText.const("mode"),
    ),
    option_row(
        SafeText.const("geo_generalize"),
        SafeText.const("type"),
        SafeText.const("cascade"),
        SafeText.const("k_threshold"),
    ),
    option_row(
        SafeText.const("code_set"),
        SafeText.const("code_set"),
        SafeText.const("chapter_preserve"),
        SafeText.const("corpus_source"),
        SafeText.const("corpus_source_version"),
        SafeText.const("mode"),
    ),
    option_row(
        SafeText.const("derived"),
        SafeText.const("expression"),
        SafeText.const("bounds"),
        SafeText.const("null_propagation"),
    ),
    option_row(SafeText.const("derived_aggregate"), SafeText.const("column"), SafeText.const("op")),
    option_row(
        SafeText.const("grouped_series"),
        SafeText.const("generator"),
        SafeText.const("group_by"),
        SafeText.const("order_by"),
        SafeText.const("start"),
        SafeText.const("step"),
        SafeText.const("max_step"),
    ),
    option_row(
        SafeText.const("windowed_date"),
        SafeText.const("anchor"),
        *WINDOW_BOUND_NAMES,
        SafeText.const("distribution"),
        SafeText.const("preserve_values"),
    ),
    option_row(
        SafeText.const("group_key"),
        SafeText.const("group_by"),
        SafeText.const("length"),
        SafeText.const("prefix"),
    ),
    # The pool settings; the provider's own options are in `PROVIDER_OPTION_KEYS`.
    option_row(
        SafeText.const("faker"),
        SafeText.const("pool_size"),
        SafeText.const("locale"),
        SafeText.const("letter_case"),
    ),
)

# The `ner` option of `text_redact` and `text_mask` is a mapping of its own. `transforms.text_options`
# checks its keys and values.
NER_OPTION_KEYS = option_row(
    SafeText.const("The ner option"), SafeText.const("model"), SafeText.const("entities")
)

# The `bounds` option of `derived` is a mapping of its own.
DERIVED_BOUNDS_KEYS = option_row(
    SafeText.const("The bounds option of the derived strategy"),
    SafeText.const("min"),
    SafeText.const("max"),
)
