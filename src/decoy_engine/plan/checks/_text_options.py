"""Plan-time check of `text_redact` and `text_mask` options: only keys and values the strategy runs.

The rule is `transforms.text_options`; this module turns its finding into a refusal.
`decoy validate` (`run_config_only_checks`) and `decoy run` (`compile_plan`) both reach it through
`check_required_strategy_settings`, and it walks `strategy_sites`, so a nested child is held to
the same rule as a top-level column. The refusal path ends at the refused option key or list item;
a key outside the strategy's set is refused at the mapping that holds it. No value and no key the
config wrote is part of the refusal.
"""

from __future__ import annotations

from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import (
    ConfigPosition,
    Expected,
    Name,
    Problem,
    Refusal,
    config_refusal,
    config_root_position,
)
from decoy_engine.detection.detectors import SPAN_DETECTOR_IDS
from decoy_engine.plan._errors import refusal_error
from decoy_engine.plan.checks._strategy_sites import StrategySite, strategy_sites
from decoy_engine.transforms.text_options import (
    NER_ENTITY_IDS,
    NER_KEYS,
    SUB_FLOOR_SPAN_POLICIES,
    TEXT_MASK_OPTION_KEYS,
    TEXT_REDACT_OPTION_KEYS,
    UNMATCHED_SPAN_POLICIES,
    OptionFault,
    OptionFinding,
    text_mask_option_finding,
    text_redact_option_finding,
)

__all__ = ["check_text_options"]

_DETECTOR_CHOICES = tuple(sorted(SPAN_DETECTOR_IDS))
_ENTITY_CHOICES = tuple(sorted(NER_ENTITY_IDS))
_REDACT_KEY_CHOICES = TEXT_REDACT_OPTION_KEYS
_MASK_KEY_CHOICES = TEXT_MASK_OPTION_KEYS
_NER_KEY_CHOICES = NER_KEYS


def _position(site: StrategySite, found: OptionFinding) -> ConfigPosition:
    head: tuple[Any, ...] = (
        "tables",
        Name(site.table),
        "columns",
        Name(site.column),
        "provider_config",
    )
    if site.nested and site.rule is not None:
        head = (*head, "rules", site.rule, "strategy_config")
    elif site.nested:
        head = (*head, "strategy_config")
    tail: tuple[Any, ...] = ()
    if found.key is not None:
        tail = (found.key,) if found.sub_key is None else (found.key, found.sub_key)
        if found.index is not None:
            tail = (*tail, found.index)
    return config_root_position(*head, *tail)


def _unknown_key(at: ConfigPosition, found: OptionFinding, strategy: str) -> Refusal:
    if found.key == "ner":
        return config_refusal(
            at, Problem.NOT_ALLOWED, expected=Expected.ONE_OF_CHOICES, choices=_NER_KEY_CHOICES
        )
    if strategy == "text_mask":
        return config_refusal(
            at, Problem.NOT_ALLOWED, expected=Expected.ONE_OF_CHOICES, choices=_MASK_KEY_CHOICES
        )
    return config_refusal(
        at, Problem.NOT_ALLOWED, expected=Expected.ONE_OF_CHOICES, choices=_REDACT_KEY_CHOICES
    )


def _wrong_type(at: ConfigPosition, found: OptionFinding) -> Refusal:
    if found.index is not None or found.sub_key == "model" or found.key == "token":
        return config_refusal(at, Problem.WRONG_TYPE, expected=Expected.STRING)
    if found.key == "label_token":
        return config_refusal(at, Problem.WRONG_TYPE, expected=Expected.BOOLEAN)
    if found.key == "ner" and found.sub_key is None:
        return config_refusal(at, Problem.WRONG_TYPE, expected=Expected.MAPPING)
    return config_refusal(at, Problem.WRONG_TYPE, expected=Expected.LIST)


def _refusal(at: ConfigPosition, found: OptionFinding, strategy: str) -> Refusal:
    if found.fault is OptionFault.UNKNOWN_KEY:
        return _unknown_key(at, found, strategy)
    if found.fault is OptionFault.UNKNOWN_ID and found.sub_key == "entities":
        return config_refusal(
            at, Problem.NOT_ALLOWED, expected=Expected.ONE_OF_CHOICES, choices=_ENTITY_CHOICES
        )
    if found.key == "unmatched_span_policy":
        return config_refusal(
            at,
            Problem.NOT_ALLOWED,
            expected=Expected.ONE_OF_CHOICES,
            choices=UNMATCHED_SPAN_POLICIES,
        )
    if found.key == "sub_floor_span":
        return config_refusal(
            at,
            Problem.NOT_ALLOWED,
            expected=Expected.ONE_OF_CHOICES,
            choices=SUB_FLOOR_SPAN_POLICIES,
        )
    if found.fault is OptionFault.UNKNOWN_ID:
        return config_refusal(
            at, Problem.NOT_ALLOWED, expected=Expected.ONE_OF_CHOICES, choices=_DETECTOR_CHOICES
        )
    if found.fault is OptionFault.EMPTY:
        return config_refusal(at, Problem.EMPTY, expected=Expected.NON_EMPTY_MAPPING)
    if found.fault is OptionFault.NOT_A_MAPPING:
        return config_refusal(at, Problem.WRONG_TYPE, expected=Expected.MAPPING)
    return _wrong_type(at, found)


def check_text_options(config: dict[str, Any]) -> None:
    """Refuse the first `text_redact` or `text_mask` column or nested child with an option key or
    value the strategy does not run."""
    for site in strategy_sites(config):
        if site.strategy == "text_redact":
            found = text_redact_option_finding(site.config)
            if found is not None:
                refusal = _refusal(_position(site, found), found, "text_redact")
                raise refusal_error(reasons.config.MASK_TEXT_REDACT_OPTION_INVALID, refusal)
        elif site.strategy == "text_mask":
            found = text_mask_option_finding(site.config)
            if found is not None:
                refusal = _refusal(_position(site, found), found, "text_mask")
                raise refusal_error(reasons.config.MASK_TEXT_MASK_OPTION_INVALID, refusal)
