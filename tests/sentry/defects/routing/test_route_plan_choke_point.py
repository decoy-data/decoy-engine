"""Sentry: one writer of the route-plan blocks, one lane rule, one route-name map (ROA E1).

Plan: docs/plans/2026-12-14-route-output-agree.md, section 4.7. A reader that rebuilds a route or a
lane from the decision or the metrics can disagree with the plan, which is the defect this slice
removes. Three rules, by AST over `src/decoy_engine`:

1. only `execution/pipeline/_route_plan.py` stores `execution_plan` or `route_plan` into metrics;
2. the progress `route` event takes its lane from `planned_lane`, and only `_route_plan.py`
   reads the lane that ran (`auto_chunk["lane"]`);
3. no dict literal outside `run_result/_route_names.py` maps `auto_chunk` to a route name.
"""

from __future__ import annotations

import ast
from pathlib import Path

import decoy_engine

ROOT = Path(decoy_engine.__file__).parent
PLAN_MODULE = "execution/pipeline/_route_plan.py"
NAMES_MODULE = "run_result/_route_names.py"
BLOCKS = frozenset({"execution_plan", "route_plan"})


def _modules() -> dict[str, ast.Module]:
    return {
        path.relative_to(ROOT).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
        for path in sorted(ROOT.rglob("*.py"))
    }


def _const(node: ast.AST) -> object:
    return node.value if isinstance(node, ast.Constant) else None


def block_stores(tree: ast.AST) -> list[int]:
    """Lines that store a route-plan block: `m["execution_plan"] = ...`, `setdefault(...)`, `|=`."""
    lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            if _const(node.slice) in BLOCKS:
                lines.append(node.lineno)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"setdefault", "update"} and node.args:
                if _const(node.args[0]) in BLOCKS:
                    lines.append(node.lineno)
    return lines


def lane_reads(tree: ast.AST) -> list[int]:
    """Lines that read a `"lane"` key: `x["lane"]` or `x.get("lane")`."""
    lines: list[int] = []
    for node in ast.walk(tree):
        is_index = (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Load)
            and _const(node.slice) == "lane"
        )
        is_get = (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and bool(node.args)
            and _const(node.args[0]) == "lane"
        )
        if is_index or is_get:
            lines.append(node.lineno)
    return lines


def unplanned_route_events(tree: ast.AST) -> list[int]:
    """Lines of a `.route(..., lane=X)` call where X is not a `planned_lane(...)` call."""
    lines: list[int] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "route":
            continue
        for kw in node.keywords:
            if kw.arg != "lane":
                continue
            value = kw.value
            named = isinstance(value, ast.Call) and (
                getattr(value.func, "id", None) == "planned_lane"
                or getattr(value.func, "attr", None) == "planned_lane"
            )
            if not named:
                lines.append(node.lineno)
    return lines


def auto_chunk_name_maps(tree: ast.AST) -> list[int]:
    """Lines of a dict literal that maps the `auto_chunk` key to a string constant."""
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=True):
            if _const(key) == "auto_chunk" and isinstance(_const(value), str):
                lines.append(node.lineno)
    return lines


def _offenders(rule, *, allowed: frozenset[str]) -> list[str]:
    return [
        f"{rel}:{line}"
        for rel, tree in _modules().items()
        if rel not in allowed
        for line in rule(tree)
    ]


def test_only_the_plan_module_writes_the_route_plan_blocks() -> None:
    assert _offenders(block_stores, allowed=frozenset({PLAN_MODULE})) == []
    assert block_stores(_modules()[PLAN_MODULE]), "the plan module must be the writer"


def test_the_lane_that_ran_has_one_reader() -> None:
    assert _offenders(lane_reads, allowed=frozenset({PLAN_MODULE})) == []


def test_the_progress_route_event_takes_its_lane_from_the_plan() -> None:
    assert _offenders(unplanned_route_events, allowed=frozenset()) == []


def test_no_second_route_name_map() -> None:
    assert _offenders(auto_chunk_name_maps, allowed=frozenset({NAMES_MODULE})) == []


def test_the_rules_see_a_seeded_violation() -> None:
    """Each rule flags the shape it names, so a green sentry is not a blind one."""
    store = ast.parse('m["execution_plan"] = {}\nm.setdefault("route_plan", {})')
    assert block_stores(store) == [1, 2]
    read = ast.parse('a = x["lane"]\nb = y.get("lane")')
    assert lane_reads(read) == [1, 2]
    event = ast.parse(
        "channel.route(r, lane=decision.mode)\nchannel.route(r, lane=planned_lane(d))"
    )
    assert unplanned_route_events(event) == [1]
    mapping = ast.parse('m = {"auto_chunk": "chunked"}')
    assert auto_chunk_name_maps(mapping) == [1]
