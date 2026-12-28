"""One reading of an fpe `provider_config`. The mask routes still resolve the same keys on their own;
`tests/unit/unmask/test_settings.py` holds this reading to the full-frame handler's."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from decoy_engine import reasons
from decoy_engine.checksums import classify_fpe_scheme, required_charset
from decoy_engine.errors import FpeUnencryptableError
from decoy_engine.transforms._fpe_checksum import keep_bin_value
from decoy_engine.transforms.fpe import (
    check_charset_ascii_printable,
    check_charset_unique,
    resolve_fpe_charset,
)


@dataclass(frozen=True)
class FpeSettings:
    """The options of one fpe config as they take effect. Under one key and one tweak, equal
    settings encrypt every value alike."""

    charset: str
    preserve_separators: bool
    checksum: str | None
    validate_luhn: bool
    keep_bin: int | None


def _luhn_can_hold(charset: str) -> bool:
    """Whether a value over `charset` can carry a Luhn digit: the charset holds decimal digits only."""
    return all(c in "0123456789" for c in charset)


def validate_luhn_problem(cfg: Mapping[str, Any]) -> str | None:
    """The plan reason of a `validate_luhn: true` that the charset cannot honour, or None.

    A `checksum` wins over `validate_luhn`, so beside one the charset is not judged here. A charset
    that is not text has its own check."""
    charset = cfg.get("charset", "digits")
    if not cfg.get("validate_luhn") or cfg.get("checksum") or not isinstance(charset, str):
        return None
    if _luhn_can_hold(resolve_fpe_charset(charset)):
        return None
    return reasons.plan.STRATEGY_OPTION_VALUE_INVALID


def _alphabet_of(cfg: Mapping[str, Any]) -> tuple[str, str] | None:
    """The written `charset` and its alphabet, or None when it is not text (its type is judged by
    the option's description)."""
    written = cfg.get("charset", "digits")
    return (written, resolve_fpe_charset(written)) if isinstance(written, str) else None


def _is_refused(check: Callable[..., None], *args: str) -> bool:
    try:
        check(*args)
    except FpeUnencryptableError:
        return True
    return False


def fpe_checksum_charset_problem(cfg: Mapping[str, Any]) -> str | None:
    """The plan reason of a `charset` that lacks a character the `checksum` needs, or None."""
    checksum, alphabet = cfg.get("checksum"), _alphabet_of(cfg)
    needed = required_charset(checksum) if isinstance(checksum, str) else None
    if needed is None or alphabet is None or needed <= set(alphabet[1]):
        return None
    return reasons.plan.FPE_CHECKSUM_CHARSET_INCOMPATIBLE


def fpe_charset_problem(cfg: Mapping[str, Any]) -> str | None:
    """The plan reason of a text `charset` that no value can be encrypted over, or None.

    A name of a set is its alphabet, any other text is the literal alphabet. It holds no symbol
    twice, printable ASCII only and 2 symbols or more, and it covers the alphabet of `checksum`."""
    alphabet = _alphabet_of(cfg)
    if alphabet is None:
        return None
    if fpe_checksum_charset_problem(cfg) is not None:
        return reasons.plan.FPE_CHECKSUM_CHARSET_INCOMPATIBLE
    if _is_refused(check_charset_unique, *alphabet):
        return reasons.plan.FPE_CHARSET_DUPLICATE_SYMBOLS
    if _is_refused(check_charset_ascii_printable, alphabet[1]):
        return reasons.plan.FPE_CHARSET_NON_ASCII
    return reasons.plan.FPE_CHARSET_DEGENERATE if len(alphabet[1]) < 2 else None


def fpe_checksum_problem(cfg: Mapping[str, Any]) -> str | None:
    """The plan reason of a `checksum` that fpe cannot keep, or None. An empty one is not set."""
    checksum = cfg.get("checksum")
    if not checksum:
        return None
    verdict = classify_fpe_scheme(checksum)
    if verdict == "unknown":
        return reasons.plan.FPE_CHECKSUM_UNKNOWN_SCHEME
    return reasons.plan.FPE_CHECKSUM_IBAN_UNSUPPORTED if verdict == "unsupported" else None


def resolve_fpe_settings(cfg: Mapping[str, Any]) -> FpeSettings:
    """Read an fpe `provider_config` the way the mask handler does: a named charset is its
    alphabet, and `validate_luhn` counts only for decimal digits with no `checksum`."""
    charset = resolve_fpe_charset(cfg.get("charset", "digits"))
    checksum = cfg.get("checksum") or None
    return FpeSettings(
        charset=charset,
        preserve_separators=bool(cfg.get("preserve_separators", True)),
        checksum=checksum,
        validate_luhn=checksum is None
        and bool(cfg.get("validate_luhn", False))
        and _luhn_can_hold(charset),
        keep_bin=keep_bin_value(cfg),
    )
