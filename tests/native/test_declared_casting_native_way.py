"""Declared columns the add-on masks: the run says it went the native way."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.native._chunked_entry_support import NEEDS_COMPANION
from tests.native._declared_casting_support import ONE_TABLE, both, one_table


@NEEDS_COMPANION
@pytest.mark.parametrize("lane", list(ONE_TABLE))
def test_the_native_way_runs_where_the_add_on_is_installed(tmp_path: Path, lane: str) -> None:
    metrics = one_table(tmp_path, False, **ONE_TABLE[lane]).quality_metrics
    if lane == "chunked":
        ran = metrics["chunked_route"]["columns"]
    else:
        ran = metrics["unified_slice_activation"]["nodes"].values()
    seen = next(c for c in ran if c["strategy"] == "date_shift")
    assert seen["executed_backend"] == "rust_companion"


@NEEDS_COMPANION
@pytest.mark.parametrize("lane", ["full_frame", "chunked"])
def test_the_twins_agree_on_the_native_way(tmp_path: Path, lane: str) -> None:
    plain, categorical = both(tmp_path, "string", "hash", "resident", lane)

    assert categorical == plain
    assert "rust_companion" in categorical[4]
