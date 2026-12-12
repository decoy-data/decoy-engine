"""Sentry: the REMAP key-pair choke point is the only way to a REMAP mint.

An orphan is minted from its raw child value, so the pair of key types must be judged first.
`remap_key_classes` judges every parent and returns a `RemapPairing`; both mints demand it. This
sentry keeps that shape: one constructor, a required first parameter on both mints, a frozen list
of the call sites that reach the mints, the three advisory early checks, and one matrix row per
public entry point that takes a relationship graph.
"""

from __future__ import annotations

import ast
import inspect
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy_engine"

CHOKE_MODULE = "internal/remap_pairing.py"
PAIRING_TYPE = "RemapPairing"
# Both mints take the proof as their first parameter, with no default.
MINTS = {
    "execution/_strategies/_orphan.py": "make_remap_fn",
    "execution/out_of_core/remap/_mint.py": "mint_remap_values",
}
# Every module that calls one of these, frozen. A new caller needs a reviewed row here.
CALL_SITES = {
    ("execution/_mixed_fk_bridge.py", "resolve_fk_keys"),
    ("execution/_pandas_adapter.py", "make_remap_fn"),
    ("execution/_pandas_adapter.py", "remap_pairing_of"),
    ("execution/_pandas_adapter.py", "resolve_fk_keys"),
    ("execution/out_of_core/_batch_join.py", "mint_remap_values"),
    ("execution/out_of_core/_stream_join.py", "mint_remap_values"),
    ("execution/out_of_core/remap/_mint.py", "remap_key_classes"),
    ("internal/remap_pairing.py", "remap_key_classes"),
}
GUARDED_CALLS = {name for _, name in CALL_SITES}
# The advisory early checks and where each runs. They only fail fast; the mints refuse alone.
EARLY_CHECKS = {"refuse_unpaired_remap_keys", "refuse_unpaired_remap_loader"}
EARLY_SITES = {
    ("execution/_pandas_adapter.py", "refuse_unpaired_remap_loader"),
    ("execution/out_of_core/_preflight.py", "refuse_unpaired_remap_keys"),
    ("execution/pipeline/_routing_facts.py", "refuse_unpaired_remap_keys"),
}
# One row per exported callable that takes a relationship graph: either driven by the entry tests
# (tests/unit/execution/test_remap_pairing_entries.py), or why it cannot reach a REMAP mint.
ENTRY_MATRIX: dict[str, str] = {
    "PandasExecutionAdapter.run": "driven: adapter.run",
    "PandasExecutionAdapter.run_sequential": "driven: adapter.run_sequential",
    "PandasExecutionAdapter.run_single": "delegates to run, which resolves through the choke",
    "PandasExecutionAdapter._dispatch_mask_node": "inner node of run; resolves through the choke",
    "ExecutionAdapter.run": "protocol declaration, no body",
    "StrategyContext.__init__": "data holder",
    "check_out_of_core_compatibility": "analysis only, mints nothing",
    "classify_job": "analysis only, mints nothing",
    "order_work": "analysis only, mints nothing",
}


def _calls(root: Path) -> Iterator[tuple[str, str]]:
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    yield rel, func.id
                elif isinstance(func, ast.Attribute):
                    yield rel, func.attr


def pairing_constructors(root: Path) -> set[str]:
    return {rel for rel, name in _calls(root) if name == PAIRING_TYPE}


def first_parameter_problems(root: Path) -> list[str]:
    problems: list[str] = []
    for rel, name in MINTS.items():
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        fns = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
        if len(fns) != 1:
            problems.append(f"{rel}: expected one {name}, found {len(fns)}")
            continue
        args = fns[0].args
        if not args.args or args.args[0].arg != "pairing":
            problems.append(f"{rel}: {name} must take `pairing` first")
        if args.defaults:
            problems.append(f"{rel}: {name} must not default a positional parameter")
    return problems


def call_sites(root: Path) -> set[tuple[str, str]]:
    return {(rel, name) for rel, name in _calls(root) if name in GUARDED_CALLS}


def early_sites(root: Path) -> set[tuple[str, str]]:
    return {(rel, n) for rel, n in _calls(root) if n in EARLY_CHECKS and rel != CHOKE_MODULE}


def entry_points() -> set[str]:
    import decoy_engine.execution as execution

    found: set[str] = set()
    for name in execution.__all__:
        obj = getattr(execution, name, None)
        if inspect.isfunction(obj) and "relationship_graph" in inspect.signature(obj).parameters:
            found.add(name)
        elif inspect.isclass(obj):
            for method, fn in inspect.getmembers(obj, inspect.isfunction):
                try:
                    params = inspect.signature(fn).parameters
                except (TypeError, ValueError):
                    continue
                if "relationship_graph" in params:
                    found.add(f"{name}.{method}")
    return found


def test_the_pairing_is_built_only_by_the_choke_point() -> None:
    assert pairing_constructors(SRC) == {CHOKE_MODULE}


def test_both_mints_take_the_pairing_first_without_a_default() -> None:
    assert first_parameter_problems(SRC) == []


def test_the_call_sites_reaching_the_mints_are_the_frozen_list() -> None:
    assert call_sites(SRC) == CALL_SITES


def test_the_early_checks_run_at_exactly_the_three_sites() -> None:
    assert early_sites(SRC) == EARLY_SITES


def test_every_entry_point_with_a_graph_has_a_matrix_row() -> None:
    assert entry_points() == set(ENTRY_MATRIX)


# --- meta-tests: a seeded violation turns each guard red -----------------------------------------


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return tmp_path


def test_a_pairing_built_elsewhere_is_seen(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {
            CHOKE_MODULE: "RemapPairing(1)\n",
            "execution/out_of_core/_batch_join.py": "RemapPairing(2)\n",
        },
    )
    assert pairing_constructors(root) == {CHOKE_MODULE, "execution/out_of_core/_batch_join.py"}


@pytest.mark.parametrize("signature", ["pairing=None, keys=()", "keys, pairing", "keys"])
def test_a_mint_without_a_required_first_pairing_is_seen(tmp_path: Path, signature: str) -> None:
    first = next(iter(MINTS))
    files = {
        rel: f"def {name}({signature if rel == first else 'pairing, keys'}): ...\n"
        for rel, name in MINTS.items()
    }
    assert first_parameter_problems(_tree(tmp_path, files))


def test_a_hand_written_remap_fn_in_a_new_module_is_seen(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"execution/_new_route.py": "resolve_fk_keys(k, m, e, remap_fn=f)\n"})
    assert call_sites(root) == {("execution/_new_route.py", "resolve_fk_keys")}
    assert call_sites(root) != CALL_SITES


def test_an_early_check_at_a_new_site_is_seen(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"execution/_new_route.py": "refuse_unpaired_remap_keys(edges, s)\n"})
    assert early_sites(root) == {("execution/_new_route.py", "refuse_unpaired_remap_keys")}
