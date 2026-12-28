"""Whether a column's own rule can leave a source value in the output.

`MASKS_EVERY_VALUE` and `MAY_KEEP_A_VALUE` classify the strategies for the relationship checks.
`removes_kind` answers the narrower question of the check before a run: does the rule take every
detected value of one kind out of every cell it runs on? Only what the config proves counts, so
an unknown strategy, a model finding under a span rule and a partly targeted document are no. A
rule that keeps a part on purpose counts only when a part is all it can keep: `truncate` shorter
than the shortest value of the kind, `bucketize` with a width above 1.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine.contracts.bucketize_width import resolve_bucketize_width
from decoy_engine.detection._value_lengths import MIN_VALUE_LENGTHS
from decoy_engine.detection.detectors import SPAN_DETECTOR_IDS
from decoy_engine.plan.column_access._declarations import column_access, provider_is_composite
from decoy_engine.transforms.fpe_options import resolve_fpe_settings

# A detector id and its source (`regex`, `classifier` or `ner`).
Kind = tuple[str, str]

# By its documented rule, the strategy never writes a non-null cell as it read it.
MASKS_EVERY_VALUE = frozenset(
    {
        "bucket_perturb",
        "categorical",
        "code_set",
        "date_shift",
        "faker",
        "fpe",
        "group_key",
        "grouped_series",
        "hash",
        "redact",
        "tokenize",
        "windowed_date",
    }
)
# The strategy can return a source value: a short text under `truncate`, another row's key under
# `shuffle`, text no detector matched. A strategy in neither set is treated the same way.
MAY_KEEP_A_VALUE = frozenset(
    {
        "bucketize",
        "derived",
        "derived_aggregate",
        "formula",
        "geo_generalize",
        "joint_mask",
        "nested",
        "shuffle",
        "text_mask",
        "text_redact",
        "top_code",
        "truncate",
    }
)
# Kinds whose values are digits and separators, so an fpe over digits rewrites them.
_DIGIT_KINDS = frozenset(
    {"cvv", "eu_date", "fax_number", "iso_date", "npi", "pan", "ssn", "us_date"}
    | {"us_phone", "us_zip"}
)
_DIGITS = frozenset("0123456789")
_LETTERS_AND_DIGITS = _DIGITS | frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def removes_kind(entry: Mapping[str, Any], kind: Kind | None, registry: Any) -> bool:
    """Whether the rule of `entry` leaves no value of `kind` on the rows it runs on. `None` asks
    about every kind at once. `when:` is the caller's to weigh."""
    if provider_is_composite(entry.get("provider"), registry):
        return True
    strategy = str(entry.get("strategy"))
    options = entry.get("provider_config")
    options = options if isinstance(options, Mapping) else {}
    if strategy == "fpe":
        charset = frozenset(resolve_fpe_settings(options).charset)
        digits_only = kind is not None and kind[0] in _DIGIT_KINDS
        return (_DIGITS if digits_only else _LETTERS_AND_DIGITS) <= charset
    if strategy == "categorical":
        # `from_profile` draws the replacements from the column's own values.
        return not options.get("from_profile")
    if strategy in MASKS_EVERY_VALUE:
        return True
    if strategy == "truncate":
        return _cuts(options.get("length"), kind)
    if strategy == "bucketize":
        # A width of 1 or less gives each whole number, and each day, its own bucket.
        width = resolve_bucketize_width(options)
        return width is not None and width > 1
    if strategy == "geo_generalize":
        # A `zip5` step hands a common ZIP code back whole.
        return options.get("type") != "zip" or "zip5" not in (options.get("cascade") or ())
    if strategy == "joint_mask":
        return entry.get("name") in (options.get("columns") or ())
    if strategy == "derived":
        # An expression that reads no column cannot copy a value.
        return not column_access(entry, registry).reads
    if strategy == "derived_aggregate":
        return options.get("op") == "count"
    if strategy == "text_redact":
        return _spans_cover(options, kind)
    if strategy == "text_mask":
        return _text_mask_removes(options, kind)
    return False


def _cuts(length: Any, kind: Kind | None) -> bool:
    """Whether keeping `length` characters drops a part of every value of the kind."""
    shortest = None if kind is None else MIN_VALUE_LENGTHS.get(kind[0])
    return shortest is not None and isinstance(length, int) and length < shortest


def _spans_cover(options: Mapping[str, Any], kind: Kind | None) -> bool:
    """A span rule replaces what its own regex detectors match. A model finding can be in text
    no regex matches, so only a regex kind the rule lists (or all of them) is covered."""
    if kind is None or kind[1] != "regex" or kind[0] not in SPAN_DETECTOR_IDS:
        return False
    listed = options.get("detectors")
    return not listed or kind[0] in listed


def _text_mask_removes(options: Mapping[str, Any], kind: Kind | None) -> bool:
    overrides = options.get("per_detector_strategy") or {}
    # A passed-through span of any detector can hold the value.
    if "passthrough" in overrides.values():
        return False
    # By default the text no detector matched is replaced too, so every kind goes.
    return options.get("unmatched_span_policy", "redact") != "passthrough" or _spans_cover(
        options, kind
    )
