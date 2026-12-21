"""E6b: every handler that can fail a cell declares the Arrow type its cells take.

A column where every cell failed holds no written value, so the output assembler and the native
sink read that type from the handler (`_strategies.output_arrow_type`) through one helper
(`_row_errors.repair_all_missing_types`). A handler that can fail a cell and declares nothing
publishes Arrow `null` for a column whose populated output is text.

No list is kept here. The handlers that can fail a cell are computed twice and joined: from the
capability table (`row_error_modes`) and from the handler's own source (a `RowError(...)` call in
its module, or in its package when the handler lives in one).
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

from decoy_engine.execution._strategies import SCALAR_HANDLERS
from decoy_engine.execution.native._capabilities import capabilities_for


def _sources(handler: object) -> list[Path]:
    module = importlib.import_module(type(handler).__module__)
    path = Path(module.__file__ or "")
    package = importlib.import_module(module.__name__.rpartition(".")[0])
    if package.__name__.rpartition(".")[2] == "_strategies":
        return [path]
    return sorted(path.parent.glob("*.py"))


def _builds_row_error(path: Path) -> bool:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name == "RowError":
                return True
    return False


def _can_fail_a_cell(name: str) -> bool:
    if capabilities_for(name).row_error_modes:
        return True
    return any(_builds_row_error(p) for p in _sources(SCALAR_HANDLERS[name]))


def test_the_walk_finds_handlers_that_fail_cells() -> None:
    by_source = {n for n, h in SCALAR_HANDLERS.items() if any(map(_builds_row_error, _sources(h)))}
    by_table = {n for n in SCALAR_HANDLERS if capabilities_for(n).row_error_modes}
    assert by_source and by_table


def test_every_handler_that_can_fail_a_cell_declares_its_output_type() -> None:
    missing = [
        name
        for name in sorted(SCALAR_HANDLERS)
        if _can_fail_a_cell(name)
        # The class's own dict: an inherited member would let a handler pass without deciding.
        and not callable(vars(type(SCALAR_HANDLERS[name])).get("output_arrow_type"))
    ]
    assert not missing, f"handlers that can fail a cell but declare no output_arrow_type: {missing}"
