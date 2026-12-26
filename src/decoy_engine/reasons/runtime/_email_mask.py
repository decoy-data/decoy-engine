"""Catalog of the ``runtime`` namespace: the ``email_mask`` strategy."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = [
    "EMAIL_MASK_KEEP_INVALID",
    "EMAIL_MASK_OPTION_UNKNOWN",
    "EMAIL_MASK_REQUIRES_NAMESPACE",
    "EMAIL_MASK_REQUIRES_TEXT",
]

_d = _catalog.runtime("ExecutionError")

EMAIL_MASK_KEEP_INVALID = _d(
    "email_mask_keep_invalid",
    "An email_mask column needs provider_config.keep set to `domain` or `domain_class`.",
    since=UNRELEASED,
)
EMAIL_MASK_OPTION_UNKNOWN = _d(
    "email_mask_option_unknown",
    "An email_mask column accepts no provider_config key other than `keep`.",
    since=UNRELEASED,
)
EMAIL_MASK_REQUIRES_NAMESPACE = _d(
    "email_mask_requires_namespace",
    "An email_mask column needs a namespace.",
    since=UNRELEASED,
)
EMAIL_MASK_REQUIRES_TEXT = _d(
    "email_mask_requires_text",
    "An email_mask column holds a cell that is not text.",
    since=UNRELEASED,
)
