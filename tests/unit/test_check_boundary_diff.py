"""C0 acceptance: `scripts/dev/check_boundary_diff.py` fails each way plan 4.3 lists.

Every case is seeded in memory: base and head records, an allowlist and a budget. A case
that must fail asserts the rule tag, so a different failure cannot satisfy it.
"""

from __future__ import annotations

import copy
from typing import Any

from scripts.dev.check_boundary_diff import check, diff_paths, flatten

from tests.unit.execution.boundary.budgets import BUDGETS, Entry

SUCCESS = "tests/unit/execution/boundary/boundary_success_baseline.json"
FAILURE = "tests/unit/execution/boundary/boundary_failure_baseline.json"

_OK: dict[str, Any] = {
    "tables": {"t": {"rows": {"a": [1, 2]}, "field_metadata": {}}},
    "sink_tables": {"t": {"rows": {"a": ["x", "y"]}}},
    "warnings": ["w1", "w2"],
    "row_errors": [],
    "quality_metrics": {"unified_slice_decline": {"code": "x"}},
}
_TRACE: dict[str, Any] = {
    "exception": {"type": "E", "code": "c"},
    "sink_calls": ["write:t", "abort"],
    "published_files": [],
}
_BUDGET = (
    Entry("s", "quality_metrics.unified_slice_decline*", "evidence"),
    Entry("s", "warnings*", "order"),
    Entry("s", "tables.*.rows*", "evidence"),
    Entry("f", "sink_calls*", "evidence"),
    Entry("*", "tables.*.field_metadata", "rebaseline"),
)


def _head(**edits: Any) -> dict[str, Any]:
    out = copy.deepcopy(_OK)
    for dotted, value in edits.items():
        node = out
        *parents, last = dotted.split("__")
        for key in parents:
            node = node[key]
        node[last] = value
    return out


def _run(
    head: dict[str, Any],
    allow: tuple[Entry, ...],
    *,
    base: dict[str, Any] | None = None,
    changed: tuple[str, ...] = (),
    label: str = SUCCESS,
    name: str = "s",
    budget: tuple[Entry, ...] = _BUDGET,
) -> list[str]:
    docs = {label: ({name: base or _OK}, {name: head})}
    return check(docs, allow, budget, changed)


def _tags(problems: list[str]) -> set[str]:
    return {p.split(":")[0] for p in problems}


def test_the_clean_case_passes() -> None:
    assert _run(copy.deepcopy(_OK), ()) == []


def test_flatten_marks_list_items_and_empty_containers() -> None:
    assert flatten({"a": [1, {"b": []}], "c": {}}) == {"a[0]": 1, "a[1].b": [], "c": {}}
    assert diff_paths({"a": {}}, {"a": {}, "k": {}}) == ["k"]


def test_a_diff_with_no_entry_fails() -> None:
    head = _head(quality_metrics__unified_slice_decline={"code": "y"})
    assert _tags(_run(head, ())) == {"diff-without-entry"}


def test_an_entry_with_no_diff_fails() -> None:
    entry = Entry("s", "quality_metrics.unified_slice_decline*", "evidence")
    assert _tags(_run(copy.deepcopy(_OK), (entry,))) == {"entry-without-diff"}


def test_a_diff_outside_the_budget_that_has_an_entry_fails() -> None:
    head = _head(quality_metrics__other={"k": 1})
    entry = Entry("s", "quality_metrics.other*", "evidence")
    assert _tags(_run(head, (entry,))) == {"entry-outside-budget"}


def test_a_changed_row_in_tables_fails_even_with_an_entry() -> None:
    head = _head(tables__t__rows={"a": [1, 3]})
    entry = Entry("s", "tables.*.rows*", "evidence")
    assert "never-allowed-table-diff" in _tags(_run(head, (entry,)))


def test_a_changed_row_beside_the_new_key_fails() -> None:
    base = copy.deepcopy(_OK)
    del base["tables"]["t"]["field_metadata"]
    head = _head(tables__t__rows={"a": [1, 3]})
    allow = (
        Entry("*", "tables.*.field_metadata", "rebaseline"),
        Entry("s", "tables.*.rows*", "evidence"),
    )
    assert "never-allowed-table-diff" in _tags(_run(head, allow, base=base))
    clean = _run(copy.deepcopy(_OK), allow[:1], base=base)
    assert clean == []


def test_a_changed_cell_in_sink_tables_fails() -> None:
    head = _head(sink_tables__t__rows={"a": ["x", "z"]})
    entry = Entry("s", "sink_tables.*.rows*", "evidence")
    budget = (*_BUDGET, entry)
    assert "never-allowed-table-diff" in _tags(_run(head, (entry,), budget=budget))


def test_a_changed_sink_event_fails() -> None:
    head = copy.deepcopy(_TRACE)
    head["sink_calls"] = ["write:t", "commit"]
    entry = Entry("f", "sink_calls*", "evidence")
    problems = check({FAILURE: ({"f": _TRACE}, {"f": head})}, (entry,), _BUDGET, ())
    assert _tags(problems) == {"never-allowed-sink-diff"}


def test_an_order_diff_that_drops_a_warning_fails() -> None:
    entry = Entry("s", "warnings*", "order")
    reordered = _head(warnings=["w2", "w1"])
    assert _run(reordered, (entry,)) == []
    dropped = _head(warnings=["w2"])
    assert "order-changes-records" in _tags(_run(dropped, (entry,)))


def test_a_deleted_scenario_fails() -> None:
    docs = {SUCCESS: ({"s": _OK, "gone": _OK}, {"s": _OK})}
    assert _tags(check(docs, (), _BUDGET, ())) == {"deleted-scenario"}


def test_a_new_scenario_beside_a_src_change_fails() -> None:
    docs = {SUCCESS: ({"s": _OK}, {"s": _OK, "new": _OK})}
    assert check(docs, (), _BUDGET, ()) == []
    assert _tags(check(docs, (), _BUDGET, ("src/decoy_engine/x.py",))) == {
        "new-scenario-beside-src"
    }


def test_a_budget_edit_beside_a_src_change_fails() -> None:
    budgets = "tests/unit/execution/boundary/budgets.py"
    docs = {SUCCESS: ({"s": _OK}, {"s": _OK})}
    assert check(docs, (), _BUDGET, (budgets,)) == []
    assert _tags(check(docs, (), _BUDGET, (budgets, "src/decoy_engine/x.py"))) == {
        "budget-edit-beside-src"
    }


def test_every_budget_kind_is_in_the_closed_list() -> None:
    from tests.unit.execution.boundary.budgets import KINDS

    assert {e.kind for entries in BUDGETS.values() for e in entries} <= set(KINDS)


def test_the_committed_allowlist_stays_inside_the_c0_budget() -> None:
    from tests.unit.execution.boundary.allowed_diffs import ALLOWED

    assert check({}, ALLOWED, BUDGETS["C0"], ()) == [
        f"entry-without-diff: {e.scenario} {e.field} {e.kind}" for e in ALLOWED
    ]
