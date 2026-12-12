"""Sentry: the native and chunked lanes book no per-row counts.

Post checks count a row-level column from the published cell against its own source cell
(`validation/post/_checks/_leakage._positional_counts`). A lane that booked its own counts
before its last step would give a second, disagreeing count. So no module under
`execution/native/` or `execution/chunked/` imports `work_order.own_rows` or calls
`record_own_row`.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"
LANES = ("execution/native", "execution/chunked")
_MODULE = "own_rows"
_CALL = "record_own_row"


def booking_sites(source: str) -> list[int]:
    """Line numbers where `source` imports the own-rows module or calls the booking function."""
    sites: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            if any(_MODULE in alias.name.split(".") for alias in node.names):
                sites.append(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            parts = (node.module or "").split(".")
            if _MODULE in parts or any(alias.name in {_MODULE, _CALL} for alias in node.names):
                sites.append(node.lineno)
        elif isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name == _CALL:
                sites.append(node.lineno)
    return sites


def test_scanner_sees_an_import_and_a_call() -> None:
    assert booking_sites("from decoy_engine.execution.work_order.own_rows import x") == [1]
    assert booking_sites("from decoy_engine.execution.work_order import own_rows") == [1]
    assert booking_sites("import decoy_engine.execution.work_order.own_rows") == [1]
    assert booking_sites("def f(w):\n    w.record_own_row(1)") == [2]
    assert booking_sites("record_own_row(1)") == [1]
    assert booking_sites("import os\nx = 1") == []


def test_no_lane_module_books_own_rows() -> None:
    scanned = 0
    found: list[str] = []
    for lane in LANES:
        for path in sorted((SRC / lane).rglob("*.py")):
            scanned += 1
            found += [
                f"{path.relative_to(SRC).as_posix()}:{line}"
                for line in booking_sites(path.read_text(encoding="utf-8"))
            ]
    assert scanned > 0, "the lane directories moved; update LANES"
    assert not found, f"lane modules book own rows: {found}"
