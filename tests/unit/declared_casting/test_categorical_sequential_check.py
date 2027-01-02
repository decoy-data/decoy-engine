"""The output check on the collected sequential route judges a declared column against the typed
rows masking read, as the full-frame route does.

For the step of the output-check work that gives the check those rows. Needs the branch
fix/declared-text-categorical. Belongs in tests/unit/declared_casting/.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from tests.acceptance._f06_support import INT64, column, config, run, write_csv


def _outcome(tmp_path: Path, lane: str, encoded: bool) -> Any:
    ids = [f"P{i:04d}" for i in range(40)]
    numbers = ["001", "002"] * 20
    parent = write_csv(tmp_path / "p.csv", ["id"], [[i] for i in ids])
    child = write_csv(
        tmp_path / "c.csv", ["pid", "n"], [list(r) for r in zip(ids, numbers, strict=True)]
    )
    declared = column(
        "n",
        "bucketize",
        provider_config={"width": 1, "format": "lower"},  # leaves every number as it was
        logical_type="integer",
        parse_format=INT64,
    )
    raw = config([column("id", "hash", namespace="ids")], source_path=parent, table="p")
    raw["sources"]["c"] = {"type": "file", "format": "csv", "has_header": True, "path": child}
    raw["targets"]["c"] = {"type": "file", "format": "csv", "path": child + ".out"}
    raw["tables"].append(
        {"name": "c", "columns": [column("pid", "hash", namespace="ids"), declared]}
    )
    raw["relationships"] = [
        {
            "parent": {"table": "p", "columns": ["id"]},
            "children": [{"table": "c", "columns": ["pid"]}],
            "orphan_policy": "preserve",
            "namespace": "ids",
        }
    ]
    raw["post_scan"] = {"integrity": True}
    values = pa.array(numbers)
    sources = {
        "p": pa.table({"id": ids}),
        "c": pa.table({"pid": ids, "n": values.dictionary_encode() if encoded else values}),
    }
    try:
        result = run(raw, sources, execution_mode=lane)
    except Exception as refused:  # the verdict is the thing compared
        return type(refused).__name__, _untimed(getattr(refused, "report", None))
    return "published", _untimed(result.quality_metrics.get("post_scan_integrity"))


def _untimed(report: dict[str, Any] | None) -> dict[str, Any] | None:
    return None if report is None else {k: v for k, v in report.items() if k != "generated_at"}


@pytest.mark.parametrize("encoded", [False, True], ids=["plain", "categorical"])
def test_the_sequential_check_agrees_with_the_full_frame_check(
    tmp_path: Path, encoded: bool
) -> None:
    for lane in ("full_frame", "sequential"):
        (tmp_path / lane).mkdir()
    whole = _outcome(tmp_path / "full_frame", "full_frame", encoded)
    by_table = _outcome(tmp_path / "sequential", "sequential", encoded)

    assert whole[0] != "PlanCompileError"  # the job must run, or the two agree for nothing
    assert by_table == whole
