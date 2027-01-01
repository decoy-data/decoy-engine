"""decoy_engine.detection - PII/format span detection (the base layer).

Detection is the base layer shared by the Pre-scan (profiling) and Post-scan
(verification) phases: both depend on it, never the reverse.
"""

from decoy_engine.detection._clipped_span import ClippedSpan
from decoy_engine.detection._contains import contains_email, contains_iban, count_holding_rows
from decoy_engine.detection._hint_gated import NAME_HINT_GATED_DETECTORS
from decoy_engine.detection._identifier_class import IdentifierClass, identifier_class_for
from decoy_engine.detection._model_status import (
    ModelStatus,
    ModelUnavailableError,
    log_detector_models,
    log_detector_run,
    ner_model_state,
    ner_status,
    qualified,
    refuse,
)
from decoy_engine.detection._ner_rate import NerRate, RateBucket, ner_min_rate, ner_rates
from decoy_engine.detection._span_overlap import resolve_span_overlaps
from decoy_engine.detection._whole_decimals import (
    all_whole,
    batches_are_whole,
    head_of,
    stated_columns,
    whole_columns,
)
from decoy_engine.detection.detectors import REGISTERED_DETECTORS, Span
from decoy_engine.detection.domains import DOMAIN_BY_DETECTOR, Domain, domain_for
from decoy_engine.detection.name_hints.loader import load_name_hint_terms
from decoy_engine.detection.ner import NerUnavailableError
from decoy_engine.detection.types import (
    CustomDetectorSpec,
    DetectionSignal,
    DetectorMatch,
    DetectorRun,
    ModelRef,
)

__all__ = [
    "DOMAIN_BY_DETECTOR",
    "NAME_HINT_GATED_DETECTORS",
    "REGISTERED_DETECTORS",
    "ClippedSpan",
    "CustomDetectorSpec",
    "DetectionSignal",
    "DetectorMatch",
    "DetectorRun",
    "Domain",
    "IdentifierClass",
    "ModelRef",
    "ModelStatus",
    "ModelUnavailableError",
    "NerRate",
    "NerUnavailableError",
    "RateBucket",
    "Span",
    "all_whole",
    "batches_are_whole",
    "contains_email",
    "contains_iban",
    "count_holding_rows",
    "domain_for",
    "head_of",
    "identifier_class_for",
    "load_name_hint_terms",
    "log_detector_models",
    "log_detector_run",
    "ner_min_rate",
    "ner_model_state",
    "ner_rates",
    "ner_status",
    "qualified",
    "refuse",
    "resolve_span_overlaps",
    "stated_columns",
    "whole_columns",
]
