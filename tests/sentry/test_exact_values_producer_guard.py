"""Sentry: a producer hands the frame a `CellColumn` or a typed buffer, never a raw list.

`frame_values` accepts any sequence because the collector's own mixed-cell fallback needs that.
A producer that calls it, or imports the leaf's private modules, skips the checked entry point
`produced_array` and the exactness rules that go with it. The scan covers every source module
outside `internal/exact_values`; the fixture is a producer that does exactly that and must fail.
"""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from decoy_engine.internal.exact_values import CellColumn, produced_array

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"
LEAF = SRC / "internal" / "exact_values"
RAW_ENTRY = {"frame_values", "_frame"}

RAW_LIST_PRODUCER = """
from decoy_engine.internal.exact_values import frame_values

def run(rows):
    cells = [row * 2 for row in rows]
    return frame_values(cells)
"""


def raw_entry_uses(source: str) -> list[str]:
    """Names of the raw entry points a module imports or reaches."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module and "exact_values" in node.module:
            found += [a.name for a in node.names if a.name in RAW_ENTRY]
            if node.module.endswith("_frame"):
                found.append(node.module)
        elif isinstance(node, ast.Attribute) and node.attr in RAW_ENTRY:
            found.append(node.attr)
    return found


def test_the_scan_catches_a_raw_list_producer() -> None:
    assert raw_entry_uses(RAW_LIST_PRODUCER) == ["frame_values"]


def test_no_producer_outside_the_leaf_uses_the_raw_entry() -> None:
    bad = {
        str(path.relative_to(SRC)): uses
        for path in SRC.rglob("*.py")
        if LEAF not in path.parents and (uses := raw_entry_uses(path.read_text(encoding="utf-8")))
    }
    assert bad == {}


@pytest.mark.parametrize(
    "raw", [[1, 2], (1, 2), np.array([1, 2], dtype=object), pd.Series([1, 2], dtype=object)]
)
def test_the_checked_entry_refuses_raw_cells(raw: object) -> None:
    with pytest.raises(TypeError):
        produced_array(raw)  # type: ignore[arg-type]


def test_the_checked_entry_takes_a_collector_and_a_typed_buffer() -> None:
    cells = CellColumn()
    for v in (2**63 + 5, None):
        cells.append(v)
    assert produced_array(cells).dtype == pd.UInt64Dtype()
    assert produced_array(np.arange(3, dtype=np.int32)).dtype == np.int32
