"""E1-0 characterization: the current-main route corpus matches its golden record.

The golden was captured on the E1 base. Regenerate only on purpose:
`FILEACCESS_WRITE_GOLDENS=1 pytest tests/fileaccess/test_char_route_corpus.py`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.fileaccess import route_corpus as rc

pytestmark = pytest.mark.filterwarnings("ignore")


@pytest.mark.parametrize("name", sorted(rc.JOBS))
def test_route_corpus_job_matches_golden(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = rc.JOBS[name](tmp_path, monkeypatch, rc.default_ctx())
    record = json.loads(json.dumps(record, sort_keys=True, default=repr))
    if os.environ.get("FILEACCESS_WRITE_GOLDENS") == "1":
        rc.write_golden(name, record)
        return
    assert rc.load_golden().get(name) == record


def test_companion_golden_output_hashes_equal_the_python_golden() -> None:
    """The corpus promises equal outputs with and without the companion; only route and metric
    evidence may differ, so a refreshed companion section cannot hide a value change."""
    document = json.loads(rc.GOLDEN.read_text())
    python, companion = document["no_companion"], document["companion"]
    jobs = set(rc.JOBS)
    assert set(python) == jobs, sorted(set(python) ^ jobs)
    assert set(companion) == jobs, sorted(set(companion) ^ jobs)
    for name in sorted(jobs):
        for field in ("outputs", "published"):
            assert companion[name].get(field) == python[name].get(field), (name, field)
