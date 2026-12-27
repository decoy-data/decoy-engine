"""The settings unmask resolves are the settings the full-frame handler encrypts with."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine.execution._strategies import _fpe
from decoy_engine.transforms.fpe_options import FpeSettings, resolve_fpe_settings
from tests.unit.unmask._cases import CARD, one
from tests.unit.unmask._run import masked_and_unmasked


@pytest.mark.parametrize(
    "written",
    [
        {},
        {"charset": "0123456789"},
        {"charset": "alphanum"},
        {"preserve_separators": False},
        {"checksum": "luhn"},
        {"checksum": "luhn", "keep_bin": 6},
        {"checksum": "luhn", "validate_luhn": True},
        {"validate_luhn": True},
        {"validate_luhn": True, "charset": "alphanum"},
    ],
    ids=str,
)
def test_the_resolver_agrees_with_the_mask_handler(
    written: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    used: list[FpeSettings] = []
    encrypt = _fpe.fpe_encrypt_value

    def spy(value: str, key: bytes, charset: str, tweak: bytes, *rest: Any, **named: Any) -> str:
        preserve, luhn, checksum = rest
        used.append(FpeSettings(charset, preserve, checksum, luhn, named["keep_bin"]))
        return encrypt(value, key, charset, tweak, *rest, **named)

    monkeypatch.setattr(_fpe, "fpe_encrypt_value", spy)
    case = one([CARD], **written)
    masked_and_unmasked(tmp_path, case, "full_frame")
    assert used == [resolve_fpe_settings(case.tables["t"][1][0]["provider_config"])]
