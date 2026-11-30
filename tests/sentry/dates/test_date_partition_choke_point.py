"""One choke point: a date primitive takes a `DatePartition`, and only date_preserve builds one.

The walk is over the source tree, so a new primitive or a hand-made partition fails here rather
than in a route test.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
OWNER = SRC / "transforms" / "date_preserve.py"

# (module path under src/decoy_engine, function) of every primitive that computes on dates.
PRIMITIVES = (
    ("execution/_strategies/_date_shift.py", "_shift_rows"),
    ("execution/_strategies/_date_shift.py", "_shift_dates"),
    ("execution/native/_date_shift_ext.py", "native_date_shift"),
    ("execution/native/_bucket_perturb_ext.py", "native_bucket_perturb"),
    ("transforms/bucket_perturb.py", "apply_bucket_perturb"),
    ("transforms/bucket_perturb.py", "apply_bucket_perturb_dates"),
)
# A parameter that would let a caller hand the primitive raw cells or its own range.
FORBIDDEN_PARAMS = {"series", "values", "source", "parsed", "date_format", "bucket", "low", "high"}
# Date arithmetic that is not a primitive above, with the reason it needs no partition.
ARITHMETIC_ALLOWLIST = {
    (
        "execution/_strategies/_date_shift.py",
        "_shift_zoned",
    ): "a zoned timestamp is shifted on its own typed path",
}


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _function(rel: str, name: str) -> ast.FunctionDef:
    for node in ast.walk(_tree(SRC / rel)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{rel}: {name} not found")


@pytest.mark.parametrize(("rel", "name"), PRIMITIVES)
def test_each_primitive_requires_a_keyword_only_partition(rel: str, name: str) -> None:
    args = _function(rel, name).args
    assert not args.args and not args.posonlyargs, "every parameter is keyword-only"
    names = [a.arg for a in args.kwonlyargs]
    assert "partition" in names
    index = names.index("partition")
    defaults = args.kw_defaults
    assert defaults[index] is None, "partition has no default"
    assert not FORBIDDEN_PARAMS & set(names)


def test_only_date_preserve_builds_a_partition() -> None:
    offenders = []
    for path in SRC.rglob("*.py"):
        if path == OWNER:
            continue
        for node in ast.walk(_tree(path)):
            if isinstance(node, ast.Call):
                func = node.func
                called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if called == "DatePartition":
                    offenders.append(str(path.relative_to(SRC)))
    assert offenders == []


def test_the_allowlist_names_real_functions() -> None:
    for rel, name in ARITHMETIC_ALLOWLIST:
        _function(rel, name)


# Date arithmetic outside the primitives: each helper is reached only from a primitive.
HELPERS = {
    ("execution/_strategies/_date_shift.py", "_shift_zoned"): "zoned shift, called by _shift_rows",
    ("execution/_strategies/_date_shift.py", "_shift_text"): "text path body of _shift_rows",
    (
        "execution/native/_bucket_perturb_ext.py",
        "_bucket_start_and_size",
    ): "bucket maths of the kernel",
    ("transforms/bucket_perturb.py", "_bucket_start_and_size"): "bucket maths of the oracle",
    ("transforms/bucket_perturb.py", "_perturb_date"): "per-date offset, called by the primitives",
}
_ARITHMETIC = {"timedelta", "to_timedelta", "Timedelta", "DateOffset"}
_PRIMITIVE_KEYS = set(PRIMITIVES)


def _scanned_modules() -> list[Path]:
    """The date-strategy modules: those importing date_preserve, plus the primitive files."""
    names = {Path(rel).name for rel, _ in PRIMITIVES}
    found = []
    for path in SRC.rglob("*.py"):
        text_tree = _tree(path)
        imports = any(
            isinstance(n, ast.ImportFrom) and (n.module or "").endswith("date_preserve")
            for n in ast.walk(text_tree)
        )
        if imports or path.name in names:
            found.append(path)
    return found


def test_date_arithmetic_lives_only_in_a_primitive_or_a_listed_helper() -> None:
    offenders = []
    for path in _scanned_modules():
        rel = str(path.relative_to(SRC))
        for node in ast.walk(_tree(path)):
            if not isinstance(node, ast.FunctionDef):
                continue
            uses = any(
                (isinstance(n, ast.Attribute) and n.attr in _ARITHMETIC)
                or (isinstance(n, ast.Name) and n.id in _ARITHMETIC)
                for n in ast.walk(node)
            )
            if uses and (rel, node.name) not in _PRIMITIVE_KEYS | set(HELPERS):
                offenders.append((rel, node.name))
    assert offenders == []


def test_every_helper_row_names_a_real_function() -> None:
    for rel, name in HELPERS:
        _function(rel, name)
