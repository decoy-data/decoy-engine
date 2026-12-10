"""decoy_engine.detection - PII/format span detection (the base layer).

Detection is the base layer shared by the Pre-scan (profiling) and Post-scan
(verification) phases: both depend on it, never the reverse.
"""

from decoy_engine.detection._clipped_span import ClippedSpan
from decoy_engine.detection._hint_gated import NAME_HINT_GATED_DETECTORS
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
from decoy_engine.detection.detectors import REGISTERED_DETECTORS, Span
from decoy_engine.detection.domains import DOMAIN_BY_DETECTOR, Domain, domain_for
from decoy_engine.detection.name_hints.loader import load_name_hint_terms
from decoy_engine.detection.ner import (
    DEFAULT_NER_MODEL,
    NER_MODEL_WHEELS,
    NerSurface,
    NerUnavailableError,
    resolve_ner_model,
)
from decoy_engine.detection.types import (
    CustomDetectorSpec,
    DetectionSignal,
    DetectorMatch,
    DetectorRun,
    ModelRef,
)

__all__ = [
    "DEFAULT_NER_MODEL",
    "DOMAIN_BY_DETECTOR",
    "NAME_HINT_GATED_DETECTORS",
    "NER_MODEL_WHEELS",
    "REGISTERED_DETECTORS",
    "ClippedSpan",
    "CustomDetectorSpec",
    "DetectionSignal",
    "DetectorMatch",
    "DetectorRun",
    "Domain",
    "ModelRef",
    "ModelStatus",
    "ModelUnavailableError",
    "NerRate",
    "NerSurface",
    "NerUnavailableError",
    "RateBucket",
    "Span",
    "domain_for",
    "load_name_hint_terms",
    "log_detector_models",
    "log_detector_run",
    "ner_min_rate",
    "ner_model_state",
    "ner_rates",
    "ner_status",
    "qualified",
    "refuse",
    "resolve_ner_model",
    "resolve_span_overlaps",
]
