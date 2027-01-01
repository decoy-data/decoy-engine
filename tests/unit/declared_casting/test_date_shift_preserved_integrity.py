"""Preserved dates of a typed declared date with the output check on: the collected sequential
route publishes, and the preserved rows are counted as preserved.

Belongs in tests/unit/declared_casting/ beside test_date_shift_output_format.py, whose job it
reuses. It is for the step of the output-check work that gives the check the typed source rows
masking read; until then the check reads the caller's text and blocks publication.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.acceptance._f06_support import run as _run_job
from tests.unit.declared_casting import test_date_shift_output_format as dates


@pytest.mark.parametrize("lane", ["sequential", "full_frame"])
def test_preserved_dates_publish_with_the_output_check_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane: str
) -> None:
    monkeypatch.setattr(
        dates,
        "run",
        lambda raw, sources, **kw: _run_job(
            {**raw, "post_scan": {"integrity": True}}, sources, **kw
        ),
    )
    result: Any = dates._linked(tmp_path, True, execution_mode=lane)
    dates._check(result, "c", True)
    assert result.quality_metrics["date_preserve"] == [
        {"table": "c", "column": "seen", "preserved_rows": dates._REPEATS}
    ]
