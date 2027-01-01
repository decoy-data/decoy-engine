"""The width of what `hash` and `redact` write.

`execution` prices memory from it and `profiling` words it in a starter note, and `profiling`
may not import `execution`, so the rule sits here and both read it.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "hash_truncate",
    "hash_width",
    "redact_width",
    "redact_with_is_string",
    "redact_with_of",
]

# The hex length of the HMAC-SHA256 digest `derive` returns: no token is longer.
_DIGEST_HEX_LENGTH = 64
_DEFAULT_REDACT_WITH = "REDACTED"


def hash_truncate(cfg: dict[str, Any]) -> int | None:
    """The positive `truncate` the kernel slices tokens to, or None for the full digest."""
    raw = cfg.get("truncate")
    return raw if isinstance(raw, int) and raw > 0 else None


def hash_width(cfg: dict[str, Any]) -> int:
    """The UTF-8 width of every non-null token `hash` writes."""
    truncate = hash_truncate(cfg)
    return _DIGEST_HEX_LENGTH if truncate is None else min(truncate, _DIGEST_HEX_LENGTH)


def redact_with_of(cfg: dict[str, Any]) -> Any:
    """The replacement value `redact` writes: `redact_with`, else the default."""
    return cfg.get("redact_with", _DEFAULT_REDACT_WITH)


def redact_with_is_string(cfg: dict[str, Any]) -> bool:
    """Whether `redact` writes a string: the one rule the native requirements, the chunked schema
    rule, the chunked source-type gate and the written-keys admission share. The native kernels
    take strings only. On the pandas routes a literal `redact_keeps_type` admits has a fixed
    type."""
    return isinstance(redact_with_of(cfg), str)


def redact_width(cfg: dict[str, Any]) -> int | None:
    """The UTF-8 width of every non-null cell `redact` writes, None when it is not a str."""
    value = redact_with_of(cfg)
    return len(value.encode("utf-8")) if isinstance(value, str) else None
