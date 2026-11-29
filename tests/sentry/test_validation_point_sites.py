"""Validators judge a run at one validation point, and the cast seal waits for that verdict.

Walks the syntax tree of every module under `execution/` and `declared_casting/` and counts each
call that feeds the validation session, seals the declared-casting quarantine, or looks a source
up for the session, keyed by (module, receiver.call, enclosing function). The count must equal
`SITES` exactly: a new site anywhere fails, and so does a listed site that moved or went away.

A table is fed through `judge_table` or a pair feed, and the run is judged and then sealed by
`judge_then_seal`, the only caller of `cast_run.finish()`. The physical shadow route judges its
resident outputs on its own lane (`enforce_validators`). `resolver.observe`
in the chunked output sink is the type resolver, not the session; it is listed so a session call
of the same name still shows up as a new site.

The session never looks a source up itself, so the lookup calls (`bind_sources`,
`complete_resident`, `observe_source_batches`, the session's `tee_reader`) and the helpers built
on them have no site at all. The post-scan gate's own `tee_reader` stays: it is the gate's reader
tee, not a source the session pairs.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "decoy_engine"
ROOTS = ("execution", "declared_casting")

# Calls that feed the session or look a source up for it, by attribute or bare name.
_FEEDS = frozenset({"observe", "observe_pair", "observe_unobserved"})
_LOOKUPS = frozenset({"bind_sources", "complete_resident", "observe_source_batches", "tee_reader"})
_HELPERS = frozenset({"seal_evidence", "close_resident_validation", "paired_session"})
_WATCHED = _FEEDS | _LOOKUPS | _HELPERS

SITES: dict[tuple[str, str, str], int] = {
    ("execution/pipeline/_validation_point.py", "cast_run.finish", "judge_then_seal"): 1,
    ("execution/pipeline/_validation_point.py", "session.observe", "judge_table"): 1,
    ("execution/pipeline/_validation_point.py", "session.observe_unobserved", "judge_then_seal"): 1,
    ("execution/pipeline/_validation_point.py", "self.session.observe_pair", "add"): 1,
    (
        "execution/physical/_shadow_generation.py",
        "session.observe_unobserved",
        "enforce_validators",
    ): 1,
    ("execution/_chunked_output_sink.py", "resolver.observe", "_hold_back"): 1,
    ("execution/_chunked_output_sink.py", "resolver.observe", "_row_group_batches"): 1,
    ("execution/_pipeline_route_dispatch.py", "tee_reader", "execute_sequential_route"): 1,
    ("execution/pipeline/post_scan/_gate.py", "gate.tee_reader", "tee_reader"): 1,
}


def _receiver(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_receiver(node.value)}.{node.attr}"
    return "<expr>"


def _call_kind(call: ast.Call) -> str | None:
    """`receiver.name` for a watched call, or None. `finish` counts only on a cast run."""
    func = call.func
    if isinstance(func, ast.Name):
        return func.id if func.id in _WATCHED else None
    if not isinstance(func, ast.Attribute):
        return None
    receiver = _receiver(func.value)
    if func.attr in _WATCHED or (func.attr == "finish" and receiver.endswith("cast_run")):
        return f"{receiver}.{func.attr}"
    return None


def sites(source: str) -> Counter[tuple[str, str]]:
    """Each watched call in `source`, counted by (kind, innermost enclosing function or class)."""
    tree = ast.parse(source)
    scopes = [
        (node.lineno, node.end_lineno or node.lineno, node.name)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    ]
    found: Counter[tuple[str, str]] = Counter()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or (kind := _call_kind(node)) is None:
            continue
        enclosing = [s for s in scopes if s[0] <= node.lineno <= s[1]]
        name = min(enclosing, key=lambda s: s[1] - s[0])[2] if enclosing else "<module>"
        found[(kind, name)] += 1
    return found


def _scan() -> Counter[tuple[str, str, str]]:
    hits: Counter[tuple[str, str, str]] = Counter()
    for root in ROOTS:
        for path in sorted((SRC / root).rglob("*.py")):
            rel = str(path.relative_to(SRC))
            for (kind, name), n in sites(path.read_text()).items():
                hits[(rel, kind, name)] += n
    return hits


def test_validation_and_seal_sites_match_the_allowlist() -> None:
    assert dict(_scan()) == SITES


def test_the_walk_sees_a_seeded_bypass() -> None:
    seeded = (
        "def _commit(cast_run, session, outputs):\n"
        "    session.observe('t', outputs['t'])\n"
        "    cast_run.finish()\n"
        "    session.bind_sources({})\n"
        "    seal_evidence(cast_run, {})\n"
    )
    assert sites(seeded) == Counter(
        {
            ("session.observe", "_commit"): 1,
            ("cast_run.finish", "_commit"): 1,
            ("session.bind_sources", "_commit"): 1,
            ("seal_evidence", "_commit"): 1,
        }
    )
    assert sites("def f(sorter):\n    sorter.finish()\n") == Counter()


def test_the_session_has_no_source_lookup() -> None:
    import decoy_engine.validators as validators
    from decoy_engine.validators import ValidationSession

    for gone in ("bind_sources", "tee_reader", "complete_resident", "observe_source_batches"):
        assert not hasattr(ValidationSession, gone), gone
    for gone in ("close_resident_validation", "paired_session"):
        assert not hasattr(validators, gone), gone
