"""Catalog of the ``runtime`` namespace: the refusals of the ``ip_prefix`` handler."""

from __future__ import annotations

from decoy_engine.reasons import _catalog
from decoy_engine.reasons._types import UNRELEASED as UNRELEASED

__all__ = [
    "IP_PREFIX_KEEP_INVALID",
    "IP_PREFIX_OPTION_UNKNOWN",
    "IP_PREFIX_REQUIRES_NAMESPACE",
    "IP_PREFIX_REQUIRES_TEXT",
]

_d = _catalog.runtime("StrategyError")

IP_PREFIX_KEEP_INVALID = _d(
    "ip_prefix_keep_invalid",
    "An ip_prefix column needs provider_config.keep_bits_v4 (an integer from 0 to 24) and "
    "provider_config.keep_bits_v6 (an integer from 0 to 64).",
    since=UNRELEASED,
)
IP_PREFIX_OPTION_UNKNOWN = _d(
    "ip_prefix_option_unknown",
    "An ip_prefix column accepts no provider_config key other than `keep_bits_v4` and "
    "`keep_bits_v6`.",
    since=UNRELEASED,
)
IP_PREFIX_REQUIRES_NAMESPACE = _d(
    "ip_prefix_requires_namespace",
    "An ip_prefix column needs a namespace.",
    since=UNRELEASED,
)
IP_PREFIX_REQUIRES_TEXT = _d(
    "ip_prefix_requires_text",
    "An ip_prefix column holds a cell that is not text.",
    since=UNRELEASED,
)
