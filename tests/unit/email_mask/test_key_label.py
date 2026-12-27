"""The subkey label of `email_mask`."""

from __future__ import annotations

import pytest

from decoy_engine.execution._strategies._email_mask._label import KEY_LABEL


def test_the_key_label_does_not_decode_as_utf8() -> None:
    with pytest.raises(UnicodeDecodeError):
        KEY_LABEL.decode("utf-8")


def test_the_key_label_is_pinned() -> None:
    assert KEY_LABEL == b"\xff\x10email_mask/key/v1"
