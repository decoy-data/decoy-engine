"""24zj W0b: every name on the engine root has one recorded reason, and the reason is checkable.

The registry is `tests/sentry/baselines/root-surface.json`, a ratchet baseline: a new root name
needs a row here and a dated owner `approved_growth` decision in `sentry_registry.toml`. A
removal drops the row with no approval.
"""

from __future__ import annotations

import functools
import importlib
import inspect
import json
import subprocess
import sys
from pathlib import Path

import pytest

import decoy_engine
from tests.sentry.layout import section
from tests.sentry.release import _root_surface as rs
from tests.sentry.release import _type_closure as tc

CONTRACT = (Path(__file__).resolve().parents[3] / "docs" / "compatibility-contract.md").read_text(
    encoding="utf-8"
)
KEPT_KINDS = rs.KEPT_KINDS


def test_root_surface_has_a_reason_per_name() -> None:
    """AT-b1: a name added to the root with no row, or a row that outlives its name, fails."""
    rows, public = set(rs.root_surface()), set(decoy_engine.__all__)
    assert rows == public, (
        f"root names with no reason row: {sorted(public - rows)}; "
        f"rows with no root name: {sorted(rows - public)}"
    )


def test_root_attributes_equal_all() -> None:
    """AT-b2: a public binding on the root that is missing from `__all__` is the F9 pattern."""
    bound = {
        n
        for n in dir(decoy_engine)
        if not n.startswith("_") and not inspect.ismodule(getattr(decoy_engine, n))
    }
    public = set(decoy_engine.__all__)
    assert bound == public, (
        f"bound but not in __all__: {sorted(bound - public)}; "
        f"in __all__ but not bound: {sorted(public - bound)}"
    )


@pytest.mark.parametrize(
    "reason",
    [
        "cli:src/decoy/cli/run/_execute.py imported at src/decoy/cli/run/_execute.py:202",
        "platform:api/jobs/v2_runner.py imported at api/jobs/v2_runner.py:396",
        "type-of:decoy_engine.config._post_scan.PostScanConfig field type",
        "type-of:ProviderRegistry field in the type closure",
        "contract:§3.1 run-result write model",
        "pairs-with:profile_columns the one redacting writer",
        "pending:W2 moves to decoy_engine.sdk, which keeps it",
    ],
)
def test_parse_basis_accepts_the_grammar(reason: str) -> None:
    basis = rs.parse_basis(reason)
    assert basis.kind == reason.split(":", 1)[0]
    assert basis.target


@pytest.mark.parametrize(
    "reason",
    [
        "consumer:src/decoy/api.py imported at src/decoy/api.py:1",
        "cli:api/jobs/x.py wrong tree for the kind",
        "platform:src/decoy/api.py wrong tree for the kind",
        "contract:§9.1 no such contract section here",
        "pending:W1 slice outside the W2 to W7 range",
        "pending:W8 slice outside the W2 to W7 range",
        "pairs-with: empty target after the kind",
        "type-of:pathlib.Path a dotted target outside decoy_engine",
        "cli:src/decoy/jobs/.py no filename stem before the suffix",
        "platform:api/jobs/.py no filename stem before the suffix",
        "cli:src/decoy/api.py",
        "no basis token at all in this reason text",
        "",
    ],
)
def test_parse_basis_refuses_what_is_outside_the_grammar(reason: str) -> None:
    with pytest.raises(ValueError):
        rs.parse_basis(reason)


def _resolves(target: str) -> bool:
    if "." not in target:
        return target in decoy_engine.__all__
    module, _, attr = target.rpartition(".")
    try:
        return hasattr(importlib.import_module(module), attr)
    except ImportError:
        return False


def test_every_reason_has_a_valid_basis() -> None:
    """AT-b3: every reason parses, and what it names exists."""
    raw = rs.raw_reasons()
    assert raw, "the registry is empty"
    bases: dict[str, rs.Basis] = {}
    problems: list[str] = []
    for name, reason in raw.items():
        try:
            bases[name] = rs.parse_basis(reason)
        except ValueError as exc:
            problems.append(f"{name}: {exc}")
    for name, basis in bases.items():
        if basis.kind == "type-of" and not _resolves(basis.target):
            problems.append(f"{name}: type-of target {basis.target} does not resolve")
        if basis.kind == "pairs-with":
            partner = bases.get(basis.target)
            if partner is None or partner.kind in {"pending", "pairs-with"}:
                problems.append(f"{name}: pairs-with target {basis.target} is not a kept root name")
    assert not problems, "\n".join(problems)


def _contract_section(number: str) -> str:
    prefix = f"### {number} "
    heading = next(line for line in CONTRACT.splitlines() if line.startswith(prefix))
    return section(CONTRACT, heading)


def test_contract_reasons_are_named_in_their_section() -> None:
    """AT-b4: a `contract:` reason must cite a section that names the object in backticks."""
    missing = [
        f"{name} is not named as `{name}` in contract {basis.target[1:]}"
        for name, basis in rs.root_surface().items()
        if basis.kind == "contract" and f"`{name}`" not in _contract_section(basis.target[1:])
    ]
    assert not missing, "\n".join(missing)


def test_kept_starts_are_the_root_objects_of_kept_names() -> None:
    starts = rs.kept_starts()
    expected = {n for n, b in rs.root_surface().items() if b.kind in KEPT_KINDS}
    assert starts and set(starts) == expected
    assert all(starts[n] is getattr(decoy_engine, n) for n in starts)


@functools.cache
def _closure() -> tc.Closure:
    return tc.closure(rs.kept_starts())


def _root_objects() -> dict[str, str]:
    """Qualified name to root name, for every root object that has a qualified name."""
    out: dict[str, str] = {}
    for name in decoy_engine.__all__:
        obj = getattr(decoy_engine, name)
        if hasattr(obj, "__qualname__") and hasattr(obj, "__module__"):
            out[tc.qualified(obj)] = name
    return out


def _chain(target: str) -> str:
    """One edge chain from a kept start to `target`, for a failure message."""
    parent: dict[str, tuple[str, str]] = {}
    for src, dst, label in sorted(_closure().edges):
        parent.setdefault(dst, (src, label))
    parts, node = [target], target
    while node in parent and len(parts) < 40:
        node, label = parent[node]
        parts.append(f"<-[{label}]- {node}")
    return " ".join(parts)


def _edge_source(via: str) -> str:
    """The qualified name an edge source names, for a root name or a qualified name."""
    module, _, attr = via.rpartition(".")
    try:
        obj = getattr(importlib.import_module(module), attr) if module else None
    except (ImportError, AttributeError):
        obj = None
    if obj is None and via in decoy_engine.__all__:
        obj = getattr(decoy_engine, via)
    return tc.qualified(obj) if obj is not None and hasattr(obj, "__qualname__") else via


def test_edge_source_resolves_both_type_of_spellings() -> None:
    """A dotted `type-of:` target names the same edge source as the bare root name."""
    assert _edge_source("decoy_engine.ProgressSink") == _edge_source("ProgressSink")
    assert _edge_source("decoy_engine.ProgressSink").endswith(".progress.ProgressSink")


def test_type_closure_is_complete() -> None:
    """AT-c2a: a kept name reaches an engine type that is neither at the root nor excluded."""
    allowed = set(_root_objects()) | set(rs.closure_exclusions())
    unknown = sorted(set(_closure().reached) - allowed)
    assert not unknown, "reached with no root name and no exclusion row:\n" + "\n".join(
        f"  {name}  ({_chain(name)})" for name in unknown
    )


def test_closure_exclusions_are_reached() -> None:
    """AT-c2b: an exclusion row that nothing reaches, or whose `via:` source has no edge to it."""
    closure = _closure()
    problems: list[str] = []
    for name, row in rs.closure_exclusions().items():
        if name not in closure.reached:
            problems.append(f"{name}: no longer reached; drop the row with a named removed edge")
        elif not any(
            src in {row.via, _edge_source(row.via)} and dst == name for src, dst, _ in closure.edges
        ):
            problems.append(f"{name}: no edge from via:{row.via}")
    assert not problems, "\n".join(problems)


def test_type_of_reasons_hold() -> None:
    """AT-c2c: a `type-of:X` reason needs a closure edge from X to the row's object."""
    problems: list[str] = []
    for name, basis in rs.root_surface().items():
        if basis.kind != "type-of":
            continue
        target, source = tc.qualified(getattr(decoy_engine, name)), _edge_source(basis.target)
        if not any(src == source and dst == target for src, dst, _ in _closure().edges):
            problems.append(f"{name}: no edge from {basis.target} to {target}")
    assert not problems, "\n".join(problems)


def _pending_reached() -> list[str]:
    """Pending root names whose object the kept closure reaches, checked per registry name."""
    reached = set(_closure().reached)
    return sorted(
        name
        for name, basis in rs.root_surface().items()
        if basis.kind == "pending"
        and hasattr(obj := getattr(decoy_engine, name), "__qualname__")
        and tc.qualified(obj) in reached
    )


def test_pending_names_are_not_reached() -> None:
    """AT-c2d: a name the stack will remove must not be one the kept closure still needs."""
    needed = _pending_reached()
    assert not needed, f"pending names the closure reaches (owner decision): {needed}"


def test_pending_alias_of_a_reached_object_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """An alias listed before the kept name must still count as a reached pending name."""
    roots = _root_objects()
    kept = roots[next(q for q in _closure().reached if q in roots)]
    monkeypatch.setattr(decoy_engine, "LegacyAlias", getattr(decoy_engine, kept), raising=False)
    monkeypatch.setattr(decoy_engine, "__all__", ["LegacyAlias", *decoy_engine.__all__])
    surface = {**rs.root_surface(), "LegacyAlias": rs.Basis("pending", "W7")}
    monkeypatch.setattr(rs, "root_surface", lambda: surface)
    assert _pending_reached() == ["LegacyAlias"]


def test_exclusion_rows_are_well_formed() -> None:
    """AT-c2e: a category outside the closed set, a row that is a root object, or a bad reason."""
    doc = json.loads(rs.EXCLUSIONS_PATH.read_text(encoding="utf-8"))["entries"]
    roots = _root_objects()
    problems = [
        f"{name}: {why}"
        for name, row in doc.items()
        for why in (
            "category not in EXCLUSION_CATEGORIES"
            if row["category"] not in rs.EXCLUSION_CATEGORIES
            else "",
            "is a root object" if name in roots else "",
            "reason does not start with via:" if not row["reason"].startswith("via:") else "",
        )
        if why
    ]
    assert not problems, "\n".join(problems)


def test_owner_review_rows_match_the_exclusions() -> None:
    """AT-c2f part 1: the owner-review list is every row outside the three free categories."""
    free = {"config-model", "contract-scan", "contract-run-result"}
    expected = sorted(n for n, e in rs.closure_exclusions().items() if e.category not in free)
    assert rs.owner_review_rows() == expected
    assert expected, "no owner-review rows at all"


def test_pr_body_check_compares_the_marked_section() -> None:
    """AT-c2f part 2: the gate step passes on the exact list and fails on a dropped row."""
    rows = rs.owner_review_rows()
    body = "intro\n<!-- owner-review-rows -->\n" + "\n".join(f"- {r}" for r in rows)
    assert rs.check_pr_body(body + "\n<!-- /owner-review-rows -->\n") == []
    short = body.rsplit("\n", 1)[0] + "\n<!-- /owner-review-rows -->\n"
    assert rs.check_pr_body(short) == [f"missing from the PR body: {rows[-1]}"]
    assert rs.check_pr_body("no markers here")
    wrap = "<!-- owner-review-rows -->\n{}\n<!-- /owner-review-rows -->\n"
    assert rs.check_pr_body(wrap.format("\n".join([*rows, rows[0]])))
    assert rs.check_pr_body(wrap.format("\n".join([rows[1], rows[0], *rows[2:]])))


def test_pr_body_gate_exits_nonzero_on_a_dropped_row(tmp_path: Path) -> None:
    rows = rs.owner_review_rows()
    good = tmp_path / "good.md"
    bad = tmp_path / "bad.md"
    section = "<!-- owner-review-rows -->\n{}\n<!-- /owner-review-rows -->\n"
    good.write_text(section.format("\n".join(rows)), encoding="utf-8")
    bad.write_text(section.format("\n".join(rows[1:])), encoding="utf-8")
    dup = tmp_path / "dup.md"
    dup.write_text(section.format("\n".join([*rows, rows[0]])), encoding="utf-8")
    swapped = tmp_path / "swapped.md"
    swapped.write_text(section.format("\n".join([rows[1], rows[0], *rows[2:]])), encoding="utf-8")
    root = Path(__file__).resolve().parents[3]

    def run(path: Path) -> int:
        cmd = [sys.executable, "-m", "tests.sentry.release._root_surface", "--check-pr-body"]
        return subprocess.run(  # noqa: S603 - fixed argv, our own module
            [*cmd, str(path)], cwd=root, capture_output=True, check=False
        ).returncode

    assert run(good) == 0
    assert run(bad) == 1
    assert run(dup) == 1
    assert run(swapped) == 1
