"""PII / format detectors used by Pre-scan.

Each detector is a callable `(series, col_name) -> DetectorMatch | None`. The
profiler runs every registered detector against every column and attaches the
resulting matches to the column's FieldStats.

A detector returns:
    - DetectorMatch if (match_rate >= min_match_rate) OR (column name strongly
      hints at the detector). The match_rate field reports the actual fraction
      of non-null values that matched the pattern, regardless of the name hint
      that may have triggered firing.
    - None otherwise.

Conservative thresholds keep the ranked FORECAST output clean: a column with
30% email-like values shouldn't get tagged "email" - that's noise.
"""

from __future__ import annotations

import re
from collections.abc import Callable

import pandas as pd

from decoy_engine.detection._iban_spans import IBAN_SPANS, IbanSpans
from decoy_engine.detection._identifier_class import (
    IdentifierClass,
    built_in_detector,
    built_in_detectors,
)
from decoy_engine.detection._patterns import (
    _ADDRESS_RE,
    _BIOMETRIC_ID_RE,
    _CVV_RE,
    _DEVICE_ID_RE,
    _EMAIL_RE,
    _EU_DATE_RE,
    _FAX_NUMBER_RE,
    _HEALTH_PLAN_ID_RE,
    _HEALTH_PLAN_ID_WITH_DIGIT_RE,
    _IBAN_RE,
    _ICD10_RE,
    _IPV4_RE,
    _ISO_DATE_RE,
    _LICENSE_NUM_RE,
    _LICENSE_NUM_WITH_DIGIT_RE,
    _MRN_RE,
    _MRN_WITH_DIGIT_RE,
    _NPI_RE,
    _PAN_RE,
    _PERSON_NAME_RE,
    _SSN_RE,
    _URL_RE,
    _US_DATE_RE,
    _US_PHONE_RE,
    _US_ZIP_RE,
    _VEHICLE_ID_RE,
)
from decoy_engine.detection._scoring import (  # noqa: F401  re-exported constants
    DEFAULT_MIN_MATCH_RATE,
    HIGH_CONFIDENCE_NO_HINT_FLOOR,
    HIGH_CONFIDENCE_WITH_HINT_FLOOR,
    LOW_CONFIDENCE_NO_HINT_FLOOR,
    NAME_HINT_MIN_RATE,
    SAMPLE_MISS_LIMIT,
    PreparedValues,
    _evaluate,
    _series_str,
    counting_scope,
    decide_detector,
    prepared_scope,
)
from decoy_engine.detection._span_overlap import resolve_span_overlaps
from decoy_engine.detection._validators import (
    _IBAN_COUNTRIES,  # noqa: F401  re-exported; external importers use this path
    _ICD10_CHAPTERS,  # noqa: F401  re-exported; external importers use this path
    _iban_valid,
    _icd10_valid,
    _ipv4_valid,
    _iso_date_valid,
    _luhn_valid,
    _npi_valid,
)
from decoy_engine.detection.types import CustomDetectorSpec, DetectorMatch

# ── name-hint patterns (case-insensitive, matched against the column name) ──
#
# Detection sprint (V1): expanded with US English abbreviation forms drawn
# from real-world health, fintech, and payroll headers. Cross-cultural variants
# (Spanish / French / German / etc.) are V1.5; one locale keeps false positives predictable.


def _hint(terms: list[str]) -> re.Pattern[str]:
    """Build a case-insensitive name-hint regex from a list of token strings.

    Each term matches when it appears as a standalone token in the column
    name, where tokens are separated by `_`, `-`, `.`, or string boundaries.
    `name_readings` gives the other spellings, of the terms here and of the
    column name in `_hits_name_hint`. Use it with `search`: only the bounds of
    the token are tested, so the time grows straight with the length of the
    name, and a line break elsewhere in it does not matter.
    Order of alternation matters only for performance, not correctness.
    """
    body = "|".join(re.escape(reading) for t in terms for reading in name_readings(t))
    return re.compile(rf"(?i)(?<![^._-])(?:{body})(?![^._-])")


# The 26 built-in detectors' column-name hint patterns live in YAML under
# decoy_engine.detection.name_hints.v1/; the loader returns a flat dict
# {detector_id: [term, ...]} and we apply `_hint(terms)` here to build the actual
# re.Pattern objects. Keeping regex construction in this module means there's exactly
# one implementation; the loader is a pure data layer.
#
# A YAML edit that changes coverage breaks tests/snapshots/test_name_hints_baseline.py.
#
# See decoy_engine.detection.name_hints.v1/README.md for the YAML format
# + contribution conventions.
from decoy_engine.detection.name_hints.loader import (
    NAMING_TERMS,
    load_name_hint_terms,
    name_readings,
)

_NAME_HINTS: dict[str, re.Pattern[str]] = {
    det_id: _hint(terms) for det_id, terms in load_name_hint_terms().items()
}


# Per-scan additive name-hint extras. The platform reads its
# detector_overrides table at scan start and stashes
# {detector_id: re.Pattern} here via set_name_hint_extras(); the
# detect_* functions consult this via _hits_name_hint().
#
# Additive semantics: a column name matches if EITHER the shipped
# pattern OR the per-scan extras pattern matches. Customers cannot
# disable shipped patterns through this surface (that's a "full
# override" mode deferred to a later sprint if real demand appears).
#
# ContextVar (not module-global) so concurrent scans on the same
# process don't cross-contaminate -- each scan's profile_columns() call
# sets its own extras for the duration of that call.
from contextlib import contextmanager
from contextvars import ContextVar

_NAME_HINT_EXTRAS: ContextVar[dict[str, re.Pattern[str]] | None] = ContextVar(
    "_NAME_HINT_EXTRAS",
    default=None,
)


@contextmanager
def name_hint_extras(extras: dict[str, list[str]] | None):
    """Context manager: install per-scan name-hint extras.

    Pass a dict mapping detector_id to a list of additional
    column-name term strings. The terms are compiled with the same
    _hint() regex helper used for the shipped library. Behavior is
    additive: shipped patterns still apply unchanged; extras add
    coverage on top.

    Yields and restores the ContextVar so the caller doesn't have
    to manage the token. Pass None to skip installation (no-op).
    """
    if not extras:
        yield
        return
    compiled = {
        det_id: _hint(list(terms))
        for det_id, terms in extras.items()
        if terms  # skip empty lists silently
    }
    token = _NAME_HINT_EXTRAS.set(compiled if compiled else None)
    try:
        yield
    finally:
        _NAME_HINT_EXTRAS.reset(token)


def _hits_name_hint(
    detector_id: str, col_name: str, shipped: dict[str, re.Pattern[str]] = _NAME_HINTS
) -> bool:
    """True if col_name matches a pattern of the YAML library (`shipped`) OR a per-scan extra
    installed by the name_hint_extras() context.

    Either match returns True; matching is additive. The name has up to three
    readings (`name_readings`), and one that holds a term is enough: a missed
    column costs more than one hint too many.
    """
    names = name_readings(col_name or "")
    extras = _NAME_HINT_EXTRAS.get() or {}
    patterns = [found[detector_id] for found in (shipped, extras) if detector_id in found]
    return any(pattern.search(name) for pattern in patterns for name in names)


def _by_name(
    detector_id: str, col_name: str, pattern: re.Pattern[str], with_digit: re.Pattern[str]
) -> re.Pattern[str]:
    """`pattern` for a name that holds the identifier itself, `with_digit` for a vague hint."""
    naming = {detector_id: _hint(NAMING_TERMS[detector_id])}
    return pattern if _hits_name_hint(detector_id, col_name, naming) else with_digit


def hits_name_hint(detector_id: str, col_name: str) -> bool:
    """Public accessor used by the profiler to build a column's detection trail.

    Returns True when the column name structurally hints at the detector's
    target type (e.g. column "ssn_id" hints at the SSN detector). The
    threshold-relaxation logic itself stays internal to `_evaluate`.
    """
    return _hits_name_hint(detector_id, col_name)


# ── format variants (Item 65) ───────────────────────────────────────────────────────────────
#
# Per-detector ordered (label, regex) pairs that classify which sub-shape
# of the detector's parent pattern actually fired. The label is what the
# mask post-pass reads - for regex-style detectors (SSN, phone, ZIP) it's
# the regex shape; for date detectors it's a strptime format string the
# date_shift strategy can pass directly to dt.strftime().


def _variant(label: str) -> tuple[str, re.Pattern[str]]:
    """F-8 fix: derive the compiled regex from the label so the two cannot
    drift. Used by the regex-style variants where ``label == regex_source``.
    The date variants below intentionally pass an independent label
    (a strptime format string) so they cannot use this helper."""
    return label, re.compile(label)


_SSN_VARIANTS = [
    _variant(r"\d{3}-\d{2}-\d{4}"),
    _variant(r"\d{9}"),
]

_US_PHONE_VARIANTS = [
    # NB: most distinctive shapes first so e.g. "(NNN) NNN-NNNN" doesn't
    # leak into the bare-dash bucket.
    _variant(r"\(\d{3}\) \d{3}-\d{4}"),
    _variant(r"\(\d{3}\)\d{3}-\d{4}"),
    _variant(r"\d{3}-\d{3}-\d{4}"),
    _variant(r"\d{3}\.\d{3}\.\d{4}"),
    _variant(r"\d{3} \d{3} \d{4}"),
    _variant(r"\+1 \d{3} \d{3} \d{4}"),
    _variant(r"\+1-\d{3}-\d{3}-\d{4}"),
    _variant(r"\d{10}"),
]

_US_ZIP_VARIANTS = [
    _variant(r"\d{5}-\d{4}"),
    # QA-3 F6 (2026-05-31): the bare 5-digit variant gets the same
    # non-word boundary protection as the iter_spans pattern; otherwise
    # the format-variant rate calculation accepts any 5-digit substring
    # in a measurement column as a us_zip match.
    _variant(r"(?<!\w)\d{5}(?!\w)(?!\.\d)"),
]

# Date detectors map directly to strptime - the format_pattern label is
# what date_shift's dt.strftime() will consume on the masked output.
_ISO_DATE_VARIANTS = [
    ("%Y-%m-%dT%H:%M:%SZ", re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")),
    ("%Y-%m-%dT%H:%M:%S", re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")),
    ("%Y-%m-%d %H:%M:%S", re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")),
    ("%Y-%m-%dT%H:%M", re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")),
    ("%Y-%m-%d %H:%M", re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}")),
    ("%Y-%m-%d", re.compile(r"\d{4}-\d{2}-\d{2}")),
    ("%Y%m%d", re.compile(r"\d{8}")),
]
_US_DATE_VARIANTS = [
    ("%m/%d/%Y", re.compile(r"\d{1,2}/\d{1,2}/\d{4}")),
    ("%m/%d/%y", re.compile(r"\d{1,2}/\d{1,2}/\d{2}")),
]
_EU_DATE_VARIANTS = [
    ("%d.%m.%Y", re.compile(r"\d{1,2}\.\d{1,2}\.\d{4}")),
    ("%d.%m.%y", re.compile(r"\d{1,2}\.\d{1,2}\.\d{2}")),
    ("%d-%m-%Y", re.compile(r"\d{1,2}-\d{1,2}-\d{4}")),
]

_PAN_VARIANTS = [
    _variant(r"\d{4} \d{4} \d{4} \d{4}"),
    _variant(r"\d{4}-\d{4}-\d{4}-\d{4}"),
    _variant(r"\d{16}"),
    _variant(r"\d{15}"),  # Amex
    _variant(r"\d{14}"),  # Diners
]

_ICD10_VARIANTS = [
    _variant(r"[A-Z]\d{2}\.[A-Z0-9]{1,4}"),
    _variant(r"[A-Z]\d{2}"),
    _variant(r"[A-Z]\d{2}[A-Z0-9]{1,4}"),
]


# ── detectors (callables) ───────────────────────────────────────────────────────────────────


@built_in_detector(IdentifierClass.DIRECT)
def detect_email(series: pd.Series, col_name: str) -> DetectorMatch | None:
    return _evaluate(
        "email",
        _series_str(series),
        _EMAIL_RE,
        name_hint=_hits_name_hint("email", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_ssn(series: pd.Series, col_name: str) -> DetectorMatch | None:
    return _evaluate(
        "ssn",
        _series_str(series),
        _SSN_RE,
        name_hint=_hits_name_hint("ssn", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        format_variants=_SSN_VARIANTS,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_us_phone(series: pd.Series, col_name: str) -> DetectorMatch | None:
    return _evaluate(
        "us_phone",
        _series_str(series),
        _US_PHONE_RE,
        name_hint=_hits_name_hint("us_phone", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        format_variants=_US_PHONE_VARIANTS,
    )


@built_in_detector(IdentifierClass.QUASI)
def detect_us_zip(series: pd.Series, col_name: str) -> DetectorMatch | None:
    return _evaluate(
        "us_zip",
        _series_str(series),
        _US_ZIP_RE,
        name_hint=_hits_name_hint("us_zip", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        format_variants=_US_ZIP_VARIANTS,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_first_name(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """First-name columns (fn, f_name, firstname, mm_fn, cust_fn, ...).

    Detection sprint (V1): split out from person_name so the strategy
    table routes to faker.first_name (single token, gendered shape)
    instead of faker.name. Name-hint only - value regex is the same as
    person_name.
    """
    if not _hits_name_hint("first_name", col_name):
        return None
    return _evaluate(
        "first_name",
        _series_str(series),
        _PERSON_NAME_RE,
        name_hint=True,
        min_rate=NAME_HINT_MIN_RATE,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_last_name(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Last-name columns (ln, l_name, lastname, surname, mm_ln, cust_ln, ...).

    Detection sprint (V1) sibling of detect_first_name. Routes to
    faker.last_name in the strategy table.
    """
    if not _hits_name_hint("last_name", col_name):
        return None
    return _evaluate(
        "last_name",
        _series_str(series),
        _PERSON_NAME_RE,
        name_hint=True,
        min_rate=NAME_HINT_MIN_RATE,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_person_name(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Heuristic: name-hinted column name + values look like proper-cased tokens.

    Without a strong column-name hint, person_name is too noisy - most short
    string columns happen to "look like names" by this regex. Require the hint.
    """
    if not _hits_name_hint("person_name", col_name):
        return None
    return _evaluate(
        "person_name",
        _series_str(series),
        _PERSON_NAME_RE,
        name_hint=True,
        min_rate=DEFAULT_MIN_MATCH_RATE,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_address(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Street addresses (addr, addr1, line1, street_1, mailing_address, ...).

    Detection sprint (V1). Name-hint only - street formats vary too widely
    (rural routes, military APO, PO boxes, international) for a meaningful
    value regex. The address regex just filters out obviously non-address
    values (pure phone numbers, plain prose without a leading digit).
    """
    if not _hits_name_hint("address", col_name):
        return None
    return _evaluate(
        "address", _series_str(series), _ADDRESS_RE, name_hint=True, min_rate=NAME_HINT_MIN_RATE
    )


@built_in_detector(IdentifierClass.QUASI)
def detect_iso_date(series: pd.Series, col_name: str) -> DetectorMatch | None:
    return _evaluate(
        "iso_date",
        _series_str(series),
        _ISO_DATE_RE,
        name_hint=_hits_name_hint("iso_date", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        validator=_iso_date_valid,
        format_variants=_ISO_DATE_VARIANTS,
    )


@built_in_detector(IdentifierClass.QUASI)
def detect_us_date(series: pd.Series, col_name: str) -> DetectorMatch | None:
    return _evaluate(
        "us_date",
        _series_str(series),
        _US_DATE_RE,
        name_hint=_hits_name_hint("us_date", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        format_variants=_US_DATE_VARIANTS,
    )


@built_in_detector(IdentifierClass.QUASI)
def detect_eu_date(series: pd.Series, col_name: str) -> DetectorMatch | None:
    return _evaluate(
        "eu_date",
        _series_str(series),
        _EU_DATE_RE,
        name_hint=_hits_name_hint("eu_date", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        format_variants=_EU_DATE_VARIANTS,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_pan(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Credit-card PAN. Regex picks up 13-19-digit groups; Luhn checksum
    rejects random digit strings so a 16-digit phone stub or transaction
    ID doesn't false-positive."""
    return _evaluate(
        "pan",
        _series_str(series),
        _PAN_RE,
        name_hint=_hits_name_hint("pan", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        validator=_luhn_valid,
        format_variants=_PAN_VARIANTS,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_cvv(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """CVV / CVC. Any 3-digit string matches the regex, so the detector
    only fires on a strong column-name hint - false-positive rate
    without the hint would be unmanageable."""
    if not _hits_name_hint("cvv", col_name):
        return None
    return _evaluate(
        "cvv", _series_str(series), _CVV_RE, name_hint=True, min_rate=DEFAULT_MIN_MATCH_RATE
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_iban(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """IBAN - country code + checksum + BBAN; mod-97 rejects random alphanumeric strings."""
    return _evaluate(
        "iban",
        _series_str(series),
        _IBAN_RE,
        name_hint=_hits_name_hint("iban", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        validator=_iban_valid,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_ipv4(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """IPv4 dotted-quad. Validator clamps each octet to 0-255 so
    "999.1.1.1" is rejected even though it matches the regex."""
    return _evaluate(
        "ipv4",
        _series_str(series),
        _IPV4_RE,
        name_hint=_hits_name_hint("ipv4", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        validator=_ipv4_valid,
    )


@built_in_detector(IdentifierClass.NONE)
def detect_icd10(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """ICD-10-CM diagnosis codes. Regex matches the chapter-letter + 2-digit
    category structure; validator enforces minimal structural rules to reduce
    false-positives on short arbitrary strings. Fires on value pattern alone;
    name hint lowers the threshold."""
    return _evaluate(
        "icd10",
        _series_str(series),
        _ICD10_RE,
        name_hint=_hits_name_hint("icd10", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        validator=_icd10_valid,
        format_variants=_ICD10_VARIANTS,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_npi(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """National Provider Identifier - 10-digit with CMS Luhn check digit."""
    return _evaluate(
        "npi",
        _series_str(series),
        _NPI_RE,
        name_hint=_hits_name_hint("npi", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
        validator=_npi_valid,
    )


@built_in_detector(IdentifierClass.QUASI)
def detect_mrn(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Medical Record Number - no universal format; fires on name hint only.
    The alphanumeric pattern guards against obviously non-identifier values
    (plain prose, floats, very short strings). A name with only a vague hint
    ("account", "chart") also needs a digit in the value."""
    if not _hits_name_hint("mrn", col_name):
        return None
    pattern = _by_name("mrn", col_name, _MRN_RE, _MRN_WITH_DIGIT_RE)
    values = _series_str(series)
    return _evaluate("mrn", values, pattern, name_hint=True, min_rate=NAME_HINT_MIN_RATE)


@built_in_detector(IdentifierClass.QUASI)
def detect_url(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Web URLs - http/https scheme. Fires on value pattern alone (no
    name hint required) since the URL format is distinctive enough."""
    return _evaluate(
        "url",
        _series_str(series),
        _URL_RE,
        name_hint=_hits_name_hint("url", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_fax_number(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Fax numbers - identical format to US phone; name hint is the only
    way to distinguish a fax column from a phone column."""
    if not _hits_name_hint("fax_number", col_name):
        return None
    values = _series_str(series)
    return _evaluate(
        "fax_number", values, _FAX_NUMBER_RE, name_hint=True, min_rate=DEFAULT_MIN_MATCH_RATE
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_health_plan_id(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Health-plan beneficiary / member / subscriber IDs - name hint only.
    No standard value format; meaning lives in the column name. A name with only a vague hint
    ("beneficiary", "health_plan") also needs a digit in the value."""
    if not _hits_name_hint("health_plan_id", col_name):
        return None
    pattern = _by_name(
        "health_plan_id", col_name, _HEALTH_PLAN_ID_RE, _HEALTH_PLAN_ID_WITH_DIGIT_RE
    )
    values = _series_str(series)
    return _evaluate("health_plan_id", values, pattern, name_hint=True, min_rate=NAME_HINT_MIN_RATE)


@built_in_detector(IdentifierClass.DIRECT)
def detect_license_num(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Certificate and license numbers - name hint only. Formats vary by
    state / regulatory body; the column name is the definitive signal. A name with only a vague
    hint ("license", "certificate") also needs a digit in the value."""
    if not _hits_name_hint("license_num", col_name):
        return None
    pattern = _by_name("license_num", col_name, _LICENSE_NUM_RE, _LICENSE_NUM_WITH_DIGIT_RE)
    values = _series_str(series)
    return _evaluate("license_num", values, pattern, name_hint=True, min_rate=NAME_HINT_MIN_RATE)


@built_in_detector(IdentifierClass.DIRECT)
def detect_vehicle_id(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Vehicle identifiers. The VIN format (17 alphanum, no I/O/Q per ISO 3779)
    fires without a name hint; name hint lowers the threshold for partial or
    non-VIN vehicle identifiers."""
    return _evaluate(
        "vehicle_id",
        _series_str(series),
        _VEHICLE_ID_RE,
        name_hint=_hits_name_hint("vehicle_id", col_name),
        min_rate=DEFAULT_MIN_MATCH_RATE,
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_device_id(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Device identifiers and serial numbers - name hint only. Medical device
    UDIs, implant serial numbers, and equipment IDs have no shared format."""
    if not _hits_name_hint("device_id", col_name):
        return None
    return _evaluate(
        "device_id", _series_str(series), _DEVICE_ID_RE, name_hint=True, min_rate=NAME_HINT_MIN_RATE
    )


@built_in_detector(IdentifierClass.DIRECT)
def detect_biometric_id(series: pd.Series, col_name: str) -> DetectorMatch | None:
    """Biometric identifiers (fingerprints, retina scans, etc.) - name hint only.
    Biometric data has no universal string format; the column name is definitive."""
    if not _hits_name_hint("biometric_id", col_name):
        return None
    values = _series_str(series)
    return _evaluate(
        "biometric_id", values, _BIOMETRIC_ID_RE, name_hint=True, min_rate=NAME_HINT_MIN_RATE
    )


# ── registry ──────────────────────────────────────────────────────────────────────────────────

DetectorFn = Callable[[pd.Series, str], DetectorMatch | None]

# In definition order: first_name and last_name stand before the generic person_name, so that the
# strategy table routes to faker.first_name / faker.last_name when the header is specific.
REGISTERED_DETECTORS: list[DetectorFn] = built_in_detectors()


def run_all_detectors(
    series: pd.Series,
    col_name: str,
    *,
    custom: list[CustomDetectorSpec] | None = None,
) -> list[DetectorMatch]:
    """Run every registered detector against a column, plus any caller-supplied
    custom detectors. Returns matches sorted by descending match_rate so the
    highest-confidence detector is first.

    Custom detectors run after the built-ins. A bad regex in one custom spec
    (e.g. malformed pattern) is logged-and-skipped rather than raising - one
    misconfigured admin entry shouldn't kill the whole scan.
    """
    matches: list[DetectorMatch] = []
    with prepared_scope(series):
        for fn in REGISTERED_DETECTORS:
            m = fn(series, col_name)
            if m is not None:
                matches.append(m)
        if custom:
            for spec in custom:
                try:
                    m = _run_custom_detector(series, col_name, spec)
                except re.error:
                    # Bad regex - skip silently. The platform validates patterns
                    # at create-time so we should rarely hit this in practice.
                    continue
                if m is not None:
                    matches.append(m)
    matches.sort(key=lambda m: m.match_rate, reverse=True)
    return matches


# ── custom detectors ──────────────────────────────────────────────────────────────────────────


def _custom_name_hint_pattern(name_hints: list[str]) -> re.Pattern[str] | None:
    """Compile a column-name-matching regex from a list of substrings.

    Mirrors the built-in `_NAME_HINTS` shape: case-insensitive, matches when
    any hint appears as a token in the column name, by the same `_hint`.
    Empty/whitespace hints are skipped.
    """
    cleaned = [h.strip() for h in name_hints if h.strip()]
    return _hint(cleaned) if cleaned else None


def _hits_custom_name_hint(spec: CustomDetectorSpec, col_name: str) -> bool:
    pat = _custom_name_hint_pattern(spec.name_hints)
    return bool(pat and any(pat.search(name) for name in name_readings(col_name or "")))


def _run_custom_detector(
    series: pd.Series,
    col_name: str,
    spec: CustomDetectorSpec,
) -> DetectorMatch | None:
    """Compile + apply one custom regex spec to a column."""
    pattern = re.compile(spec.pattern)
    name_hint = _hits_custom_name_hint(spec, col_name)
    return _evaluate(
        spec.id,
        _series_str(series),
        pattern,
        name_hint=name_hint,
        min_rate=max(0.0, min(1.0, spec.threshold)),
    )


def hits_custom_name_hint(spec: CustomDetectorSpec, col_name: str) -> bool:
    """Public accessor used by the profiler to log name-hint trail rows for
    custom detectors. Mirrors `hits_name_hint` for built-ins."""
    return _hits_custom_name_hint(spec, col_name)


# ── iter_spans: in-text PII span extraction (MG-2, 2026-05-31) ────────────────
#
# Surfaces the existing detector regexes under a span-iterating contract so
# the `text_redact` masking strategy (and future text-aware strategies) can
# replace PII spans inside free-text columns without rebuilding the regex
# catalog. Additive only: no existing detector behavior changes.
#
# Public surface:
#   - `Span` dataclass (detector_id, start, end, matched_text)
#   - `iter_spans(text, detector_ids=None, *, custom=None) -> list[Span]`
#
# Overlap policy: leftmost-then-longest. Sort by (start, -length) and keep
# the first span; drop any subsequent span whose [start, end) overlaps a
# kept span. Priority-based resolution (e.g. SSN beats person_name) is a
# fast-follow if customers ask.

from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    """A non-overlapping PII span inside a text cell.

    `detector_id` matches the keys in `_SPAN_DETECTORS` (``"email"``,
    ``"ssn"``, ``"us_phone"``, ``"pan"``, ``"npi"``, ``"icd10"``,
    ``"iban"``, etc).
    """

    detector_id: str
    start: int
    end: int
    matched_text: str


# Street addresses in free text (deferred follow-up 8a, 2026-06-12).
# Pure regex, no spaCy: a leading house number plus a USPS street-suffix
# anchor is unambiguous enough for prose, unlike the name-hint-only
# column-level `address` detector. Suffix vocabulary: USPS Publication
# 28, Appendix C1 (primary street suffix names + standard abbreviations),
# curated to the high-frequency entries; secondary-unit designators
# (Apt/Suite/Unit/#, Pub 28 Appendix C2) ride along optionally.
_USPS_STREET_SUFFIXES: tuple[str, ...] = (
    "street",
    "st",
    "avenue",
    "ave",
    "boulevard",
    "blvd",
    "road",
    "rd",
    "drive",
    "dr",
    "lane",
    "ln",
    "court",
    "ct",
    "circle",
    "cir",
    "place",
    "pl",
    "terrace",
    "ter",
    "trail",
    "trl",
    "parkway",
    "pkwy",
    "highway",
    "hwy",
    "way",
    "plaza",
    "plz",
    "square",
    "sq",
    "expressway",
    "expy",
    "freeway",
    "fwy",
    "crossing",
    "xing",
    "loop",
    "alley",
    "aly",
    "bend",
    "cove",
    "cv",
    "point",
    "pt",
    "ridge",
    "rdg",
)
_STREET_ADDRESS_RE = re.compile(
    r"\b\d{1,6}\s+"  # house number
    # 1-4 street-name words; the leading [A-Za-z0-9] admits ordinal names
    # ("5th", "42nd") while the suffix anchor keeps bare number runs out.
    r"(?:[A-Za-z0-9][A-Za-z0-9'.\-]*\s+){1,4}"
    r"(?:" + "|".join(_USPS_STREET_SUFFIXES) + r")\.?"  # Pub 28 C1 suffix
    r"(?:\s+(?:apt|apartment|suite|ste|unit|#)\.?\s*[\w\-]+)?"  # C2 unit
    r"(?=[\s,.;:!?)\"']|$)",
    re.IGNORECASE,
)

# Map from detector_id to (compiled_regex, optional_validator). Validators
# are the same per-value functions that `_evaluate` already calls; reusing
# them here keeps the column-level + span-level detector behavior in sync.
#
# `person_name` / name-hint-only detectors (license_num,
# health_plan_id, device_id, biometric_id, vehicle_id, mrn) are intentionally
# OMITTED: their regexes are too loose to use without a column-name signal
# (per the existing docstrings on each). The text_redact contract is "find
# unambiguous PII inside free text" - adding name-hint-only detectors here
# would shred legitimate prose. Customers needing those detectors in text
# pass them via the `custom` kwarg with a tighter pattern.
# `street_address` is the exception that proves the rule: the house-number
# + USPS-suffix anchor makes it unambiguous without a column-name signal.
_SPAN_DETECTORS: dict[str, tuple[re.Pattern[str] | IbanSpans, Callable[[str], bool] | None]] = {
    "email": (_EMAIL_RE, None),
    "ssn": (_SSN_RE, None),
    "us_phone": (_US_PHONE_RE, None),
    "us_zip": (_US_ZIP_RE, None),
    "pan": (_PAN_RE, _luhn_valid),
    "iban": (IBAN_SPANS, None),  # checks each match itself, see `_iban_spans`
    "ipv4": (_IPV4_RE, _ipv4_valid),
    "icd10": (_ICD10_RE, _icd10_valid),
    "npi": (_NPI_RE, _npi_valid),
    "url": (_URL_RE, None),
    "street_address": (_STREET_ADDRESS_RE, None),
}
SPAN_DETECTOR_IDS: frozenset[str] = frozenset(_SPAN_DETECTORS)  # what text_mask `detectors:` takes


def iter_spans(
    text: str,
    detector_ids: list[str] | None = None,
    *,
    custom: list[dict] | None = None,
    extra_spans: list[Span] | None = None,
    keep_partial_tails: bool = False,
) -> list[Span]:
    """Yield non-overlapping PII spans found in ``text``.

    ``detector_ids`` selects which built-in detectors run; ``None`` runs every
    detector in `_SPAN_DETECTORS`. Unknown detector ids are silently skipped
    (matches the platform's per-tenant detector-overrides shape, where the
    same id might be present on one tenant and absent on another).

    ``custom`` is an optional list of one-shot detector specs of shape
    ``{"detector_id": str, "pattern": re.Pattern, "validator": callable | None}``.
    Custom detectors run after the built-ins and are subject to the same
    overlap dedupe.

    ``extra_spans`` (WS2, 2026-06-12) injects pre-computed spans -- e.g.
    NER hits from `detection.ner.iter_ner_spans` -- into the SAME overlap
    resolution as the regex spans, so a regex SSN and an NER person name
    covering overlapping text resolve leftmost-then-longest instead of
    double-splicing.

    ``keep_partial_tails`` (text_redact and text_mask) keeps the uncovered tail of a span that
    partly overlaps an earlier one, under its own detector id, so no character inside any
    detector's match survives in the output. Cells with no partial overlap are unaffected.
    The default drops such a span whole. Both callers pass True now.
    The sweep lives in `detection/_span_overlap.py`.

    Returns spans sorted by ``.start``, with overlaps resolved by keeping
    the leftmost-then-longest match.
    """
    if not isinstance(text, str) or not text:
        return []
    if detector_ids is None:
        detector_ids = list(_SPAN_DETECTORS.keys())

    raw_spans: list[Span] = list(extra_spans or [])
    for det_id in detector_ids:
        entry = _SPAN_DETECTORS.get(det_id)
        if entry is None:
            continue
        regex, validator = entry
        for m in regex.finditer(text):
            matched = m.group(0)
            if validator is not None and not validator(matched):
                continue
            raw_spans.append(Span(det_id, m.start(), m.end(), matched))

    for spec in custom or []:
        pattern = spec["pattern"]
        validator = spec.get("validator")
        det_id = spec["detector_id"]
        for m in pattern.finditer(text):
            matched = m.group(0)
            if validator is not None and not validator(matched):
                continue
            raw_spans.append(Span(det_id, m.start(), m.end(), matched))

    return resolve_span_overlaps(raw_spans, text, keep_partial_tails=keep_partial_tails)
