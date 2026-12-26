"""Sentry: one writer of `executed_backend`, and only observed work reaches it (ROA E2).

A column's executed backend is what a lane saw run, never what the plan implies. By AST over
`src/decoy_engine`, two rules hold:

1. `record_observed` (in `execution/_operator_registry.py`) is the only function that sets an
   `executed_backend` key on a chunked-route, unified-slice or full-frame evidence entry. Any other
   dict literal, subscript store, `setdefault` or keyword that sets the key fails, whatever the
   value is (a plan field, an aliased constant, a literal). The sequential and out-of-core
   disposition entries call it with the backend they observed.
2. `record_observed` takes an `Observed` token (mypy), and no caller forwards a plain value to it:
   its second argument is `None`, a call, an `.observed` attribute or a conditional of those; never
   a name, another attribute such as `c.planned_backend` or a string. An `Observed` mint never
   takes a planned backend, and only the registry builds `Observed(...)` directly.
2b. A kernel step names its own backend: `StepResult(...)` is given a backend only inside
   `execution/native/_operator_step.py` and the `_operator_params.py` module that defines the type,
   and nowhere else is a backend constant passed to it.
3. `PANDAS_ORACLE` is named only where the oracle is observed or planned.
4. `NOT_OBSERVED` is defined in the vocabulary (`run_result/_backend_names.py`) and read only by the
   summary and its label word.
"""

from __future__ import annotations

import ast
from pathlib import Path

import decoy_engine

ROOT = Path(decoy_engine.__file__).parent
KEY = "executed_backend"
WRITER = ("execution/_operator_registry.py", "record_observed")
NAMING_SITES: dict[str, frozenset[str] | None] = {
    "run_result/_backend_names.py": None,
    "execution/pipeline/_route_summary.py": frozenset(
        {"_full_frame_backends", "_executed_backends"}
    ),
    "execution/work_order/commits.py": frozenset({"WorkOrderRun._note_backend"}),
    "execution/native/_chunked_evidence.py": frozenset({"_planned_backend"}),
}
ORACLE_NAME = "PANDAS_ORACLE"
ORACLE_WORD = "pandas_oracle"


def _scopes(tree: ast.Module):  # type: ignore[no-untyped-def]
    """Yield (node, enclosing function qualname) for every node."""

    def walk(node: ast.AST, scope: tuple[str, ...]):  # type: ignore[no-untyped-def]
        for child in ast.iter_child_nodes(node):
            inner = scope
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                inner = (*scope, child.name)
            yield child, ".".join(inner)
            yield from walk(child, inner)

    yield from walk(tree, ())


def key_writes(source: str) -> list[tuple[int, str]]:
    """(line, function) of each place that sets an `executed_backend` key."""
    out: list[tuple[int, str]] = []
    for node, scope in _scopes(ast.parse(source)):
        hit = False
        if isinstance(node, ast.Dict):
            hit = any(isinstance(k, ast.Constant) and k.value == KEY for k in node.keys)
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            hit = isinstance(node.slice, ast.Constant) and node.slice.value == KEY
        elif isinstance(node, ast.Call):
            hit = any(kw.arg == KEY for kw in node.keywords) or (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "setdefault"
                and bool(node.args)
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value == KEY
            )
        if hit:
            out.append((node.lineno, scope))  # type: ignore[attr-defined]
    return out


def _plain(node: ast.expr) -> bool:
    """Whether an argument is a plain value rather than an `Observed` or a call returning one."""
    if isinstance(node, ast.IfExp):
        return _plain(node.body) or _plain(node.orelse)
    if isinstance(node, ast.Constant):
        return node.value is not None
    if isinstance(node, ast.Attribute):
        return node.attr != "observed"
    return isinstance(node, ast.Name)


def _names_planned(node: ast.AST) -> bool:
    """Whether `planned_backend` is read anywhere in the expression."""
    if isinstance(node, ast.Attribute) and node.attr == "planned_backend":
        return True
    return any(_names_planned(c) for c in ast.iter_child_nodes(node))


def token_misuse(source: str, *, registry: bool = False) -> list[tuple[int, str]]:
    """(line, why) for each plain value handed to `record_observed`, each mint fed a planned
    backend and each direct `Observed(...)` outside the registry."""
    bad: list[tuple[int, str]] = []
    for node, _ in _scopes(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id == "record_observed" and len(node.args) == 2:
            if _plain(node.args[1]):
                bad.append((node.lineno, "plain value to record_observed"))
        elif isinstance(func, ast.Name) and func.id == "Observed" and not registry:
            bad.append((node.lineno, "Observed built outside the registry"))
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            if func.value.id == "Observed" and any(_names_planned(a) for a in node.args):
                bad.append((node.lineno, "planned backend minted as observed"))
    return bad


def _sources() -> dict[str, str]:
    return {
        p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(ROOT.rglob("*.py"))
    }


def test_only_the_one_writer_and_the_named_dispositions_set_the_key() -> None:
    allowed = {WRITER}
    bad = [
        f"{rel}:{line} in {scope or '<module>'}"
        for rel, text in _sources().items()
        for line, scope in key_writes(text)
        if (rel, scope) not in allowed
    ]
    assert not bad, "executed_backend set outside record_observed:\n" + "\n".join(bad)


def test_the_one_writer_still_writes() -> None:
    live = {(rel, scope) for rel, text in _sources().items() for _, scope in key_writes(text)}
    assert live == {WRITER}


def test_the_scanner_catches_a_plan_field_an_alias_and_a_subscript_store() -> None:
    seeded = {
        "plan field": 'def f(c):\n    return {"executed_backend": c.planned_backend}\n',
        "aliased constant": (
            'from m import PANDAS_ORACLE as P\ndef f():\n    return {"executed_backend": P}\n'
        ),
        "subscript": 'def f(entry, b):\n    entry["executed_backend"] = b\n',
        "setdefault": 'def f(entry, b):\n    entry.setdefault("executed_backend", b)\n',
        "keyword": "def f(b):\n    return dict(executed_backend=b)\n",
    }
    for name, source in seeded.items():
        assert key_writes(source), name
    assert not key_writes('def f(entry):\n    return entry.get("executed_backend")\n')


def _oracle_uses(tree: ast.Module) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node, scope in _scopes(tree):
        named = (
            (isinstance(node, ast.Name) and node.id == ORACLE_NAME)
            or (isinstance(node, ast.Attribute) and node.attr == ORACLE_NAME)
            or (isinstance(node, ast.Constant) and node.value == ORACLE_WORD)
        )
        if named:
            found.append((node.lineno, scope))  # type: ignore[attr-defined]
    return found


def test_pandas_oracle_is_named_only_where_it_is_observed_or_planned() -> None:
    bad: list[str] = []
    for rel, text in _sources().items():
        allowed = NAMING_SITES.get(rel, frozenset())
        for line, scope in _oracle_uses(ast.parse(text)):
            if rel in NAMING_SITES and allowed is None:
                continue
            if allowed is not None and scope in allowed:
                continue
            bad.append(f"{rel}:{line} in {scope or '<module>'}")
    assert not bad, "PANDAS_ORACLE named outside the observed or planned sites:\n" + "\n".join(bad)


NOT_OBSERVED_SITES = frozenset(
    {
        "run_result/_backend_names.py",
        "execution/pipeline/_route_plan.py",
        "execution/pipeline/_route_summary.py",
    }
)


def test_not_observed_is_named_only_by_the_vocabulary_and_the_summary_renderer() -> None:
    bad = []
    for rel, text in _sources().items():
        if rel in NOT_OBSERVED_SITES:
            continue
        for node, _ in _scopes(ast.parse(text)):
            if (isinstance(node, ast.Name) and node.id == "NOT_OBSERVED") or (
                isinstance(node, ast.Constant) and node.value == "not_observed"
            ):
                bad.append(f"{rel}:{node.lineno}")  # type: ignore[attr-defined]
    assert not bad, "NOT_OBSERVED named outside the summary renderer:\n" + "\n".join(bad)


def test_no_caller_forwards_a_plain_value_or_a_planned_backend_as_observed() -> None:
    bad = [
        f"{rel}:{line} {why}"
        for rel, text in _sources().items()
        for line, why in token_misuse(text, registry=rel == WRITER[0])
    ]
    assert not bad, "\n".join(bad)


def test_the_token_rules_catch_a_plan_field_an_alias_and_a_direct_build() -> None:
    seeded = {
        "plan field": "def f(e, c):\n    record_observed(e, c.planned_backend)\n",
        "aliased constant": "def f(e):\n    record_observed(e, P)\n",
        "string": 'def f(e):\n    record_observed(e, "pandas_oracle")\n',
        "conditional": "def f(e, c, ran):\n    record_observed(e, c.planned_backend if ran else None)\n",
        "mint of a plan field": (
            "def f(e, c):\n    record_observed(e, Observed.dispatched(c.planned_backend))\n"
        ),
        "direct build": "def f(e):\n    record_observed(e, Observed('x'))\n",
    }
    for name, source in seeded.items():
        assert token_misuse(source), name
    ok = "def f(e, b):\n    record_observed(e, Observed.dispatched(b) if b else None)\n"
    assert not token_misuse(ok)


STEP_WRITERS = frozenset(
    {"execution/native/_operator_step.py", "execution/native/_operator_params.py"}
)
BACKEND_CONSTANTS = frozenset(
    {"RUST_COMPANION", "RUST_POOL_SELECT", "ARROW_PYTHON", "PANDAS_ORACLE", "PYTHON_SCALAR"}
)


def step_backend_claims(source: str) -> list[int]:
    """Lines where `StepResult(...)` is handed a backend: a constant, a string or the keyword."""
    lines: list[int] = []
    for node, _ in _scopes(ast.parse(source)):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "StepResult"
        ):
            continue
        args = [*node.args[1:2], *(kw.value for kw in node.keywords if kw.arg == "backend")]
        for arg in args:
            names = {n.id for n in ast.walk(arg) if isinstance(n, ast.Name)} | {
                n.attr for n in ast.walk(arg) if isinstance(n, ast.Attribute)
            }
            if names & BACKEND_CONSTANTS or (
                isinstance(arg, ast.Constant) and isinstance(arg.value, str)
            ):
                lines.append(node.lineno)
    return lines


def test_only_the_kernel_step_names_a_backend_for_a_step_result() -> None:
    bad = [
        f"{rel}:{line}"
        for rel, text in _sources().items()
        if rel not in STEP_WRITERS
        for line in step_backend_claims(text)
    ]
    assert not bad, "StepResult given a backend outside the kernel step:\n" + "\n".join(bad)


def test_the_kernel_step_still_names_backends() -> None:
    assert step_backend_claims(_sources()["execution/native/_operator_step.py"])


def test_the_step_rule_catches_a_constant_a_string_and_a_keyword() -> None:
    for source in (
        "def f(o):\n    return StepResult(o, RUST_COMPANION)\n",
        "def f(o, r):\n    return StepResult(o, r.ARROW_PYTHON)\n",
        'def f(o):\n    return StepResult(o, "rust_companion")\n',
        "def f(o):\n    return StepResult(o, None, backend=RUST_POOL_SELECT)\n",
    ):
        assert step_backend_claims(source), source
    assert not step_backend_claims("def f(o, r):\n    return StepResult(o, r.backend)\n")
