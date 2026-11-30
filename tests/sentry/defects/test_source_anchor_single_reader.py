"""A source anchor (`joint_mask` `key_by`, `date_shift` `group_by`) is named in one place.

The snapshot declaration in `_column_access` and the lossless ingestion in `_runner` both call
`source_anchor_sibling`. A second reader of `key_by` lets one side learn a new anchor while the
other still rounds it.
"""

from __future__ import annotations

from pathlib import Path

from tests.sentry.defects import test_group_by_single_reader as group_by_reader

ROOT = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"


def _key_by_readers() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for rel in (
        "execution/_runner.py",
        "plan/column_access/_anchors.py",
        "plan/column_access/_declarations.py",
    ):
        found |= group_by_reader.readers((ROOT / rel).read_text(encoding="utf-8"), rel, "key_by")
    return found


def test_key_by_is_read_only_by_the_shared_anchor_function() -> None:
    assert _key_by_readers() == {("plan/column_access/_anchors.py", "source_anchor_sibling")}


def test_both_sides_use_the_shared_function() -> None:
    for rel in ("execution/_runner.py", "plan/column_access/_declarations.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert text.count("source_anchor_sibling(") >= 2, rel
