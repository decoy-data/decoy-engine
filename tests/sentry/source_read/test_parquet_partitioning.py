"""No Parquet read in the engine takes a column from a folder name.

`pq.read_table`, `pq.read_pandas`, `pq.ParquetDataset`, `pd.read_parquet` and DuckDB's
`read_parquet` can read a `key=value` folder of a path as a Hive partition column. Every one of
the PyArrow and pandas calls in `src` must be given `partitioning=None`, called directly or passed
on as a function with that keyword, and every SQL `read_parquet(` or `parquet_scan(` must say
`hive_partitioning = false`. `pq.ParquetFile`, `pyarrow.dataset` with its default and a Polars
scan of one file infer nothing.
"""

from __future__ import annotations

import ast
from pathlib import Path

_SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
_PATH_READERS = {
    ("pq", "read_table"),
    ("pq", "read_pandas"),
    ("pq", "ParquetDataset"),
    ("pd", "read_parquet"),
}
_SQL_READERS = ("read_parquet(", "parquet_scan(")


def _is_reader(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and (node.value.id, node.attr) in _PATH_READERS
    )


def _turns_partitioning_off(call: ast.Call) -> bool:
    return any(
        kw.arg == "partitioning" and isinstance(kw.value, ast.Constant) and kw.value.value is None
        for kw in call.keywords
    )


def _sql_texts(tree: ast.AST) -> list[tuple[int, str]]:
    """Every string that is not a statement of its own, with an f-string as its literal parts."""
    skipped = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
    }
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts = [p for p in node.values if isinstance(p, ast.Constant)]
            skipped.update(id(p) for p in parts)
            found.append((node.lineno, "".join(str(p.value) for p in parts)))
    found += [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in skipped
    ]
    return found


def partitioned_reads(source: str) -> list[int]:
    """Line numbers of Parquet reads that can infer a partition column."""
    tree = ast.parse(source)
    covered = {
        id(part)
        for call in ast.walk(tree)
        if isinstance(call, ast.Call) and _turns_partitioning_off(call)
        for part in (call.func, *call.args)
    }
    lines = [n.lineno for n in ast.walk(tree) if _is_reader(n) and id(n) not in covered]
    lines += [
        line
        for line, text in _sql_texts(tree)
        if sum(text.count(reader) for reader in _SQL_READERS)
        > text.count("hive_partitioning = false")
    ]
    return sorted(lines)


def test_no_engine_parquet_read_infers_a_partition_column() -> None:
    found = [
        f"{path.relative_to(_SRC).as_posix()}:{line}"
        for path in sorted(_SRC.rglob("*.py"))
        for line in partitioned_reads(path.read_text(encoding="utf-8"))
    ]
    assert not found, f"Parquet read that can take a column from a folder name: {found}"


def test_sentry_flags_each_read_form() -> None:
    assert partitioned_reads("pq.read_table(path)\n") == [1]
    assert partitioned_reads("guarded(d, s, pq.read_table, path)\n") == [1]
    assert partitioned_reads("pq.ParquetDataset(path, partitioning='hive')\n") == [1]
    assert partitioned_reads('sql = f"SELECT * FROM read_parquet({p})"\n') == [1]
    assert partitioned_reads('sql = "FROM read_parquet(?)"\n') == [1]
    assert partitioned_reads('sql = "FROM parquet_scan(?)"\n') == [1]
    assert partitioned_reads("pd.read_parquet(path)\n") == [1]


def test_sentry_accepts_a_read_that_infers_nothing() -> None:
    assert partitioned_reads("pq.read_table(path, partitioning=None)\n") == []
    assert partitioned_reads("guarded(d, s, pq.read_table, path, partitioning=None)\n") == []
    assert partitioned_reads('f"FROM read_parquet({p}, hive_partitioning = false)"\n') == []
    assert partitioned_reads('def f():\n    """Uses `read_parquet(path)`."""\n') == []
    assert partitioned_reads("pq.ParquetFile(path)\n") == []
