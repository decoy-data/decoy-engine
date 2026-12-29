"""Whether a column's own rule can leave a source value in the output.

`MASKS_EVERY_VALUE` and `MAY_KEEP_A_VALUE` classify the strategies for the relationship checks.
`removes_kind` answers the narrower question of the check before a run: does the rule take every
detected value of one kind out? Yes for a strategy that replaces each value by a keyed or random
new one; a chance hit does not count. A strategy that computes its output from the value, so that
it can stay readable, passes only by a short option rule: the detector list of `text_redact` and
`text_mask`, a `truncate` shorter than every value of the kind, a `geo_generalize` cascade with no
full level. `email_mask` and `ip_prefix` keep a part of the cell, so each passes only for the
kind it masks. `fpe` needs a charset that holds the kind's characters, since others stay as they are.
Everything else is named, for the user to confirm.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from decoy_engine.detection._value_lengths import MIN_VALUE_LENGTHS
from decoy_engine.detection.detectors import SPAN_DETECTOR_IDS
from decoy_engine.plan.column_access._declarations import provider_is_composite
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
        "email_mask",
        "faker",
        "fpe",
        "group_key",
        "grouped_series",
        "hash",
        "ip_prefix",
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
# The strategy keeps a part of the cell (an email's domain, an address's network), so it answers
# for the one kind it masks.
_MASKS_ONE_KIND = {"email_mask": "email", "ip_prefix": "ipv4"}
# Of `MASKS_EVERY_VALUE`, the strategies whose new value cannot equal the input even by chance. The
# others draw or compute from a space that can hold the input.
_NEVER_BY_CHANCE = frozenset({"hash", "redact", "tokenize"})
# Kinds written with digits and separators only.
_DIGIT_KINDS = frozenset(
    {"cvv", "eu_date", "fax_number", "ipv4", "iso_date", "npi", "pan", "ssn", "us_date"}
    | {"us_phone", "us_zip"}
)
_DIGITS = frozenset("0123456789")
_LETTERS_AND_DIGITS = _DIGITS | frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


class MustChange(NamedTuple):
    """A rule under which a detected cell equal to its source means the rule did not run.
    `spans` names the span detectors the rule itself matches with; None: any detected cell."""

    spans: tuple[str, ...] | None = None


def must_change(entry: Mapping[str, Any], registry: Any) -> MustChange | None:
    """Whether the rule of `entry` can return a detected cell unchanged by right: None if it
    can. A span rule cannot where its own listed detectors match, and may anywhere else."""
    if provider_is_composite(entry.get("provider"), registry):
        return None
    strategy = entry.get("strategy")
    if strategy in _NEVER_BY_CHANCE:
        return MustChange()
    if strategy != "text_redact":
        return None
    options = entry.get("provider_config")
    options = options if isinstance(options, Mapping) else {}
    listed = tuple(d for d in SPAN_DETECTOR_IDS if _spans_cover(options, d))
    return MustChange(tuple(sorted(listed)))


def removes_kind(entry: Mapping[str, Any], kind: Kind | None, registry: Any) -> bool:
    """Whether the rule of `entry` leaves no value of `kind` on the rows it runs on. `None` asks
    about every kind at once. `when:` is the caller's to weigh."""
    if provider_is_composite(entry.get("provider"), registry):
        return True
    strategy = str(entry.get("strategy"))
    options = entry.get("provider_config")
    options = options if isinstance(options, Mapping) else {}
    if strategy == "fpe":
        return _rewrites(resolve_fpe_settings(options).charset, kind)
    if strategy == "categorical":
        # `from_profile` draws the replacements from the column's own values.
        return not options.get("from_profile")
    if strategy in _MASKS_ONE_KIND:
        return kind is not None and kind[0] == _MASKS_ONE_KIND[strategy]
    if strategy in MASKS_EVERY_VALUE:
        return True
    if strategy == "truncate":
        return _cuts(options.get("length"), kind)
    if strategy == "text_redact":
        return _removes_span_kind(options, kind)
    if strategy == "text_mask":
        return _text_mask_removes(options, kind)
    if strategy == "geo_generalize":
        # `zip5` hands a common ZIP code back whole; a coordinate level is always a cell.
        cascade = options.get("cascade") or ()
        return options.get("type") in ("zip", "lat_lng") and "zip5" not in cascade
    if strategy == "joint_mask":
        return entry.get("name") in (options.get("columns") or ())
    return False


def _rewrites(charset: str, kind: Kind | None) -> bool:
    """Whether fpe over `charset` leaves no character of the kind as it is."""
    needed = _DIGITS if kind is not None and kind[0] in _DIGIT_KINDS else _LETTERS_AND_DIGITS
    return needed <= set(charset)


def _cuts(length: Any, kind: Kind | None) -> bool:
    """Whether keeping `length` characters drops a part of every value of the kind."""
    shortest = None if kind is None else MIN_VALUE_LENGTHS.get(kind[0])
    return shortest is not None and isinstance(length, int) and length < shortest


def _removes_span_kind(options: Mapping[str, Any], kind: Kind | None) -> bool:
    """A span rule replaces what its own regex detectors match. A model finding can be in text
    no regex matches, so only a regex kind the rule lists (or all of them) is covered."""
    if kind is None or kind[1] != "regex" or kind[0] not in SPAN_DETECTOR_IDS:
        return False
    return _spans_cover(options, kind[0])


def _spans_cover(options: Mapping[str, Any], detector_id: str) -> bool:
    """Whether a span rule runs `detector_id`. An empty or null list means every detector, as in
    the handlers. A tuple, so that a bare string (which the plan check refuses) never matches as
    a substring."""
    listed = options.get("detectors")
    return not listed or detector_id in tuple(listed)


def _text_mask_removes(options: Mapping[str, Any], kind: Kind | None) -> bool:
    overrides = options.get("per_detector_strategy") or {}
    # A passed-through span of any detector can hold the value.
    if "passthrough" in overrides.values():
        return False
    # By default the text no detector matched is replaced too, so every kind goes.
    return options.get("unmatched_span_policy", "redact") != "passthrough" or _removes_span_kind(
        options, kind
    )
