"""Sentry B (S5a-1c): the callers of the source date ingest guards are a fixed list.

An `ast` walk of `src/decoy_engine` resolves import aliases and collects every direct caller, by
(path, enclosing function), of five functions, and compares each set to a literal in both
directions. A new caller or a removed one fails. `reject_null_bearing_int` may be called only from
functions in `execution/_guards.py`, so the unified slice cannot bypass the one guard module.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.sentry._call_resolution import resolved_call_scopes

SRC = Path(__file__).parents[3] / "src" / "decoy_engine"

EXPECTED: dict[str, set[tuple[str, str]]] = {
    "run_chunk_ingest_guards": {
        ("execution/_pandas_adapter.py", "_run_into"),
        ("execution/_sequential.py", "run_sequential"),
        ("execution/native/_chunked_entry.py", "_guard"),
    },
    "check_ingest_dates": {
        ("execution/_guards.py", "run_chunk_ingest_guards"),
        ("execution/_guards.py", "load"),
        ("execution/_pipeline_context.py", "build_run_context"),
        ("execution/out_of_core/_preflight.py", "run_preflight"),
        ("execution/_unified_slice.py", "maybe_run_unified_slice"),
        ("execution/chunked/_oracle_step.py", "oracle_chunk_step"),
    },
    "date_read": {("execution/_transforms_prepare.py", "prepare_resident_transforms")},
    "resident_ingest_admits": {
        ("execution/_unified_slice_admission.py", "resident_contract_admission")
    },
}


def _callers(target: str, trees: dict[str, ast.Module]) -> set[tuple[str, str]]:
    return {
        (path, scope)
        for path, tree in trees.items()
        for scope in resolved_call_scopes(tree, target)
    }


@pytest.fixture(scope="module")
def trees() -> dict[str, ast.Module]:
    return {
        p.relative_to(SRC).as_posix(): ast.parse(p.read_text(encoding="utf-8"))
        for p in SRC.rglob("*.py")
    }


@pytest.mark.parametrize("target", EXPECTED)
def test_the_callers_are_exactly_the_named_set(target: str, trees: dict[str, ast.Module]) -> None:
    assert _callers(target, trees) == EXPECTED[target]


def test_the_null_bearing_integer_guard_is_called_only_inside_the_guard_module(
    trees: dict[str, ast.Module],
) -> None:
    paths = {p for p, _ in _callers("reject_null_bearing_int", trees)}
    assert paths == {"execution/_guards.py"}


def test_a_seeded_new_caller_and_a_seeded_removal_each_fail(trees: dict[str, ast.Module]) -> None:
    seeded = dict(trees)
    seeded["execution/_new.py"] = ast.parse("def go():\n    check_ingest_dates(p, s, r)\n")
    assert _callers("check_ingest_dates", seeded) != EXPECTED["check_ingest_dates"]
    seeded = dict(trees)
    del seeded["execution/chunked/_oracle_step.py"]
    assert _callers("check_ingest_dates", seeded) != EXPECTED["check_ingest_dates"]


def test_a_direct_guard_call_outside_the_guard_module_is_seen(trees: dict[str, ast.Module]) -> None:
    seeded = dict(trees)
    seeded["execution/_bypass.py"] = ast.parse(
        "from decoy_engine.execution._guards import reject_null_bearing_int as r\n"
        "def go():\n    r(p, s, g, h)\n"
    )
    assert "execution/_bypass.py" in {p for p, _ in _callers("reject_null_bearing_int", seeded)}
