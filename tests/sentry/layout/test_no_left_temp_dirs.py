"""A test makes a temp folder with `tmp_path`, or with `kept_dir` where no fixture reaches.

`tempfile.mkdtemp` leaves its folder behind, one more in the system's temp folder for every run.
"""

from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parents[2]
# Each removes its folder in a `finally`, or is the helper itself.
ALLOWED = frozenset(
    {
        "_temp_dirs.py",
        "conftest.py",
        "unit/declared_casting/test_stream_staging.py",
        "unit/signed_evidence/test_artifact_binding_races.py",
        "unit/signed_evidence/test_filesystem_binding.py",
    }
)


def _makes_one(source: str) -> bool:
    if "mkdtemp" not in source:
        return False
    names = (
        node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
    )
    return "mkdtemp" in names


def test_the_scan_sees_both_spellings() -> None:
    assert _makes_one("import tempfile\ntempfile.mkdtemp()")
    assert _makes_one("from tempfile import mkdtemp\nmkdtemp(prefix='x')")
    assert not _makes_one("text = 'tempfile.mkdtemp()'")


def test_no_test_leaves_a_temp_folder() -> None:
    found = {
        path.relative_to(TESTS).as_posix()
        for path in TESTS.rglob("*.py")
        if _makes_one(path.read_text(encoding="utf-8"))
    }
    assert found == ALLOWED
