"""The starter decision for one column: which strategy `decoy scan` writes for it.

A behavior-exact port of the CLI's `_infer_strategy_for_column` at 8fba6af (SCAN-MULTI
S3-engine.1). The per-detector choices live in `recommendations.DETECTOR_DESCRIPTORS`; this
module holds only the decision order and the copy for the two cases no detector decides. It
keeps no detector table (`tests/unit/profiling/test_starter_inference.py` fails one).

The review copy was renamed in the port (the retired product word became "The scan"); the
decisions are ported exactly, with one later rule on top (`values_only_match`). The port keeps two CLI readings as they were, so the starter YAML does not move when the CLI
hands this over. The confident-match filter reads `confidence_bucket` with a `None` default;
the engine's `DetectorMatch` names that field `confidence`, so on a real match only the 0.5
match-rate rule decides. The ambiguity window is 0.1, strict. A fix to either is its own
change with a CHANGELOG line, and the parity fixture moves with it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from decoy_engine.contracts.column_shape import NOT_HASHABLE_SHAPES, ColumnShape
from decoy_engine.contracts.distribution_behavior import distribution_behavior_for
from decoy_engine.contracts.strategy_requirements import (
    SHAPE_REQUIREMENTS_BY_STRATEGY,
    shape_declaration_needed,
)
from decoy_engine.detection._identifier_class import shown_detector_id
from decoy_engine.detection.detectors import hits_name_hint
from decoy_engine.profiling import recommendations
from decoy_engine.profiling.features import tokenize_header

__all__ = [
    "ELIGIBLE_SHAPES",
    "VALUES_ONLY_STRATEGY",
    "StarterDecision",
    "after_model_hits",
    "complete_date_format",
    "confident_matches",
    "detected_date_config",
    "infer_starter_strategy",
    "joined_name",
    "key_named",
    "unreadable_review",
    "values_only_match",
    "values_only_review",
    "without_name_rule",
]

VALUES_ONLY_STRATEGY = "hash"
# A column whose last word is one of these is named as a key.
KEY_WORD = re.compile(r"id|key|uuid|guid")
# The shapes a key is hashed from, by name and in a shared group. `hash` reads text and integers,
# and a 64-character token fits a csv or parquet target. An allowlist, never an exclusion.
ELIGIBLE_SHAPES = frozenset({ColumnShape.TEXT, ColumnShape.INTEGER})
# The behaviour labels of a strategy that makes different values equal or removes them.
_LOSES_VALUES = frozenset({"coarsens", "collapses"})
_VALUES_ONLY_REVIEW = (
    "The scan recognised this column only by its values (as {looked_like}), and its name gives "
    "no hint, so hash is used. It keeps different values apart, where cutting or blanking them "
    "could merge them: the same value in the same namespace gets the same token, which keeps a "
    "join. To join a column with another name, give both the same namespace. To change it, check "
    "what the column holds, then set the strategy you want here, or rename the column to say "
    "what it holds and run decoy init again."
)

# The advice for a match that `shown_detector_id` calls an identifier.
_GENERAL_ID_REVIEW = (
    "The scan detected identifier numbers, such as account or customer numbers, by the column "
    "name. Hash preserves joinability."
)

_AMBIGUITY_WINDOW = 0.1
_CONFIDENT_BUCKETS = ("high", "medium")
_CONFIDENT_RATE = 0.5

# Used when no detector matched, or the column has no clear default.
_FALLBACK_REVIEW = (
    "The scan did not flag this column as a known PII type. redact is the "
    "safe default; replace with passthrough if this column is intentionally "
    "kept verbatim, or pick a more appropriate strategy if your data "
    "carries PII the detectors missed."
)
# Used when several detectors fire on one column with comparable confidence.
_AMBIGUOUS_TEMPLATE = (
    "The scan detected multiple candidate signals ({signals}). The scaffolder "
    "picked {chosen} but the column may need a different strategy; review "
    "before running."
)
_STORED_DECIMAL_TEMPLATE = (
    "The scan detected {kind}, but the column is stored as decimal numbers, and hash and fpe "
    "cannot read those. redact removes the values. To keep a join, store the column as text or "
    "whole numbers and run decoy init again."
)
_STORED_NAIVE_TEMPLATE = (
    "The scan detected {kind}, but the column is stored as timestamps with no time zone, and "
    "hash cannot read those. redact removes the values. To keep a join, store the column as "
    "text and run decoy init again."
)
_INTEGER_KEY_REVIEW = (
    "No PII detector fired, but this column is a likely-unique "
    "integer (possible FK key). Hash preserves joinability; "
    "replace with passthrough if the column should be kept "
    "verbatim, or with faker if a real-shape replacement is "
    "preferred."
)


_NAME_KEY_REVIEW = (
    "The name of this column says it is a key, and no detector decided it. hash keeps equal "
    "values equal, so a join holds when both sides have the same namespace and stored type. "
    "Replace with redact if the column is not a key."
)


# A column named like a key that a detector or a model partly recognised: not hashed by its name.
_WEAK_MATCH_REVIEW = (
    "A detector matched too few values of this column to decide it, so it stays redact. Check "
    "what the column holds before you run."
)
_NO_STARTER_REVIEW = (
    "A model suggested {kind}, a kind that has no starter rule, so this column stays redact. "
    "Check what it holds before you run."
)
_MUST_REMOVE_REVIEW = (
    "A model suggested {kind}, a kind that may not be kept in any form, so this column stays "
    "redact. Check what it holds before you run."
)


def _empty_mapping() -> Mapping[str, Any]:
    # A dataclass default must be hashable on 3.11+; a mappingproxy is not, so build one per instance.
    return MappingProxyType({})


@dataclass(frozen=True)
class StarterDecision:
    """The choice for one column: strategy, provider, starter settings and the review copy.

    `deterministic` is always False today; it is kept because the CLI's `Inference` carried it
    and the emitter writes `deterministic: true` when it is set.

    `detector_id` names the detector whose descriptor chose the strategy, and
    `confidence_bucket` is that match's bucket. Both are empty when no detector decided (the
    fallback and the integer-key rule), so a review can name what it is confirming. `signals`
    holds the detector ids the ambiguous review copy lists, and only then. `values_only` says
    `values_only_match` decided the column: `hash` with its own review. `name_key` says no
    detector matched and the column's name alone made it `hash`. `for_review` says `redact` was
    kept although something was recognised, so the note asks for a look. `stored_decimal` says a
    detector matched whole numbers stored as decimals, so the column is `redact`.
    """

    strategy: str
    provider: str | None = None
    provider_config: Mapping[str, Any] = field(default_factory=_empty_mapping)
    review: str = ""
    deterministic: bool = False
    detector_id: str = ""
    confidence_bucket: str | None = None
    signals: tuple[str, ...] = ()
    values_only: bool = False
    name_key: bool = False
    for_review: bool = False
    stored_decimal: bool = False


_FALLBACK = StarterDecision(strategy="redact", review=_FALLBACK_REVIEW)


def after_model_hits(decision: StarterDecision, model_hits: Sequence[Any]) -> StarterDecision:
    """`decision`, or `redact` where a classifier hit of any band forbids its `hash`: a kind that
    must be removed stops any `hash` no detector decided, a kind with no starter stops the name
    rule."""
    if decision.strategy != VALUES_ONLY_STRATEGY or decision.detector_id:
        return decision
    for hit in model_hits:
        if hit.source != "classifier":
            continue
        # Not every `redact` starter: a weak hint of an IP address must not break a join.
        if must_remove(hit.detector_id):
            return _kept_for_review(_MUST_REMOVE_REVIEW.format(kind=hit.detector_id))
        if decision.name_key and recommendations.starter_choice(hit.detector_id) is None:
            return _kept_for_review(_NO_STARTER_REVIEW.format(kind=hit.detector_id))
    return decision


def _kept_for_review(review: str) -> StarterDecision:
    return StarterDecision(strategy="redact", review=review, for_review=True)


def without_name_rule() -> StarterDecision:
    """The choice for a key-named column whose files cannot hold the token."""
    return _FALLBACK


def detected_date_config(
    choice: recommendations.StarterChoice, match: Any
) -> dict[str, Any] | None:
    """The choice's settings with the scan's date format, or None when no format can be written.

    None for a match with no variant, a variant that covers only part of the hits, or any hit
    that does not parse under it (`format_pattern_complete`), so a starter never writes a
    `date_shift` that would fail rows or not compile.
    """
    fmt = getattr(match, "format_pattern", None)
    if not isinstance(fmt, str) or getattr(match, "format_pattern_complete", False) is not True:
        return None
    return {**choice.provider_config, "date_format": fmt}


def complete_date_format(
    stats: Any, detector_id: str, choice: recommendations.StarterChoice
) -> str | None:
    """The date format a regex match of `detector_id` read completely, or None."""
    if not choice.detected_date_format:
        return None
    for match in getattr(stats, "detector_matches", None) or []:
        if getattr(match, "detector_id", "") != detector_id:
            continue
        config = detected_date_config(choice, match)
        if config is not None:
            return str(config["date_format"])
    return None


def format_needed(strategy: str, shape: ColumnShape) -> bool | None:
    """Whether the starter writes the detected date format for a column of ``shape``.

    True for text and unknown shapes, False for a shape the strategy reads natively, and None
    for a shape it does not admit at all: no config can make that strategy read the column, so
    the starter picks another. Read from the shape table the plan check uses.
    """
    shaped = SHAPE_REQUIREMENTS_BY_STRATEGY.get(strategy)
    if shaped is None:
        return True
    if shape not in shaped.admitted:
        return None
    return shape_declaration_needed(shaped, shape, config_only=False)


def _from_descriptor(
    detector_id: str,
    bucket: str | None,
    match: Any = None,
    shape: ColumnShape = ColumnShape.UNKNOWN,
) -> StarterDecision:
    choice = recommendations.starter_choice(detector_id)
    if choice is None:
        return _FALLBACK
    provider_config: Mapping[str, Any] = choice.provider_config
    # A typed date is read natively and needs no format; text and `unknown` keep it (fail closed).
    if choice.detected_date_format:
        needed = format_needed(choice.strategy, shape)
        if needed is None:
            return _FALLBACK
        if needed:
            detected = detected_date_config(choice, match)
            if detected is None:
                return _FALLBACK
            provider_config = MappingProxyType(detected)
    return StarterDecision(
        strategy=choice.strategy,
        provider=choice.provider,
        provider_config=provider_config,
        review=choice.review,
        detector_id=detector_id,
        confidence_bucket=bucket,
    )


def must_remove(detector_id: str) -> bool:
    """Whether a value of this kind may not be kept in any form."""
    choice = recommendations.starter_choice(detector_id)
    return choice is not None and choice.must_remove


def confident_matches(field_stats: Any) -> list[Any]:
    """The detector matches that decide a starter column, highest match rate first.

    The one rule for "confident regex": a bucket of high or medium, or a match rate of 0.5 or
    more. `starter_config` asks it too, so a model hit never overrides a column this rule keeps.
    A kind that must be removed decides at any reported rate, before every other match.
    """
    matches = getattr(field_stats, "detector_matches", None) or []
    confident = [
        m
        for m in matches
        if getattr(m, "confidence_bucket", None) in _CONFIDENT_BUCKETS
        or getattr(m, "match_rate", 0.0) >= _CONFIDENT_RATE
        or must_remove(getattr(m, "detector_id", ""))
    ]
    confident.sort(
        key=lambda m: (
            not must_remove(getattr(m, "detector_id", "")),
            -getattr(m, "match_rate", 0.0),
        )
    )
    return confident


def _stored_decimal(shape: Any, detector_id: str) -> bool:
    """Whether the column keeps `redact` because its source stores it as decimal numbers. A kind
    whose own choice is `redact` keeps that choice and its note."""
    choice = recommendations.starter_choice(detector_id)
    return (
        shape is ColumnShape.FLOAT and choice is not None and choice.strategy != _FALLBACK.strategy
    )


def values_only_match(
    field_stats: Any,
    detector_id: str,
    strategy: str,
    provider_config: Mapping[str, Any],
) -> bool:
    """Whether a match found by values alone takes `hash` and the note that says why.

    True when the column name gives no hint for `detector_id`, `hash` can read the column's
    stored shape, and `strategy` either makes different values equal, removes them, or is
    already `hash`. A kind whose value may not be kept (`StarterChoice.must_remove`) stays removed.
    Uniqueness does not enter, so the two sides of a join are decided the same
    way. The one place this is decided, for a regex match and for a model suggestion.
    """
    if must_remove(detector_id):
        return False
    if hits_name_hint(detector_id, getattr(field_stats, "name", "")):
        return False
    if getattr(field_stats, "shape", ColumnShape.UNKNOWN) in NOT_HASHABLE_SHAPES:
        return False
    if strategy == VALUES_ONLY_STRATEGY:
        return True
    label = distribution_behavior_for(strategy, tuple(provider_config.items()))
    return label in _LOSES_VALUES


def values_only_review(looked_like: str, detector_id: str) -> str:
    choice = recommendations.starter_choice(detector_id)
    advice = choice.values_only_advice if choice is not None else ""
    return _VALUES_ONLY_REVIEW.format(looked_like=looked_like) + advice


def unreadable_review(shape: ColumnShape, looked_like: str) -> str:
    """The note of a `redact` written because `hash` cannot read the stored `shape`."""
    decimal = shape is ColumnShape.FLOAT
    template = _STORED_DECIMAL_TEMPLATE if decimal else _STORED_NAIVE_TEMPLATE
    return template.format(kind=looked_like)


def joined_name(name: str) -> str | None:
    """The name's words joined and lower-cased, or None for a name with a `.` or `/`."""
    if "." in name or "/" in name:
        return None
    return "".join(tokenize_header(name)) or None


def key_named(name: str) -> bool:
    """Whether the name says key: its last word is id, key, uuid or guid."""
    words = tokenize_header(name)
    return bool(words) and bool(KEY_WORD.fullmatch(words[-1])) and joined_name(name) is not None


def infer_starter_strategy(field_stats: Any) -> StarterDecision:
    """Pick a strategy for one column from its `FieldStats`.

    Decision order:
      1. A detector match that is confident (bucket high or medium, or match rate of 0.5 or
         more): take the starter choice of the highest-rate one. When a second confident match
         is within 0.1 of it, the review names up to three candidates and the top choice stays.
      2. No confident match and a likely-unique integer column: `hash` (a possible FK key).
      3. No detector match of any strength, a name that says key and a stored type of text or
         whole number: `hash`, unique or not, so two files scanned apart still join.
      4. Otherwise `redact` with the louder review.

    The choice of step 1 becomes `hash`, with its own review, when `values_only_match` says so.
    It becomes `redact`, with its own review, when the source stores the column as decimal numbers.

    Reads attributes only, so any object with `name`, `detector_matches`, `inferred_type`,
    `is_likely_unique` and `shape` works.
    """
    confident = confident_matches(field_stats)
    if confident:
        top = confident[0]
        bucket = getattr(top, "confidence", None)
        shape = getattr(field_stats, "shape", ColumnShape.UNKNOWN)
        top_id = getattr(top, "detector_id", "")
        base = _from_descriptor(
            top_id,
            bucket if isinstance(bucket, str) else None,
            top,
            shape if isinstance(shape, ColumnShape) else ColumnShape.UNKNOWN,
        )
        name = getattr(field_stats, "name", "")
        if base.detector_id and shown_detector_id(top_id, name) != top_id:
            base = replace(base, review=_GENERAL_ID_REVIEW)
        ambiguous = (
            len(confident) > 1
            and not must_remove(top_id)
            and getattr(top, "match_rate", 0.0) - getattr(confident[1], "match_rate", 0.0)
            < _AMBIGUITY_WINDOW
        )
        signals = tuple(getattr(m, "detector_id", "?") for m in confident[:3]) if ambiguous else ()
        joined = ", ".join(shown_detector_id(i, name) for i in signals)
        shown = joined or shown_detector_id(top_id, name)
        unreadable = base.strategy == VALUES_ONLY_STRATEGY and shape in NOT_HASHABLE_SHAPES
        if unreadable or _stored_decimal(shape, top_id):
            return StarterDecision(
                strategy=_FALLBACK.strategy,
                review=unreadable_review(shape, shown),
                detector_id=top_id,
                confidence_bucket=bucket if isinstance(bucket, str) else None,
                signals=signals,
                stored_decimal=shape is ColumnShape.FLOAT,
            )
        if values_only_match(field_stats, top_id, base.strategy, base.provider_config):
            return StarterDecision(
                strategy=VALUES_ONLY_STRATEGY,
                review=values_only_review(shown, top_id),
                detector_id=top_id,
                confidence_bucket=bucket if isinstance(bucket, str) else None,
                signals=signals,
                values_only=True,
            )
        if not ambiguous:
            return base
        return replace(
            base,
            review=_AMBIGUOUS_TEMPLATE.format(signals=joined, chosen=base.strategy),
            signals=signals,
        )

    if getattr(field_stats, "inferred_type", "") == "integer" and getattr(
        field_stats, "is_likely_unique", False
    ):
        return StarterDecision(strategy="hash", review=_INTEGER_KEY_REVIEW)

    if getattr(field_stats, "shape", ColumnShape.UNKNOWN) in ELIGIBLE_SHAPES and key_named(
        getattr(field_stats, "name", "")
    ):
        if getattr(field_stats, "detector_matches", None):
            return _kept_for_review(_WEAK_MATCH_REVIEW)
        return StarterDecision(strategy="hash", review=_NAME_KEY_REVIEW, name_key=True)

    return _FALLBACK
