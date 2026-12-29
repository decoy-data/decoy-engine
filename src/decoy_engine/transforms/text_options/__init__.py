"""Option rules of the free-text strategies (`text_redact`, `text_mask`).

A sub-package because `transforms/` is at its fan-out cap. `_rule` is the one place that says
which option keys and values the two strategies run.
"""

from __future__ import annotations

from decoy_engine.transforms.text_options._rule import (
    NER_ENTITY_IDS,
    NER_KEYS,
    SUB_FLOOR_SPAN_DEFAULT,
    SUB_FLOOR_SPAN_POLICIES,
    TEXT_MASK_OPTION_KEYS,
    TEXT_REDACT_OPTION_KEYS,
    UNMATCHED_SPAN_POLICIES,
    OptionFault,
    OptionFinding,
    ner_option_finding,
    text_mask_option_finding,
    text_redact_option_finding,
)

__all__ = [
    "NER_ENTITY_IDS",
    "NER_KEYS",
    "SUB_FLOOR_SPAN_DEFAULT",
    "SUB_FLOOR_SPAN_POLICIES",
    "TEXT_MASK_OPTION_KEYS",
    "TEXT_REDACT_OPTION_KEYS",
    "UNMATCHED_SPAN_POLICIES",
    "OptionFault",
    "OptionFinding",
    "ner_option_finding",
    "text_mask_option_finding",
    "text_redact_option_finding",
]
