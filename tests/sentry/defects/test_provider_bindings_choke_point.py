"""GEO-KEEP G2: every run entry judges provider bindings with its registry, before routing.

`admit_provider_bindings` (`plan/checks/_provider_bindings.py`) is the one place that decides,
with the caller's registry, whether a column's provider is a composite: the lone-column refusal
and the keep-group scan. A run entry that skipped it would let an FK child keep its source key,
so this sentry checks by AST:

1. Every function that calls `refuse_unchecked_route` (each direct route entry) also calls
   `admit_provider_bindings`, and so does `build_run_context` (the `run_pipeline` and
   `explain_pipeline` spine).
2. `admit_provider_bindings` is called from exactly the listed functions.
3. `check_composite_keep` is called only from `admit_provider_bindings`, so no caller can run the
   keep rules without the registry-aware lone-column rule, or with a guessed registry.

The meta-test removes the call from one entry and requires the scan to see it.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy_engine"
ADMIT = "admit_provider_bindings"
ROUTE_GUARD = "refuse_unchecked_route"
KEEP = "check_composite_keep"
ADMIT_FILE = "plan/checks/_provider_bindings.py"
SPINE = ("execution/_pipeline_context.py", "build_run_context")
CALLERS = frozenset(
    {
        SPINE,
        ("plan/_compile.py", "run_config_only_checks"),
        ("execution/_chunked.py", "run_mask_pipeline_chunked"),
        ("execution/_sequential.py", "run_sequential"),
        ("execution/native/_chunked_entry.py", "run_mask_chunked"),
        ("execution/native/_dispatch.py", "run_native_or_oracle_chunked"),
        ("execution/out_of_core/_runner.py", "run_fk_out_of_core"),
    }
)


def _callees(fn: ast.AST) -> set[str]:
    names = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            names.add(f.id if isinstance(f, ast.Name) else getattr(f, "attr", ""))
    return names


def _functions(tree: ast.AST) -> list[tuple[str, set[str]]]:
    """(name, callees) of every function; a nested def's calls also count for its outer one."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found.append((node.name, _callees(node)))
    return found


def _scan(sources: dict[str, str]) -> list[str]:
    problems = []
    admit_callers = set()
    for rel, text in sources.items():
        for name, callees in _functions(ast.parse(text)):
            if ADMIT in callees:
                admit_callers.add((rel, name))
            if ROUTE_GUARD in callees and ADMIT not in callees:
                problems.append(f"{rel}::{name} routes without {ADMIT}")
            if KEEP in callees and (rel, name) != (ADMIT_FILE, ADMIT):
                problems.append(f"{rel}::{name} calls {KEEP} outside {ADMIT}")
    for rel, name in sorted(CALLERS - admit_callers):
        problems.append(f"{rel}::{name} no longer calls {ADMIT}")
    for rel, name in sorted(admit_callers - CALLERS):
        problems.append(f"{rel}::{name} calls {ADMIT} but is not listed")
    return problems


def _sources() -> dict[str, str]:
    return {p.relative_to(SRC).as_posix(): p.read_text(encoding="utf-8") for p in SRC.rglob("*.py")}


def test_every_run_entry_admits_provider_bindings() -> None:
    assert _scan(_sources()) == []


def test_the_scan_sees_an_entry_that_skips_the_check() -> None:
    sources = _sources()
    rel = "execution/_sequential.py"
    sources[rel] = sources[rel].replace(f"{ADMIT}(config, registry)", "None")
    assert f"{rel}::run_sequential routes without {ADMIT}" in _scan(sources)
