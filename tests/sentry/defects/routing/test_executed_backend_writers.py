"""Sentry: one writer of `executed_backend`, and only observed work reaches it (ROA E2).

A column's executed backend is what a lane saw run, never what the plan implies. By AST over
`src/decoy_engine`, two rules hold:

1. `record_observed` (in `execution/_operator_registry.py`) is the only function that sets an
   `executed_backend` key on a chunked-route, unified-slice or full-frame evidence entry. Any other
   dict literal, subscript store, `setdefault` or keyword that sets the key fails, whatever the
   value is (a plan field, an aliased constant, a literal). The disposition entry builders of the
   sequential and out-of-core routes publish their own, more specific statements and are listed by
   name below; a new one must be added here on purpose.
2. `PANDAS_ORACLE` is named only where the oracle is observed or planned.
"""

from __future__ import annotations

import ast
from pathlib import Path

import decoy_engine

ROOT = Path(decoy_engine.__file__).parent
KEY = "executed_backend"
WRITER = ("execution/_operator_registry.py", "record_observed")
# The sequential and out-of-core disposition entries: one per native operator, each carrying the
# backend its own decision rule produced (`executed_backend(...)`, a fixed scalar or inherited word).
DISPOSITION_WRITERS: frozenset[tuple[str, str]] = frozenset(
    {
        ("execution/_sequential_native.py", "SeqNativeRun.prepare_table"),
        ("execution/_sequential_native_decisions.py", "ColumnDecision.entry"),
        ("execution/_sequential_native_decisions.py", "RemapRecord.entry"),
        ("execution/_sequential_native_ops.py", "_declined_entry"),
        ("execution/out_of_core/_bucket_native.py", "BucketColumnDecision.entry"),
        ("execution/out_of_core/_categorical_native.py", "CategoricalColumnDecision.entry"),
        ("execution/out_of_core/_faker_native.py", "FakerColumnDecision.entry"),
        ("execution/out_of_core/_fpe_native.py", "FpeColumnDecision.entry"),
        ("execution/out_of_core/_hash_run.py", "HashColumnDecision.entry"),
        ("execution/out_of_core/_hash_run.py", "_remap_entry"),
        ("execution/out_of_core/_text_mask_native.py", "TextMaskColumnDecision.entry"),
        ("execution/out_of_core/_text_redact_native.py", "TextRedactColumnDecision.entry"),
    }
)
NAMING_SITES: dict[str, frozenset[str] | None] = {
    "execution/_operator_registry.py": None,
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


def _sources() -> dict[str, str]:
    return {
        p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(ROOT.rglob("*.py"))
    }


def test_only_the_one_writer_and_the_named_dispositions_set_the_key() -> None:
    allowed = {WRITER, *DISPOSITION_WRITERS}
    bad = [
        f"{rel}:{line} in {scope or '<module>'}"
        for rel, text in _sources().items()
        for line, scope in key_writes(text)
        if (rel, scope) not in allowed
    ]
    assert not bad, "executed_backend set outside record_observed:\n" + "\n".join(bad)


def test_every_named_disposition_writer_still_writes() -> None:
    sources = _sources()
    live = {(rel, scope) for rel, text in sources.items() for _, scope in key_writes(text)}
    assert WRITER in live
    assert not DISPOSITION_WRITERS - live, "stale disposition writers"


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
