"""The memory guard prices from the schema, row counts and buffer addresses; it reads no data.

A data scan (`pc.unique`, `pc.count_distinct`) over a table the run holds costs time and memory
before the guard has decided anything, and it priced exactly the dtype cases a floor must leave
alone. The pricing modules do not import `pyarrow.compute`, and building a spec never calls it.
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pytest

from decoy_engine.execution.pipeline import lazy_spec, resident_spec

_PRICING_MODULES = (
    "decoy_engine.execution.pipeline._resident_bytes",
    "decoy_engine.execution.pipeline._resident_fit",
    "decoy_engine.execution.pipeline._sequential_fit",
)


def _imports_compute(path: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.startswith("pyarrow.compute")]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.startswith("pyarrow.compute") or (
                module == "pyarrow" and any(a.name == "compute" for a in node.names)
            ):
                found.append(module)
        elif isinstance(node, ast.Constant) and node.value == "pyarrow.compute":
            found.append("import_module string")
    return found


@pytest.mark.parametrize("module", _PRICING_MODULES)
def test_a_pricing_module_does_not_import_pyarrow_compute(module: str) -> None:
    path = importlib.import_module(module).__file__
    assert path is not None
    assert _imports_compute(path) == []


def test_the_sentry_sees_an_import_of_pyarrow_compute(tmp_path: Path) -> None:
    for text in (
        "import pyarrow.compute as pc",
        "from pyarrow import compute",
        "from pyarrow.compute import unique",
        "import importlib\nimportlib.import_module('pyarrow.compute')",
    ):
        target = tmp_path / "m.py"
        target.write_text(text, encoding="utf-8")
        assert _imports_compute(str(target)), text


def test_a_spec_is_built_with_every_compute_scan_forbidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> object:
        raise AssertionError("pricing scanned the data")

    monkeypatch.setattr(pc, "unique", forbidden)
    monkeypatch.setattr(pc, "count_distinct", forbidden)
    table = pa.table(
        {
            "d": pa.array([1, 2, 3], pa.date32()),
            "b": pa.array([b"a", b"b", b"a"]),
            "x": pa.array([1.5, None, 2.5]),
        }
    )
    spec = resident_spec(table)
    assert spec.rows == 3
    assert lazy_spec(3, table.schema).rows == 3
