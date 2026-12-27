"""The pool rules of the strategy keys, on the chunked route with the compiled companion."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.acceptance.key_purposes.test_pool_needs_a_secret import check_the_route_refuses
from tests.acceptance.key_purposes.test_pool_prebuild import check_a_pool_built_ahead
from tests.parity._companion_gate import require_companion


@pytest.mark.no_default_secret
def test_the_native_route_refuses_before_a_pool_or_an_output(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    require_companion()
    check_the_route_refuses("chunked", monkeypatch, tmp_path)


def test_a_pool_built_ahead_is_the_pool_the_native_draw_uses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    require_companion()
    check_a_pool_built_ahead("chunked", monkeypatch, tmp_path)
