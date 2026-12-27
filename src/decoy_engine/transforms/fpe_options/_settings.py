"""One reading of an fpe `provider_config`. The mask routes still resolve the same keys on their own;
`tests/unit/unmask/test_settings.py` holds this reading to the full-frame handler's."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from decoy_engine.transforms._fpe_checksum import keep_bin_value
from decoy_engine.transforms.fpe import resolve_fpe_charset


@dataclass(frozen=True)
class FpeSettings:
    """The options of one fpe config as they take effect. Under one key and one tweak, equal
    settings encrypt every value alike."""

    charset: str
    preserve_separators: bool
    checksum: str | None
    validate_luhn: bool
    keep_bin: int | None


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
        and all(c in "0123456789" for c in charset),
        keep_bin=keep_bin_value(cfg),
    )
