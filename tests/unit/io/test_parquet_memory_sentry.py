"""Engine code reads in-memory Parquet only through `read_parquet_bytes` (apache/arrow#54536).

A `BufferReader`, `py_buffer` or `BytesIO` over Python-owned bytes can leave a reference on an
Arrow pool thread, and releasing it there at interpreter exit aborts the process. The helper in
`decoy_engine.io.parquet_memory` copies into Arrow memory and turns the pools off. The sentry fails
when `read_table`, `ParquetFile`, `read_metadata` or `read_schema` is given such a source, either
inline or through a name assigned from one, anywhere but the helper. It looks at Parquet reads
only, so code that builds an Arrow array from buffers needs no exemption.
"""

from __future__ import annotations

import ast
from pathlib import Path

from decoy_engine.io.parquet_memory import read_parquet_bytes

_SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
_HELPER = "io/parquet_memory.py"
_READS = {"read_table", "ParquetFile", "read_metadata", "read_schema"}
_SOURCES = {"BufferReader", "py_buffer", "BytesIO"}


def _called(node: ast.AST) -> str:
    if not isinstance(node, ast.Call):
        return ""
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def memory_parquet_reads(source: str) -> list[int]:
    """Line numbers of Parquet reads whose source is an in-memory buffer or file object."""
    tree = ast.parse(source)
    holders = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(_called(n) in _SOURCES for n in ast.walk(node.value))
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    lines: list[int] = []
    for node in ast.walk(tree):
        if _called(node) not in _READS:
            continue
        assert isinstance(node, ast.Call)
        args = [*node.args, *(kw.value for kw in node.keywords)]
        if any(
            _called(n) in _SOURCES or (isinstance(n, ast.Name) and n.id in holders)
            for arg in args
            for n in ast.walk(arg)
        ):
            lines.append(node.lineno)
    return lines


def test_no_engine_module_reads_in_memory_parquet_outside_the_helper() -> None:
    found = []
    for path in sorted(_SRC.rglob("*.py")):
        rel = path.relative_to(_SRC).as_posix()
        if rel == _HELPER:
            continue
        found += [f"{rel}:{n}" for n in memory_parquet_reads(path.read_text(encoding="utf-8"))]
    assert not found, f"in-memory Parquet read outside read_parquet_bytes: {found}"


def test_sentry_flags_inline_and_named_memory_sources() -> None:
    assert memory_parquet_reads("pq.read_table(pa.BufferReader(b))\n") == [1]
    assert memory_parquet_reads("pq.ParquetFile(io.BytesIO(b))\n") == [1]
    assert memory_parquet_reads("pq.read_metadata(pa.py_buffer(b))\n") == [1]
    assert memory_parquet_reads("r = pa.BufferReader(b)\npq.read_table(r)\n") == [2]


def test_sentry_ignores_files_and_non_parquet_buffers() -> None:
    assert memory_parquet_reads("pq.read_table(path)\n") == []
    assert memory_parquet_reads("pq.ParquetFile(fh)\n") == []
    assert memory_parquet_reads("pa.StringArray.from_buffers(n, pa.py_buffer(o), None)\n") == []
    assert memory_parquet_reads("pa_csv.read_csv(io.BytesIO(p))\n") == []


def test_helper_round_trips_a_table() -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    table = pa.table({"a": ["x", "y"], "b": [1, 2]})
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink)
    assert read_parquet_bytes(sink.getvalue().to_pybytes()).equals(table)
    assert read_parquet_bytes(bytearray(sink.getvalue().to_pybytes())).equals(table)
