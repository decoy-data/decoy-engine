"""Every place that reaches for a source's path has said how it treats a folder of parts.

The walk finds, per function: a read of the `path` key of a mapping, a use of
`FILE_SOURCE_PATH_FIELDS`, and a `LazySource` or `ParquetFileSource` construction. Each site is
in `SITES` with one word, and each word has a named test. A path passed on under another name is
not followed.

- `reader`: goes through a builder, which reads the parts.
- `folder`: handles the folder itself.
- `refuses`: refuses a source with `parts`.
- `scratch`: a file the engine made.
- `other`: not a source descriptor.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).parents[3]
SRC = ROOT / "src" / "decoy_engine"
CONSTRUCTORS = {"LazySource", "ParquetFileSource"}

SITES: dict[tuple[str, str], str] = {
    ("profile/_declared_columns.py", "_descriptor_columns"): "reader",
    ("profile/_lazy_build.py", "_lazy_parquet"): "reader",
    ("profile/_lazy_build.py", "_resident_parquet"): "reader",
    ("profile/_lazy_build.py", "descriptor_path"): "reader",
    ("profile/_readers.py", "LazySource._profile_reader"): "reader",
    ("profile/_readers.py", "ParquetFileSource._lazy"): "reader",
    ("profiling/_scan_integrity.py", "_open_keys"): "reader",
    ("execution/capacity.py", "_resolved_config_copy"): "folder",
    ("profile/parts/_source.py", "PartsLazySource.reads"): "folder",
    ("profiling/_starter_targets.py", "_default_target"): "folder",
    ("profiling/_starter_targets.py", "allocate_targets"): "folder",
    ("profile/_lazy_csv.py", "CsvLazySource.from_descriptor"): "refuses",
    ("profile/_lazy_fixed_width.py", "FixedWidthLazySource.from_descriptor"): "refuses",
    ("profiling/scan_set.py", "_read_and_profile"): "refuses",
    ("profiling/scan_set.py", "_text_frames"): "refuses",
    ("subset/_api.py", "subset_inputs_from_config"): "refuses",
    ("declared_casting/_stream.py", "stage_typed_sources"): "scratch",
    ("execution/_isolated_worker.py", "_load_sources"): "scratch",
    ("execution/out_of_core/_stage.py", "MaskedKeyStager.source"): "scratch",
    ("config/_sources.py", "<module>"): "other",
    ("execution/out_of_core/_spill_estimate.py", "_config_target_dirs"): "other",
    ("execution/pipeline/_route_summary.py", "_is_declaration"): "other",
    ("signed_evidence/_statement.py", "_artifact"): "other",
}

PROOFS = {
    "reader": "tests/unit/profile/test_parts_config.py::test_both_builders_read_the_parts",
    "folder": "tests/unit/profile/test_parts_config.py::test_the_starter_target_is_beside_the_folder",
    "refuses": "tests/unit/profile/test_parts_config.py::test_standalone_subset_refuses_a_parts_source",
    "scratch": "tests/unit/execution/test_parts_routes.py::test_each_route_delivers_the_bytes_of_the_one_file",
    "other": "tests/sentry/source_config/test_source_path_choice.py::test_the_walk_sees_every_seeded_shape",
}


def sites(source: str) -> set[str]:
    """The functions of one module (`<module>` outside any) that reach for a source path."""
    found: set[str] = set()

    def walk(node: ast.AST, scope: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = child.name if scope == "<module>" else f"{scope}.{child.name}"
            if _reaches(child):
                found.add(scope)
            walk(child, inner)

    walk(ast.parse(source), "<module>")
    return found


def _is_path(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == "path"


def _reaches(node: ast.AST) -> bool:
    if isinstance(node, ast.Subscript):
        return isinstance(node.ctx, ast.Load) and _is_path(node.slice)
    if isinstance(node, ast.Name):
        return node.id == "FILE_SOURCE_PATH_FIELDS" and isinstance(node.ctx, ast.Load)
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    if name == "get":
        return bool(node.args) and _is_path(node.args[0])
    return name in CONSTRUCTORS


def _found() -> set[tuple[str, str]]:
    return {
        (path.relative_to(SRC).as_posix(), scope)
        for path in SRC.rglob("*.py")
        for scope in sites(path.read_text(encoding="utf-8"))
    }


def test_every_site_has_chosen() -> None:
    found = _found()
    assert not found - set(SITES), f"say how each treats a folder of parts: {found - set(SITES)}"
    assert not set(SITES) - found, f"no longer a site: {set(SITES) - found}"


def test_every_word_has_its_test() -> None:
    assert set(SITES.values()) <= set(PROOFS)
    for proof in PROOFS.values():
        path, name = proof.split("::")
        assert f"def {name}(" in (ROOT / path).read_text(encoding="utf-8"), proof


SEEDED = {
    "construct": 'def f(d):\n    return LazySource(Path(d["path"]))\n',
    "attribute": "def f(p):\n    return src.ParquetFileSource(p)\n",
    "subscript": 'def f(d):\n    return d["path"]\n',
    "get": 'def f(d):\n    return d.get("path")\n',
    "fields": "def f(d):\n    return [d[n] for n in FILE_SOURCE_PATH_FIELDS]\n",
}


def test_the_walk_sees_every_seeded_shape() -> None:
    for name, source in SEEDED.items():
        assert sites(source) == {"f"}, name
    assert sites('def f(d):\n    d["path"] = 1\n    return d["format"]\n') == set()
    assert sites('class A:\n    def f(self, d):\n        return d["path"]\n') == {"A.f"}
