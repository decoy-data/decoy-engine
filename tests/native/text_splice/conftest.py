"""Fixtures shared by the text splice tests that run an older core or a built wheel."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.native.text_splice._detector_offset_support import build_wheel_dir, export_old_core_src


@pytest.fixture(scope="module")
def old_core_src(tmp_path_factory: pytest.TempPathFactory) -> Path:
    src = export_old_core_src(tmp_path_factory.mktemp("old-core"))
    if src is None:
        pytest.skip("the pre-S0 commit is not in this checkout's history")
    return src


@pytest.fixture(scope="module")
def release_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_wheel_dir(tmp_path_factory.mktemp("release-wheel"), features=None)
