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
