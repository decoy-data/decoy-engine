"""A run over a fixed-width file whose lines differ in length carries one warning for the table,
on every route, with the same numbers. It names counts and a line number, never data."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.config import PipelineConfig
from tests.acceptance.when_types._job import Sink, run

CODE = str(reasons.warning.FIXED_WIDTH_LINE_LENGTHS_DIFFER)
GOOD = b"abcd xyz"
# Lines 2 and 4 are longer than line 1 by spaces.
UNEVEN = (GOOD, GOOD + b"  ", GOOD, GOOD + b" ")


def _config(folder: Path, lines: tuple[bytes, ...], *, linked: bool = False) -> dict[str, Any]:
    path = folder / "t.dat"
    path.write_bytes(b"\n".join(lines) + b"\n")
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            "t": {
                "type": "file",
                "format": "fixed_width",
                "path": str(path),
                "layout": {
                    "columns": [
                        {"name": "a", "start": 0, "width": 4},
                        {"name": "b", "start": 5, "width": 3},
                    ]
                },
            }
        },
        "targets": {"t": {"type": "file", "format": "csv", "path": str(folder / "out.csv")}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "a", "strategy": "passthrough"},
                    {"name": "b", "strategy": "redact"},
                ],
            }
        ],
    }
    if linked:
        # Two small CSV tables joined by a key: the one shape the sequential route accepts.
        for name in ("a_parent", "b_child"):
            (folder / f"{name}.csv").write_text("x\n1\n")
            config["sources"][name] = {
                "type": "file",
                "format": "csv",
                "path": str(folder / f"{name}.csv"),
                "has_header": True,
            }
            config["targets"][name] = {
                "type": "file",
                "format": "csv",
                "path": str(folder / f"{name}.out.csv"),
            }
            config["tables"].append(
                {"name": name, "columns": [{"name": "x", "strategy": "passthrough"}]}
            )
        config["relationships"] = [
            {
                "parent": {"table": "a_parent", "columns": ["x"]},
                "children": [{"table": "b_child", "columns": ["x"]}],
                "orphan_policy": "preserve",
                "namespace": "edge",
            }
        ]
    return PipelineConfig.model_validate(config).model_dump()


@pytest.mark.parametrize("route", ["default", "full_frame", "chunked", "sequential", "out_of_core"])
def test_uneven_lines_give_one_warning_with_the_same_numbers(route: str, tmp_path: Path) -> None:
    extra = {"sink": Sink()} if route == "out_of_core" else {}
    result = run(
        _config(tmp_path, UNEVEN, linked=route in ("sequential", "out_of_core")), route, **extra
    )
    found = [w for w in result.warnings if w.code == CODE]
    assert len(found) == 1
    (warning,) = found
    assert warning.detail["table"] == "t"
    assert (warning.detail["rows"], warning.detail["first_line"]) == (2, 2)
    assert "shifted" in str(warning.detail["message"])
    assert "abcd" not in repr(warning) and "xyz" not in repr(warning)


@pytest.mark.parametrize("route", ["default", "full_frame"])
def test_equal_lines_give_no_warning(route: str, tmp_path: Path) -> None:
    result = run(_config(tmp_path, (GOOD, GOOD)), route)
    assert [w for w in result.warnings if w.code == CODE] == []
