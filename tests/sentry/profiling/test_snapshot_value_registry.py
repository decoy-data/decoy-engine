"""Every key a distribution snapshot can carry is classified once, and every value rule bites.

The snapshot registry sits beside the profile one in `_value_redaction.py`. A new stats key
or a sixth column kind fails here until a decision is written down, and the structural guard
keeps the snapshot path from growing a second sensitivity rule or a second applier.
"""

from __future__ import annotations

import ast
import enum
import json
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from decoy_engine.profiling import _value_redaction as vr
from decoy_engine.profiling import distribution_snapshot_document
from decoy_engine.profiling._value_redaction import (
    DATA_RULES,
    SNAPSHOT_FLOOR_KEPT_STATS,
    SNAPSHOT_FLOOR_STATS,
    SNAPSHOT_KINDS,
    SNAPSHOT_VALUE_FREE_STATS,
    SNAPSHOT_VALUE_STATS,
    Rule,
)
from decoy_engine.quality import snapshot as snapshot_module
from decoy_engine.quality.snapshot import compute_distribution_snapshot

_SRC = Path(__file__).parents[3] / "src" / "decoy_engine"
_N = 120
_SSNS = [f"{101 + i:03d}-{23 + i:02d}-{4501 + i:04d}" for i in range(25)]
_BALANCE = [31337.25, *[40000.5 + 1000 * i for i in range(_N - 2)], 98765.5]
_MRNS = [1001001, 1002002, 1003003]  # three values on _N / 3 rows each: exact_values
_PAIRS = [("ssn", "email"), ("status", "balance")]


def _frame() -> pd.DataFrame:
    """One column of each snapshot kind, an HC-5 candidate, and two joints."""
    return pd.DataFrame(
        {
            "ssn": [_SSNS[i % 25] for i in range(_N)],
            "email": [f"user{i % 25}@example.com" for i in range(_N)],
            "balance": _BALANCE,
            "mrn": [_MRNS[i % 3] for i in range(_N)],
            "admitted": pd.date_range("1991-06-01", periods=_N, freq="D"),
            "status": ["open", "closed"] * (_N // 2),
            "notes": [f"free text number {i} with a long tail {i * 7919}" for i in range(_N)],
            "blank": [None] * _N,
            # A year past the last sampled year sets the floored column's far-year flag.
            "far": pd.Series(
                [date(2020, 1, 1 + i % 28) for i in range(_N - 3)] + [date(9999, 12, 31)] * 3,
                dtype=object,
            ),
            "code": [f"c{i:03d}" for i in range(_N)],
        }
    )


def _snapshot(**kw: Any) -> dict[str, Any]:
    kw.setdefault("fanout_columns", ["status"])
    kw.setdefault("cell_format", True)
    return compute_distribution_snapshot(_frame(), joint_columns=_PAIRS, **kw)


def _visited(snap: dict[str, Any]) -> set[tuple[str, str]]:
    seen: set[tuple[str, str]] = set()

    def see(scope: str, node: dict[str, Any]) -> dict[str, Any]:
        seen.update((scope, key) for key in node)
        return node

    see("document", snap)
    for col in snap["columns"].values():
        see("column", col)
        if "fanout" in col:
            see("fanout", col["fanout"])
        stats = see(col["kind"], col["stats"])
        for item in stats.get("year_bins", []):
            see("year_bin", item)
        if "length" in stats:
            see("length", stats["length"])
    for joint in snap["joints"]:
        see("joint", joint)
    return seen


def _kinds_seen(snap: dict[str, Any]) -> set[str]:
    return {col["kind"] for col in snap["columns"].values()}


def _unclassified(snap: dict[str, Any]) -> set[tuple[str, str]]:
    return _visited(snap) - set(SNAPSHOT_VALUE_STATS) - SNAPSHOT_VALUE_FREE_STATS


def _kinds_in_source(source: str) -> set[str]:
    kinds: set[str] = set()
    for fn in ast.walk(ast.parse(source)):
        if not isinstance(fn, ast.FunctionDef):
            continue
        for node in ast.walk(fn):
            if (
                fn.name == "_stats_for"
                and isinstance(node, ast.Return)
                and isinstance(node.value, ast.Tuple)
                and isinstance(node.value.elts[0], ast.Constant)
            ):
                kinds.add(node.value.elts[0].value)
            if (
                fn.name == "_column_snapshot"
                and isinstance(node, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == "kind" for t in node.targets)
                and isinstance(node.value, ast.Constant)
            ):
                kinds.add(node.value.value)
    return kinds


# AT-10


def test_the_registries_are_disjoint() -> None:
    assert set(SNAPSHOT_VALUE_STATS) & SNAPSHOT_VALUE_FREE_STATS == set()


def test_the_four_snapshot_rules_join_the_one_rule_enum() -> None:
    assert {
        "coarse_range",
        "empty_map",
        "previous_year_start",
        "next_year_end",
        "top_coded_range",
        "k_tail_quantiles",
        "fold_years_under_k",
        "kept_year_start",
        "kept_year_end",
        "fold_under_k",
    } <= {r.value for r in Rule}
    enums = [v for v in vars(vr).values() if isinstance(v, type) and issubclass(v, enum.Enum)]
    assert enums == [Rule]


def test_every_visited_key_is_classified_and_every_entry_is_visited() -> None:
    snap = _snapshot(high_cardinality_columns=["code"])
    assert _kinds_seen(snap) == SNAPSHOT_KINDS
    assert _unclassified(snap) == set()
    plain = distribution_snapshot_document(_frame(), joint_columns=_PAIRS)
    assert _visited(snap) | _visited(plain) == set(SNAPSHOT_VALUE_STATS) | SNAPSHOT_VALUE_FREE_STATS


def test_the_kinds_equal_the_kinds_the_snapshot_source_can_emit() -> None:
    source = Path(snapshot_module.__file__).read_text(encoding="utf-8")
    assert _kinds_in_source(source) == SNAPSHOT_KINDS


def test_a_new_stats_key_is_reported_unclassified(monkeypatch: pytest.MonkeyPatch) -> None:
    real = snapshot_module.numeric_stats

    def widened(*a: Any, **kw: Any) -> dict[str, Any]:
        return {**real(*a, **kw), "mode": 1.0}

    monkeypatch.setattr(snapshot_module, "numeric_stats", widened)
    assert ("numeric", "mode") in _unclassified(_snapshot())


def test_a_sixth_kind_literal_is_seen_by_the_source_read() -> None:
    source = Path(snapshot_module.__file__).read_text(encoding="utf-8")
    patched = source.replace('return "freetext", freetext_stats', 'return "geo", freetext_stats', 1)
    assert patched != source
    assert _kinds_in_source(patched) - SNAPSHOT_KINDS == {"geo"}


# AT-11 (floor table)


def test_the_floor_table_and_the_kept_aggregates_cover_every_flagged_key() -> None:
    year_bins = {("datetime", "year_bins")}
    assert (
        set(SNAPSHOT_FLOOR_STATS) | SNAPSHOT_FLOOR_KEPT_STATS
        == set(SNAPSHOT_VALUE_STATS) | year_bins
    )
    assert set(SNAPSHOT_FLOOR_STATS) & SNAPSHOT_FLOOR_KEPT_STATS == set()
    assert set(SNAPSHOT_FLOOR_STATS.values()) <= DATA_RULES
    assert set(SNAPSHOT_FLOOR_STATS) <= set(SNAPSHOT_VALUE_STATS) | SNAPSHOT_VALUE_FREE_STATS


def test_every_key_of_a_plain_document_is_classified() -> None:
    doc = distribution_snapshot_document(_frame(), joint_columns=_PAIRS)
    assert _unclassified(doc) == set()


def _containers(doc: dict[str, Any], scope: str, names: set[str]) -> list[dict[str, Any]]:
    if scope == "joint":
        return list(doc["joints"])
    return [c["stats"] for n, c in doc["columns"].items() if c["kind"] == scope and n in names]


def _numbers(node: Any) -> set[float]:
    if isinstance(node, bool):
        return set()
    if isinstance(node, (int, float)):
        return {float(node)}
    if isinstance(node, dict):
        node = list(node.values())
    if isinstance(node, list):
        return set().union(*map(_numbers, node)) if node else set()
    return set()


@pytest.mark.parametrize("entry", sorted(SNAPSHOT_VALUE_STATS), ids="/".join)
def test_every_value_entry_removes_what_the_raw_snapshot_holds(entry: tuple[str, str]) -> None:
    scope, key = entry
    df = _frame()
    raw = compute_distribution_snapshot(df, joint_columns=_PAIRS[:1])
    doc = distribution_snapshot_document(df, joint_columns=_PAIRS[:1])
    names = set(doc["redacted_columns"])
    assert {"ssn", "email", "balance", "mrn", "admitted"} <= names
    assert "status" not in names
    before = [c[key] for c in _containers(raw, scope, names) if key in c]
    after = [c[key] for c in _containers(doc, scope, names) if key in c]
    assert before, "the fixture never filled this slot"
    assert len(before) == len(after)
    rule = SNAPSHOT_VALUE_STATS[entry]
    if rule is Rule.NULL:
        assert all(v is not None for v in before)
        assert all(v is None for v in after)
    elif rule in (Rule.EMPTY_LIST, Rule.EMPTY_MAP):
        assert all(v for v in before)
        assert all(not v for v in after)
    elif rule is Rule.COARSE_RANGE:
        raw_numbers = _numbers(_containers(raw, scope, names))
        assert raw_numbers & set(_BALANCE)
        if key == "bin_counts":
            assert after and all(a == [_N] for a in after)
        else:
            written = _numbers(after)
            assert written
            assert not written & set(_BALANCE)
            assert not written & raw_numbers
    else:
        assert all(isinstance(v, str) for v in before)
        assert not set(before) & set(after)
        assert not any(b[:10] in json.dumps(doc) for b in before)


# AT-14b


def _tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _call_names(tree: ast.AST) -> list[str]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            out.append(fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", ""))
    return out


_VALUE_PATH = _SRC / "profiling" / "_snapshot_values.py"
_FORBIDDEN_NAMES = {
    "pii_score",
    "detector_matches",
    "is_likely_unique",
    "value_policy",
    "redacted_columns",
    "[redacted]",
}
_FORBIDDEN_CALLS = {"crosstab", "_joint_snapshot", "joint_snapshot"}


def _is_placeholder(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == "REDACTED") or (
        isinstance(node, ast.Attribute) and node.attr == "REDACTED"
    )


def _shared_findings(source: str) -> list[str]:
    """Checks for every writer of a value document: no placeholder, null or empty written inline.

    `_apply` owns every replacement. The placeholder may only be read, as an operand of a
    comparison or membership test (`text not in (REDACTED, ...)`).
    """
    tree = ast.parse(source)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}

    def operand(node: ast.AST) -> bool:
        parent = parents.get(node)
        if isinstance(parent, (ast.Tuple, ast.Set, ast.List)):
            parent = parents.get(parent)
        return isinstance(parent, ast.Compare)

    found: list[str] = []
    for node in ast.walk(tree):
        text = isinstance(node, ast.Constant) and node.value == vr.REDACTED
        if (_is_placeholder(node) or text) and not operand(node):
            found.append("the placeholder used other than in a comparison")
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            if 0.0 <= node.value <= 1.0:
                found.append(f"float {node.value}")
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            value = node.value
            plain = (
                (isinstance(value, ast.Constant) and value.value is None)
                or (isinstance(value, ast.Dict) and not value.keys)
                or (isinstance(value, ast.List) and not value.elts)
            )
            if plain and any(isinstance(t, ast.Subscript) for t in targets):
                found.append("a stats key assigned null, {} or [] inline")
    return found


def _guard_findings(source: str) -> list[str]:
    tree = ast.parse(source)
    found = _shared_findings(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str) and node.value in _FORBIDDEN_NAMES:
                found.append(f"string {node.value}")
        if isinstance(node, ast.Attribute) and node.attr in _FORBIDDEN_NAMES | _FORBIDDEN_CALLS:
            found.append(f"attribute {node.attr}")
        if isinstance(node, ast.Name) and node.id in _FORBIDDEN_CALLS:
            found.append(f"name {node.id}")
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
            if name == "_apply" and not any(
                k.arg == "denied_value"
                and isinstance(k.value, ast.Constant)
                and k.value.value is None
                for k in node.keywords
            ):
                found.append("_apply without denied_value=None")
    return found


def test_the_snapshot_path_has_no_second_rule_or_applier() -> None:
    source = _VALUE_PATH.read_text(encoding="utf-8")
    assert _guard_findings(source) == []
    calls = set(_call_names(ast.parse(source)))
    assert {"value_sensitive_names", "stamp_value_policy", "_apply"} <= calls
    assert "_collapse_counted_items" in calls


_MUTATORS = {"setdefault", "update", "pop", "__setitem__", "__delitem__", "dict"}


def _other_count_writers(source: str) -> set[str]:
    """Functions that store, delete or seed `other_count`; reads and a warning's `detail=` do not count."""
    tree = ast.parse(source)
    reports = {
        id(k.value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        for k in n.keywords
        if k.arg == "detail"
    }

    def is_key(n: ast.AST | None) -> bool:
        return isinstance(n, ast.Constant) and n.value == "other_count"

    writers: set[str] = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(fn):
            if isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
                hit = is_key(node.slice)
            elif isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                hit = name in _MUTATORS and (
                    any(map(is_key, node.args))
                    or any(k.arg == "other_count" for k in node.keywords)
                )
            elif isinstance(node, ast.Dict):
                hit = id(node) not in reports and any(map(is_key, node.keys))
            else:
                hit = False
            if hit:
                writers.add(fn.name)
    return writers


def test_other_count_is_written_only_by_the_one_collapse_helper() -> None:
    writers = _other_count_writers(_VALUE_PATH.read_text(encoding="utf-8"))
    assert writers == {"_collapse_counted_items"}


@pytest.mark.parametrize(
    "snippet",
    [
        'def f(j):\n    j["other_count"] = 0',
        'def f(j):\n    j["other_count"] += 1',
        'def f(j):\n    del j["other_count"]',
        "def f(j):\n    j.update(other_count=0)",
        'def f(j):\n    j.update({"other_count": 0})',
        'def f(j):\n    j.setdefault("other_count", 0)',
        'def f(j):\n    j.pop("other_count")',
        'def f(d):\n    d["joints"][0] = {"cells": [], "other_count": 0}',
        'def f(d):\n    d["joints"].append({"other_count": 0})',
    ],
)
def test_the_other_count_guard_bites_on_each_write_shape(snippet: str) -> None:
    assert _other_count_writers(snippet) == {"f"}


@pytest.mark.parametrize(
    "snippet",
    [
        'def f(j):\n    return j["other_count"]',
        'def f(j):\n    return j.get("other_count", 0)',
        'def f(j):\n    return W(code="c", detail={"other_count": j["other_count"]})',
    ],
)
def test_the_other_count_guard_lets_reads_through(snippet: str) -> None:
    assert _other_count_writers(snippet) == set()


@pytest.mark.parametrize(
    "snippet",
    [
        'x = field.get("pii_score", 0) >= 0.5',
        "import pandas as pd\nct = pd.crosstab(a, b)",
        'stats["quantiles"] = {}',
        'stats["mean"] = None',
        'stats["min"] = "[redacted]"',
        '_apply(stats, rules, keep, denied_value="[redacted]")',
        "_apply(stats, rules, keep)",
    ],
)
def test_the_guard_bites_on_each_forbidden_shape(snippet: str) -> None:
    assert _guard_findings(snippet) != []


def test_the_profile_redactor_uses_the_same_selection_stamp_and_applier() -> None:
    def calls(path: str) -> dict[str, set[str]]:
        return {
            fn.name: set(_call_names(fn))
            for fn in ast.walk(_tree(_SRC / "profiling" / path))
            if isinstance(fn, ast.FunctionDef)
        }

    writer = calls("_profile_document.py")
    registry = calls("_value_redaction.py")
    assert {"_sensitive_entries", "stamp_value_policy"} <= writer["redact_profile_dict"]
    assert "_apply" in writer["redact_profile_dict"] | registry["_redact_field"]
    assert "_sensitive_entries" in registry["value_sensitive_names"]
    assert "_floor_field" in writer["redact_profile_dict"]
    assert "_apply" in writer["_floor_field"]


_PROFILE_PATH = _SRC / "profiling" / "_profile_document.py"


def test_the_profile_writer_has_no_inline_placeholder_null_or_empty_write() -> None:
    assert _shared_findings(_PROFILE_PATH.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "snippet",
    [
        'def f(field):\n    field["mode_value"] = None',
        "def f(labels, i):\n    labels[i] = REDACTED",
        "def f(labels, n):\n    labels = [REDACTED] * n",
        'def f(field):\n    field["labels"] = "[redacted]"',
        'def f(field):\n    field["sample_invalid"] = []',
        "def f(x):\n    return x >= 0.5",
    ],
)
def test_the_shared_guard_bites_on_each_inline_write(snippet: str) -> None:
    assert _shared_findings(snippet) != []


def test_the_shared_guard_lets_a_placeholder_comparison_through() -> None:
    assert (
        _shared_findings("def f(t):\n    return t not in (REDACTED, 'x') and t != REDACTED") == []
    )
