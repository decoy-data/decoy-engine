"""A Parquet file read in batches does not pre-buffer.

PyArrow 25 turned `pre_buffer` on by default: a batch read then holds the asked columns of every
row group before the first batch. So `src/` opens a `ParquetFile` for reading only through
`BATCHED_PARQUET_FILE`, which turns it off, and hands a Parquet dataset only
`PARQUET_IN_BATCHES`. Whole reads (`read_table`) and footer reads (`read_metadata`, or
`ParquetFile(...).metadata` used on the spot) may stay as they are.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src"
OPENER = ("decoy_engine/fileaccess/adapters/arrow.py", "BATCHED_PARQUET_FILE")
FOOTER = ("metadata", "schema_arrow")


def _annotations(tree: ast.Module) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        kept = []
        if isinstance(node, (ast.arg, ast.AnnAssign)):
            kept = [node.annotation]
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            kept = [node.returns]
        found |= {id(inner) for note in kept if note is not None for inner in ast.walk(note)}
    return found


def unbounded_reads(source: str, rel: str) -> list[int]:
    """Lines of `source` (the file `rel` under `src/`) that can pre-buffer a batch read."""
    tree = ast.parse(source)
    skipped = _annotations(tree)
    for node in ast.walk(tree):
        if rel == OPENER[0] and isinstance(node, ast.Assign):
            if any(getattr(target, "id", None) == OPENER[1] for target in node.targets):
                skipped |= {id(inner) for inner in ast.walk(node)}
        # `ParquetFile(x).metadata` keeps nothing it could read in batches.
        if isinstance(node, ast.Attribute) and node.attr in FOOTER:
            if isinstance(node.value, ast.Call):
                skipped.add(id(node.value.func))
    lines = []
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        name = getattr(node, "attr", getattr(node, "id", None))
        if (isinstance(node, (ast.Name, ast.Attribute)) and name == "ParquetFile") or (
            isinstance(node, ast.ImportFrom) and any(a.name == "ParquetFile" for a in node.names)
        ):
            lines.append(node.lineno)
        elif isinstance(node, ast.Call) and _called(node) in ("dataset", "ParquetDataset"):
            formats = [k.value for k in node.keywords if k.arg == "format"]
            if not formats or getattr(formats[0], "id", None) != "PARQUET_IN_BATCHES":
                lines.append(node.lineno)
    return sorted(lines)


def _called(node: ast.Call) -> str | None:
    return getattr(node.func, "attr", getattr(node.func, "id", None))


def test_src_opens_parquet_for_batches_in_one_place() -> None:
    found = {
        path.relative_to(SRC).as_posix(): lines
        for path in sorted(SRC.rglob("*.py"))
        if (lines := unbounded_reads(path.read_text("utf-8"), path.relative_to(SRC).as_posix()))
    }
    assert found == {}


@pytest.mark.parametrize(
    "source",
    [
        "f = pq.ParquetFile(path)\n",
        "f = pyarrow.parquet.ParquetFile(path, pre_buffer=True)\n",
        "guarded(a, b, pq.ParquetFile, path)\n",
        "from pyarrow.parquet import ParquetFile\n",
        "d = ds.dataset(path, format='parquet')\n",
        "d = pq.ParquetDataset(path)\n",
    ],
)
def test_the_scan_sees_each_shape(source: str) -> None:
    assert unbounded_reads(source, "decoy_engine/x.py")


def test_the_scan_allows_the_opener_annotations_and_footer_or_whole_reads() -> None:
    source = (
        "BATCHED_PARQUET_FILE = functools.partial(pq.ParquetFile, pre_buffer=False)\n"
        "rows = pq.ParquetFile(reader).metadata.num_rows\n"
        "def use(f: pq.ParquetFile) -> pq.ParquetFile:\n    return f\n"
        "t = pq.read_table(path)\n"
        "d = ds.dataset(path, format=PARQUET_IN_BATCHES)\n"
    )
    assert unbounded_reads(source, OPENER[0]) == []
