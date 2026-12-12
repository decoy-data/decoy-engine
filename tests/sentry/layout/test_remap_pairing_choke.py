"""Sentry: every REMAP producer judges its key pair through the one choke point.

An orphan is minted from its raw child value, so the pair of key types must be judged first.
`remap_key_classes` judges every parent and returns a `RemapPairing`; both mints demand it. There
are three producers (the pandas join, the out-of-core joiners, the chunked self-mask gate) and no
early check. The registry in `tests/_remap_pairing.py` names each producer's judge site and each
operation that can reach one; this file keeps the registry and the tree in step.
"""

from __future__ import annotations

import ast
import importlib
import inspect
from pathlib import Path

import pytest

from tests._remap_pairing import (
    EXTRA_OPERATIONS,
    GUARDED_NAMES,
    OPERATIONS,
    PRODUCERS,
)

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy_engine"

CHOKE_MODULE = "internal/remap_pairing.py"
PAIRING_TYPE = "RemapPairing"
# Both mints take the proof as their first parameter, with no default.
MINTS = {
    "execution/_strategies/_orphan.py": "make_remap_fn",
    "execution/out_of_core/remap/_mint.py": "mint_remap_values",
}
# Every module that mentions a guarded name, frozen. A new mention needs a reviewed row here.
MENTIONS = {
    ("execution/_chunked_fk_edge_checks.py", "remap_key_classes"),
    ("execution/_fk_keys.py", "RemapPairing"),
    ("execution/_fk_keys.py", "remap_key_classes"),
    ("execution/_fk_keys.py", "remap_pairing_of"),
    ("execution/_mixed_fk_bridge.py", "resolve_fk_keys"),
    ("execution/_pandas_adapter.py", "make_remap_fn"),
    ("execution/_pandas_adapter.py", "remap_pairing_of"),
    ("execution/_pandas_adapter.py", "resolve_fk_keys"),
    ("execution/_strategies/_orphan.py", "RemapPairing"),
    ("execution/_strategies/_orphan.py", "resolve_fk_keys"),
    ("execution/out_of_core/_batch_join.py", "RemapPairing"),
    ("execution/out_of_core/_batch_join.py", "mint_remap_values"),
    ("execution/out_of_core/_batch_join.py", "relation_pairing"),
    ("execution/out_of_core/_stream_join.py", "mint_remap_values"),
    ("execution/out_of_core/_stream_join.py", "relation_pairing"),
    ("execution/out_of_core/remap/_mint.py", "RemapPairing"),
    ("execution/out_of_core/remap/_mint.py", "remap_key_classes"),
    ("internal/remap_pairing.py", "RemapPairing"),
    ("internal/remap_pairing.py", "remap_key_classes"),
}
GONE_NAMES = ("refuse_unpaired_remap_keys", "refuse_unpaired_remap_loader")
# Parameter names that mark a callable as one that can run a job.
JOB_PARAMS = {"config", "relationship_graph", "edge"}
EXPORTING_PACKAGES = (
    "decoy_engine.execution",
    "decoy_engine.execution.out_of_core",
    "decoy_engine.execution.native",
)


def mentions(root: Path) -> set[tuple[str, str]]:
    """Every `(module, guarded name)` the tree mentions: an import under any alias, an attribute
    access or a bare name. An alias (`import make_remap_fn as m`) is caught at the import."""
    found: set[tuple[str, str]] = set()
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                found.update((rel, a.name) for a in node.names if a.name in GUARDED_NAMES)
            elif isinstance(node, ast.Attribute) and node.attr in GUARDED_NAMES:
                found.add((rel, node.attr))
            elif isinstance(node, ast.Name) and node.id in GUARDED_NAMES:
                found.add((rel, node.id))
    return found


def pairing_constructors(root: Path) -> set[str]:
    found: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name == PAIRING_TYPE:
                    found.add(path.relative_to(root).as_posix())
    return found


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


def _function(tree: ast.Module, qualified: str) -> ast.FunctionDef | None:
    scope: list[ast.stmt] = tree.body
    *classes, name = qualified.split(".")
    for cls in classes:
        match = [n for n in scope if isinstance(n, ast.ClassDef) and n.name == cls]
        if not match:
            return None
        scope = match[0].body
    found = [n for n in scope if isinstance(n, ast.FunctionDef) and n.name == name]
    return found[0] if found else None


def judge_site_problems(
    root: Path, producers: dict[str, tuple[tuple[str, str, str], ...]]
) -> list[str]:
    """Each producer's judge site must call its judge callee, whatever local alias it imported."""
    problems: list[str] = []
    for producer, sites in producers.items():
        for rel, qualified, callee in sites:
            tree = ast.parse((root / rel).read_text(encoding="utf-8"))
            aliases = {
                a.asname or a.name: a.name
                for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom)
                for a in n.names
            }
            fn = _function(tree, qualified)
            called = set()
            for node in ast.walk(fn) if fn else ():
                if isinstance(node, ast.Call):
                    func = node.func
                    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                    called.add(aliases.get(name, name))
            if fn is None or callee not in called:
                problems.append(f"{producer}: {rel}::{qualified} does not call {callee}")
    return problems


def selected_operations() -> set[str]:
    """Every function, and every public method or `__init__`, exported by the execution packages
    whose signature takes a config, a relationship graph or an edge."""
    found: set[str] = set()
    for package in EXPORTING_PACKAGES:
        module = importlib.import_module(package)
        prefix = package.removeprefix("decoy_engine.")
        for name in module.__all__:
            obj = getattr(module, name, None)
            if inspect.isfunction(obj):
                if _takes_job_params(obj):
                    found.add(f"{prefix}.{name}")
            elif inspect.isclass(obj):
                for method, fn in inspect.getmembers(obj, inspect.isfunction):
                    if (not method.startswith("_") or method == "__init__") and _takes_job_params(
                        fn
                    ):
                        found.add(f"{prefix}.{name}.{method}")
    return found


def _takes_job_params(fn: object) -> bool:
    try:
        return bool(JOB_PARAMS & set(inspect.signature(fn).parameters))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def operation_problems(
    operations: dict[str, tuple[object, ...]], producers: set[str], tests_root: Path
) -> list[str]:
    problems: list[str] = []
    for name, row in operations.items():
        kind = row[0]
        if kind == "produces":
            _, names, covering = row  # type: ignore[misc]
            problems += [f"{name}: unknown producer {p}" for p in names if p not in producers]
            for ref in covering:  # type: ignore[attr-defined]
                path, _, test = str(ref).partition("::")
                file = tests_root / path
                if not file.exists() or f"def {test}(" not in file.read_text(encoding="utf-8"):
                    problems.append(f"{name}: covering test {ref} not found")
        elif kind == "delegates":
            if row[1] not in operations:
                problems.append(f"{name}: delegates to unknown row {row[1]}")
        elif kind != "none":
            problems.append(f"{name}: unknown kind {kind}")
    return problems


def test_the_pairing_is_built_only_by_the_choke_point() -> None:
    assert pairing_constructors(SRC) == {CHOKE_MODULE}


def test_both_mints_take_the_pairing_first_without_a_default() -> None:
    assert first_parameter_problems(SRC) == []


def test_the_modules_mentioning_the_guarded_names_are_the_frozen_list() -> None:
    assert mentions(SRC) == MENTIONS


def test_every_producer_judges_through_the_choke() -> None:
    assert judge_site_problems(SRC, PRODUCERS) == []


def test_every_operation_that_can_run_a_job_has_a_row() -> None:
    assert selected_operations() == set(OPERATIONS) - EXTRA_OPERATIONS


def test_the_operation_rows_name_real_producers_and_covering_tests() -> None:
    assert operation_problems(OPERATIONS, set(PRODUCERS), ROOT) == []


def test_every_producer_is_reachable_from_a_covered_operation() -> None:
    covered = {p for row in OPERATIONS.values() if row[0] == "produces" for p in row[1]}  # type: ignore[misc]
    assert covered == set(PRODUCERS)


def test_the_early_checks_are_gone() -> None:
    hits = [
        f"{p.relative_to(SRC)}: {name}"
        for p in sorted(SRC.rglob("*.py"))
        for name in GONE_NAMES
        if name in p.read_text(encoding="utf-8")
    ]
    assert hits == []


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


@pytest.mark.parametrize(
    "source",
    [
        "from decoy_engine.execution._strategies._orphan import make_remap_fn as m\nm(p)\n",
        "import decoy_engine.execution._strategies._orphan as o\no.make_remap_fn(p)\n",
        "make_remap_fn(p)\n",
    ],
)
def test_a_new_producer_in_a_new_module_is_seen_under_any_spelling(
    tmp_path: Path, source: str
) -> None:
    root = _tree(tmp_path, {"execution/_new_route.py": source})
    assert mentions(root) == {("execution/_new_route.py", "make_remap_fn")}
    assert mentions(root) != MENTIONS


def test_a_judge_site_that_stops_judging_is_seen(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"execution/_site.py": "def site():\n    return 1\n"})
    producers = {"p": (("execution/_site.py", "site", "remap_key_classes"),)}
    assert judge_site_problems(root, producers)


def test_a_judge_site_that_calls_through_an_alias_passes(tmp_path: Path) -> None:
    source = "from x import remap_key_classes as judge\ndef site():\n    judge()\n"
    root = _tree(tmp_path, {"execution/_site.py": source})
    producers = {"p": (("execution/_site.py", "site", "remap_key_classes"),)}
    assert judge_site_problems(root, producers) == []


def test_a_new_exported_operation_without_a_row_is_seen() -> None:
    assert selected_operations() | {"execution.run_x"} != set(OPERATIONS) - EXTRA_OPERATIONS


def test_a_row_naming_an_unknown_producer_is_seen(tmp_path: Path) -> None:
    rows = {"a": ("produces", ("nope",), ())}
    assert operation_problems(rows, set(PRODUCERS), tmp_path)
