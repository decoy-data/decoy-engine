"""The memory guard prices from the schema, row counts and buffer addresses; it reads no data.

A data scan (`pc.unique`, `pc.count_distinct`) over a table the run holds costs time and memory
before the guard has decided anything, and it priced exactly the dtype cases a floor must leave
alone. The pricing modules do not import `pyarrow.compute`, and building a spec never calls it.
It also allocates no Arrow memory: a `combine_chunks` or a `cast` in pricing would copy the table
before any verdict, so the sentry measures the Arrow pool around a priced multi-chunk table.
"""

from __future__ import annotations

import ast
import importlib
import subprocess
import sys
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


_MEASURE = """
import sys
import numpy as np
import pyarrow as pa
from decoy_engine.execution.pipeline import lazy_spec, lower_bound_bytes, resident_spec

def price(table):
    return lower_bound_bytes([resident_spec(table), lazy_spec(table.num_rows, table.schema)])

def price_after_combining(table):
    table.combine_chunks()  # the mutation the sentry must catch
    return price(table)

chunk = 1 << 20
columns = {
    "a": pa.chunked_array([pa.array(np.arange(chunk, dtype=np.int64)) for _ in range(4)]),
    "b": pa.chunked_array([pa.array(np.arange(chunk, dtype=np.int64)) for _ in range(4)]),
}
table = pa.table(columns)
assert table.column("a").num_chunks == 4
pool = pa.default_memory_pool()
total, peak = pa.total_allocated_bytes(), pool.max_memory()
{"ok": price, "combine": price_after_combining}[sys.argv[1]](table)
print(pa.total_allocated_bytes() - total, pool.max_memory() - peak)
"""


def _arrow_growth(variant: str) -> tuple[int, int]:
    """(bytes held, peak bytes) the Arrow pool gained while pricing, measured in a fresh process.

    A new process has a peak of its own, so a freed temporary still raises `max_memory`.
    """
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _MEASURE, variant], capture_output=True, text=True, check=True
    )
    held, peak = out.stdout.split()[-2:]
    return int(held), int(peak)


def test_pricing_a_multi_chunk_table_allocates_no_arrow_memory() -> None:
    assert _arrow_growth("ok") == (0, 0)


@pytest.mark.serial
def test_the_arrow_allocation_sentry_sees_a_combine_chunks_temporary() -> None:
    held, peak = _arrow_growth("combine")
    assert held == 0  # the copy is freed again: only the peak shows it
    assert peak >= 8 * (1 << 20)
