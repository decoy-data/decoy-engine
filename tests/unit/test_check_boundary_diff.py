"""C0 acceptance: `scripts/dev/check_boundary_diff.py` fails each way plan 4.3 lists.

Cases are seeded in memory (records as raw bytes, an allowlist, a budget) or, where the rule is
about which commit is read, in a throwaway git repository. A case that must fail asserts the
rule tag, so a different failure cannot satisfy it.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from scripts.dev.check_boundary_diff import (
    ALLOWED_PATH,
    BUDGETS_PATH,
    Entry,
    FilePair,
    check,
    diff_paths,
    entries_outside_budget,
    leaves,
    load_slice,
    main,
    matches,
    show,
)

SUCCESS = "tests/unit/execution/boundary/boundary_success_baseline.json"
FAILURE = "tests/unit/execution/boundary/boundary_failure_baseline.json"
ROOT = Path(__file__).resolve().parents[2]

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
    Entry("s", ("quality_metrics", "unified_slice_decline", "**"), "evidence"),
    Entry("s", ("warnings", "**"), "order"),
    Entry("s", ("tables", "*", "rows", "**"), "evidence"),
    Entry("f", ("sink_calls", "**"), "evidence"),
    Entry("*", ("tables", "*", "field_metadata"), "rebaseline"),
    Entry("s", ("records", "**"), "rebaseline"),
)


def _bytes(doc: dict[str, Any]) -> bytes:
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode()


def _edit(doc: dict[str, Any], *path_value: Any) -> dict[str, Any]:
    out = copy.deepcopy(doc)
    *path, value = path_value
    node: Any = out
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return out


def _run(
    head: dict[str, Any],
    allow: tuple[Entry, ...],
    *,
    base: dict[str, Any] | None = None,
    changed: tuple[str, ...] = (),
    label: str = SUCCESS,
    budget: tuple[Entry, ...] = _BUDGET,
) -> list[str]:
    files = {label: FilePair(_bytes({"s": base or _OK}), _bytes({"s": head}))}
    return check(files, allow, budget, changed)


def _tags(problems: list[str]) -> set[str]:
    return {p.split(":")[0] for p in problems}


def test_the_clean_case_passes() -> None:
    assert _run(copy.deepcopy(_OK), ()) == []


# --- one faithful comparison ------------------------------------------------


def test_leaves_keep_key_and_index_boundaries() -> None:
    assert leaves({"a": [1, {"b": []}], "c": {}}) == {
        ("a", 0): ("int", "1"),
        ("a", 1, "b"): ("list", None),
        ("c",): ("dict", None),
    }
    assert diff_paths({"a.b": 1}, {"a": {"b": 1}}) == [("a", "b"), ("a.b",)]


def test_a_value_of_another_json_type_is_a_diff() -> None:
    assert diff_paths({"rows": [1]}, {"rows": [True]}) == [("rows", 0)]
    assert diff_paths({"x": 1}, {"x": 1.0}) == [("x",)]
    assert diff_paths({"x": "1"}, {"x": 1}) == [("x",)]


def test_a_changed_row_hidden_as_a_type_change_beside_the_new_key_fails() -> None:
    base = copy.deepcopy(_OK)
    del base["tables"]["t"]["field_metadata"]
    head = _edit(_OK, "tables", "t", "rows", {"a": [True, 2]})
    allow = (Entry("*", ("tables", "*", "field_metadata"), "rebaseline"),)
    assert "diff-without-entry" in _tags(_run(head, allow, base=base))
    assert _run(copy.deepcopy(_OK), allow, base=base) == []


def test_an_exact_indexed_entry_matches_its_own_emitted_path() -> None:
    head = _edit(_OK, "warnings", ["w1", "w9"])
    path = diff_paths(_OK, head)
    assert path == [("warnings", 1)] and show(path[0]) == "warnings[1]"
    assert matches(("warnings", 1), path[0]) and not matches(("warnings", 0), path[0])
    # `[0]` is a literal index, never a character class.
    assert not matches(("warnings", "0"), ("warnings", 0))
    entry = Entry("s", ("warnings", 1), "evidence")
    budget = (*_BUDGET, entry)
    assert _run(head, (entry,), budget=budget) == []


def test_a_dotted_key_is_not_matched_by_a_nested_pattern() -> None:
    assert not matches(("a", "b"), ("a.b",))
    assert matches(("a.b",), ("a.b",))
    assert matches(("a", "*"), ("a", 3)) and matches(("a", "**"), ("a",))


# --- the named commits only, byte identity ------------------------------------


def test_a_record_file_that_is_not_canonical_json_fails() -> None:
    files = {SUCCESS: FilePair(_bytes({"s": _OK}), json.dumps({"s": _OK}).encode())}
    assert _tags(check(files, (), _BUDGET, ())) == {"noncanonical-file"}


def test_a_formatting_only_rewrite_of_a_record_file_fails() -> None:
    files = {SUCCESS: FilePair(_bytes({"s": _OK}), json.dumps({"s": _OK}, indent=2).encode())}
    assert "noncanonical-file" in _tags(check(files, (), (), ()))


def _git(repo: Path, *args: str) -> None:
    argv = ["git", "-C", str(repo), *args]
    subprocess.run(argv, check=True, capture_output=True)  # noqa: S603 - fixed argv, no shell


def _repo(tmp_path: Path, budget_text: str, allowed_text: str) -> Path:
    def git(*args: str) -> None:
        _git(tmp_path, *args)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.test")
    git("config", "user.name", "t")
    for rel, text in ((BUDGETS_PATH, budget_text), (ALLOWED_PATH, allowed_text)):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    (tmp_path / SUCCESS).write_bytes(_bytes({"s": _OK}))
    (tmp_path / "tests/unit/execution").mkdir(parents=True, exist_ok=True)
    for rel in (
        "tests/unit/execution/r3_within_route_baseline.json",
        "tests/unit/execution/r3_failure_trace_baseline.json",
    ):
        (tmp_path / rel).write_bytes(_bytes({}))
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    return tmp_path


_POLICY_BUDGET = (
    'BUDGETS = {"S": (("*", ("tables", "*", "field_metadata"), "rebaseline"),), "N": ()}\n'
)
_POLICY_ALLOWED = (
    'SLICE = "S"\nALLOWED = (("*", ("tables", "*", "field_metadata"), "rebaseline", "new key"),)\n'
)


def test_the_gate_reads_the_head_commit_not_the_working_tree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _repo(tmp_path, _POLICY_BUDGET, _POLICY_ALLOWED)
    bad = _edit(_OK, "tables", "t", "rows", {"a": [9, 9]})
    (repo / SUCCESS).write_bytes(_bytes({"s": bad}))
    _git(repo, "commit", "-qam", "bad row")
    # Restore the committed bad record in the working tree to the clean one: HEAD still has it.
    (repo / SUCCESS).write_bytes(_bytes({"s": _OK}))
    code = main(["--base", "HEAD~1", "--slice", "S", "--root", str(repo)])
    out = capsys.readouterr().out
    assert code == 1 and "diff-without-entry" in out
    assert main(["--base", "HEAD~1", "--head", "HEAD~1", "--slice", "S", "--root", str(repo)]) == 1
    # With the budget "none", HEAD against itself has no diff and no allowlist entry to use.
    assert "entry-without-diff" in capsys.readouterr().out


def test_the_policy_is_read_from_the_head_blob_and_must_name_the_slice(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _POLICY_BUDGET, _POLICY_ALLOWED)
    allowlist, budget = load_slice(repo, "HEAD", "S")
    assert [e.kind for e in allowlist] == ["rebaseline"] and len(budget) == 1
    with pytest.raises(SystemExit, match="not 'N'"):
        load_slice(repo, "HEAD", "N")
    with pytest.raises(SystemExit, match="unknown slice"):
        load_slice(repo, "HEAD", "Z")
    (repo / ALLOWED_PATH).write_text('SLICE = "N"\nALLOWED = ()\n')
    assert load_slice(repo, "HEAD", "S")[0][0].scenario == "*"


# --- budgets are exact and scoped ----------------------------------------------


def test_rebaseline_passes_only_for_a_key_new_at_the_head() -> None:
    base = copy.deepcopy(_OK)
    del base["tables"]["t"]["field_metadata"]
    allow = (Entry("*", ("tables", "*", "field_metadata"), "rebaseline"),)
    assert _run(copy.deepcopy(_OK), allow, base=base) == []
    edited = _edit(_OK, "tables", "t", "field_metadata", {"a": {"k": "v"}})
    assert "rebaseline-not-an-addition" in _tags(_run(edited, allow))
    removed = copy.deepcopy(_OK)
    del removed["tables"]["t"]["field_metadata"]
    assert "rebaseline-not-an-addition" in _tags(_run(removed, allow))


def test_rebaseline_beside_a_src_change_fails() -> None:
    base = copy.deepcopy(_OK)
    del base["tables"]["t"]["field_metadata"]
    allow = (Entry("*", ("tables", "*", "field_metadata"), "rebaseline"),)
    problems = _run(copy.deepcopy(_OK), allow, base=base, changed=("src/decoy_engine/x.py",))
    assert _tags(problems) == {"rebaseline-beside-src"}


def test_an_edit_under_records_with_the_c0_entry_fails_when_the_key_existed() -> None:
    base = {**_TRACE, "records": [{"column": "d", "row_index": 7}]}
    head = {**_TRACE, "records": [{"column": "d", "row_index": 8}]}
    allow = (Entry("s", ("records", "**"), "rebaseline"),)
    files = {FAILURE: FilePair(_bytes({"s": base}), _bytes({"s": head}))}
    assert "rebaseline-not-an-addition" in _tags(check(files, allow, _BUDGET, ()))


def test_an_entry_is_inside_the_budget_only_by_exact_field() -> None:
    wide = Entry("s", ("quality_metrics", "**"), "evidence")
    exact = Entry("s", ("quality_metrics", "unified_slice_decline", "**"), "evidence")
    assert _tags(entries_outside_budget((wide,), _BUDGET)) == {"entry-outside-budget"}
    assert entries_outside_budget((exact,), _BUDGET) == []


def test_u3b_does_not_budget_the_existing_chunked_by_table_block() -> None:
    budget = _u3b_budget()
    chunked = Entry(
        "ff_multi_table_split", ("quality_metrics", "chunked_route_by_table", "**"), "evidence"
    )
    unified = Entry(
        "ff_multi_table_split", ("quality_metrics", "unified_slice_by_table", "**"), "evidence"
    )
    assert _tags(entries_outside_budget((chunked,), budget)) == {"entry-outside-budget"}
    assert entries_outside_budget((unified,), budget) == []


def _u3b_budget() -> tuple[Entry, ...]:
    from tests.unit.execution.boundary.budgets import BUDGETS

    return tuple(Entry(*line) for line in BUDGETS["U3b"])


def test_an_edit_to_an_existing_chunked_block_in_u3b_has_no_entry() -> None:
    name = "ff_multi_table_split"
    base = {"quality_metrics": {"chunked_route_by_table": {"t": {"calls": 1}}}}
    head = {"quality_metrics": {"chunked_route_by_table": {"t": {"calls": 2}}}}
    allow = (Entry(name, ("quality_metrics", "unified_slice_by_table", "**"), "evidence"),)
    files = {SUCCESS: FilePair(_bytes({name: base}), _bytes({name: head}))}
    tags = _tags(check(files, allow, _u3b_budget(), ()))
    assert "diff-without-entry" in tags


def test_the_active_allowlist_stays_inside_its_own_slice_budget() -> None:
    """Whatever slice `allowed_diffs.py` names, its entries are inside that slice's budget."""
    from tests.unit.execution.boundary.allowed_diffs import ALLOWED, SLICE
    from tests.unit.execution.boundary.budgets import BUDGETS

    allowlist = [Entry(*e) for e in ALLOWED]
    assert SLICE in BUDGETS
    assert entries_outside_budget(allowlist, [Entry(*b) for b in BUDGETS[SLICE]]) == []


def test_the_c0_example_is_inside_the_c0_budget() -> None:
    from tests.unit.execution.boundary.budgets import BUDGETS

    c0 = [Entry(*b) for b in BUDGETS["C0"]]
    example = [
        Entry("a", ("tables", "*", "field_metadata"), "rebaseline"),
        Entry("f_row_error_fails_closed", ("records", "**"), "rebaseline"),
    ]
    assert entries_outside_budget([e for e in example if e.scenario != "a"], c0) == []
    assert entries_outside_budget([Entry("x", ("tables", "*", "rows"), "evidence")], c0)


# --- the rest of 4.3 ----------------------------------------------------------------


def test_a_diff_with_no_entry_fails() -> None:
    head = _edit(_OK, "quality_metrics", "unified_slice_decline", {"code": "y"})
    assert _tags(_run(head, ())) == {"diff-without-entry"}


def test_an_entry_with_no_diff_fails() -> None:
    entry = Entry("s", ("quality_metrics", "unified_slice_decline", "**"), "evidence")
    assert _tags(_run(copy.deepcopy(_OK), (entry,))) == {"entry-without-diff"}


def test_a_diff_outside_the_budget_that_has_an_entry_fails() -> None:
    head = _edit(_OK, "quality_metrics", "other", {"k": 1})
    entry = Entry("s", ("quality_metrics", "other", "**"), "evidence")
    assert _tags(_run(head, (entry,))) == {"entry-outside-budget"}


def test_a_changed_row_in_tables_fails_even_with_an_entry() -> None:
    head = _edit(_OK, "tables", "t", "rows", {"a": [1, 3]})
    entry = Entry("s", ("tables", "*", "rows", "**"), "evidence")
    assert "never-allowed-table-diff" in _tags(_run(head, (entry,)))


def test_a_changed_cell_in_sink_tables_fails() -> None:
    head = _edit(_OK, "sink_tables", "t", "rows", {"a": ["x", "z"]})
    entry = Entry("s", ("sink_tables", "*", "rows", "**"), "evidence")
    assert "never-allowed-table-diff" in _tags(_run(head, (entry,), budget=(*_BUDGET, entry)))


def test_a_changed_sink_event_fails() -> None:
    head = copy.deepcopy(_TRACE)
    head["sink_calls"] = ["write:t", "commit"]
    entry = Entry("f", ("sink_calls", "**"), "evidence")
    files = {FAILURE: FilePair(_bytes({"f": _TRACE}), _bytes({"f": head}))}
    assert _tags(check(files, (entry,), _BUDGET, ())) == {"never-allowed-sink-diff"}


def test_an_order_diff_that_drops_a_warning_fails() -> None:
    entry = Entry("s", ("warnings", "**"), "order")
    assert _run(_edit(_OK, "warnings", ["w2", "w1"]), (entry,)) == []
    assert "order-changes-records" in _tags(_run(_edit(_OK, "warnings", ["w2"]), (entry,)))


def test_a_deleted_scenario_fails() -> None:
    files = {SUCCESS: FilePair(_bytes({"s": _OK, "gone": _OK}), _bytes({"s": _OK}))}
    assert _tags(check(files, (), _BUDGET, ())) == {"deleted-scenario"}


def test_a_new_scenario_beside_a_src_change_fails() -> None:
    files = {SUCCESS: FilePair(_bytes({"s": _OK}), _bytes({"s": _OK, "new": _OK}))}
    assert check(files, (), _BUDGET, ()) == []
    assert _tags(check(files, (), _BUDGET, ("src/decoy_engine/x.py",))) == {
        "new-scenario-beside-src"
    }


def test_a_budget_edit_beside_a_src_change_fails() -> None:
    files = {SUCCESS: FilePair(_bytes({"s": _OK}), _bytes({"s": _OK}))}
    assert check(files, (), _BUDGET, (BUDGETS_PATH,)) == []
    assert _tags(check(files, (), _BUDGET, (BUDGETS_PATH, "src/decoy_engine/x.py"))) == {
        "budget-edit-beside-src"
    }


def test_every_budget_kind_is_in_the_closed_list() -> None:
    from tests.unit.execution.boundary.budgets import BUDGETS, KINDS

    assert {line[2] for lines in BUDGETS.values() for line in lines}.issubset(KINDS)


def test_the_script_and_policy_files_exist_in_the_repo() -> None:
    assert shutil.which("git") and (ROOT / BUDGETS_PATH).is_file()


# --- round 2: a baseline is preserved by bytes ------------------------------------


def test_a_float_spelling_change_in_a_budget_none_slice_fails() -> None:
    """`0.0` and `-0.0` are equal floats; their bytes differ."""
    files = {SUCCESS: FilePair(_bytes({"s": {"x": 0.0}}), _bytes({"s": {"x": -0.0}}))}
    tags = _tags(check(files, (), (), ()))
    assert {"file-bytes-changed", "record-bytes-changed", "diff-without-entry"} <= tags


def test_an_unopened_record_must_keep_its_bytes_beside_an_opened_one() -> None:
    open_budget = (Entry("s", ("tag", "**"), "evidence"),)
    base = {"s": {"tag": 1, "x": 1}, "u": {"x": 0.0}}
    head = {"s": {"tag": 2, "x": 1}, "u": {"x": -0.0}}
    allow = (Entry("s", ("tag", "**"), "evidence"),)
    files = {SUCCESS: FilePair(_bytes(base), _bytes(head))}
    assert _tags(check(files, allow, open_budget, ())) == {
        "record-bytes-changed",
        "diff-without-entry",
    }


def test_a_spelling_change_outside_the_opened_key_of_an_opened_record_fails() -> None:
    open_budget = (Entry("s", ("tag", "**"), "evidence"),)
    base = {"s": {"tag": 1, "x": 0.0}}
    head = {"s": {"tag": 2, "x": -0.0}}
    allow = (Entry("s", ("tag", "**"), "evidence"),)
    files = {SUCCESS: FilePair(_bytes(base), _bytes(head))}
    assert _tags(check(files, allow, open_budget, ())) == {"diff-without-entry"}


def test_an_append_under_an_existing_key_is_not_a_rebaseline() -> None:
    allow = (Entry("s", ("records", "**"), "rebaseline"),)
    base = {"records": [{"row_index": 7}]}
    head = {"records": [{"row_index": 7}, {"row_index": 8}]}
    files = {FAILURE: FilePair(_bytes({"s": base}), _bytes({"s": head}))}
    assert _tags(check(files, allow, _BUDGET, ())) == {"rebaseline-not-an-addition"}
    new_key = {"s": _TRACE}
    added = {"s": {**_TRACE, "records": [{"row_index": 7}, {"row_index": 8}]}}
    files = {FAILURE: FilePair(_bytes(new_key), _bytes(added))}
    assert check(files, allow, _BUDGET, ()) == []


def test_the_shipped_u3b_policy_accepts_an_exact_two_index_warning_swap() -> None:
    budget = _u3b_budget()
    name = "ff_multi_table_split"
    allow = (
        Entry(name, ("warnings", 0), "order"),
        Entry(name, ("warnings", 1), "order"),
    )
    files = {
        SUCCESS: FilePair(
            _bytes({name: {"warnings": ["a", "b"]}}), _bytes({name: {"warnings": ["b", "a"]}})
        )
    }
    assert check(files, allow, budget, ()) == []
    assert entries_outside_budget((Entry(name, ("**",), "order"),), budget)
    assert entries_outside_budget((Entry(name, ("warnings", "*", "**"), "order"),), budget) == []
    assert entries_outside_budget((Entry(name, ("*", "**"), "order"),), budget)


def test_a_narrower_entry_cannot_move_the_rebaseline_key() -> None:
    """The key that must be absent at base comes from the budget line (`records`), not from the
    entry (`records[1]`)."""
    allow = (Entry("s", ("records", 1, "**"), "rebaseline"),)
    budget = (Entry("s", ("records", "**"), "rebaseline"),)
    base = {"records": [{"row_index": 7}]}
    head = {"records": [{"row_index": 7}, {"row_index": 8}]}
    files = {FAILURE: FilePair(_bytes({"s": base}), _bytes({"s": head}))}
    assert _tags(check(files, allow, budget, ())) == {"rebaseline-not-an-addition"}
    added = {"s": {**_TRACE, "records": [{"row_index": 7}, {"row_index": 8}]}}
    files = {FAILURE: FilePair(_bytes({"s": _TRACE}), _bytes(added))}
    assert _tags(check(files, (Entry("s", ("records", "**"), "rebaseline"),), budget, ())) == set()
