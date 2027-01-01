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

from decoy_engine.fileaccess.adapters.arrow import PARQUET_IN_BATCHES
from tests.sentry._call_resolution import local_names

SRC = Path(__file__).resolve().parents[3] / "src"
OPENER = ("decoy_engine/fileaccess/adapters/arrow.py", "BATCHED_PARQUET_FILE")
FOOTER = ("metadata", "schema_arrow")
_DATASETS = ("dataset", "ParquetDataset")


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
    datasets = _dataset_names(tree)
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
        elif isinstance(node, ast.Call):
            # the dataset function may be the callee or one handed on, as to `guarded`
            if any(_is_dataset(target, datasets) for target in (node.func, *node.args)):
                formats = [k.value for k in node.keywords if k.arg == "format"]
                if not formats or getattr(formats[0], "id", None) != "PARQUET_IN_BATCHES":
                    lines.append(node.lineno)
    return sorted(lines)


def _dataset_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """The bare names a dataset reader goes by in `tree`, and those of `pyarrow.dataset`."""
    bare: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {a.asname for a in node.names if a.name == "pyarrow.dataset" and a.asname}
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("pyarrow"):
            for alias in node.names:
                bound = alias.asname or alias.name
                if node.module == "pyarrow" and alias.name == "dataset":
                    modules.add(bound)
                elif alias.name in _DATASETS:
                    bare |= local_names(tree, alias.name) - {alias.name} | {bound}
    return bare, modules


def _is_dataset(node: ast.expr, names: tuple[set[str], set[str]]) -> bool:
    bare, modules = names
    if isinstance(node, ast.Name):
        return node.id in bare
    if not isinstance(node, ast.Attribute) or node.attr not in _DATASETS:
        return False
    if node.attr == "ParquetDataset":
        return True
    base = node.value
    return (isinstance(base, ast.Name) and base.id in modules) or (
        isinstance(base, ast.Attribute) and base.attr == "dataset"
    )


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
        "import pyarrow.dataset as ds\nd = ds.dataset(path, format='parquet')\n",
        "import pyarrow.dataset as ds\nd = guarded(a, b, ds.dataset, path, format='parquet')\n",
        "from pyarrow.dataset import dataset as open_ds\nd = open_ds(path)\n",
        "from pyarrow.dataset import dataset\nagain = dataset\nd = guarded(a, again, path)\n",
        "from pyarrow import dataset as pads\nd = pads.dataset(path)\n",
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
        "import pyarrow.dataset as ds\nd = ds.dataset(path, format=PARQUET_IN_BATCHES)\n"
        "dataset = read()\ncon.register(name, dataset)\n"
    )
    assert unbounded_reads(source, OPENER[0]) == []


def test_the_dataset_format_does_not_pre_buffer() -> None:
    assert PARQUET_IN_BATCHES.default_fragment_scan_options.pre_buffer is False
