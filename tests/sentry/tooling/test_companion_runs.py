"""Rules C1 to C7: ci/companion-runs.toml equals what the companion-present CI jobs run.

The runtime half (scripts/dev/_gates_skips.py) fails a gate on a skip with no runner. This half
keeps the registry it reads equal to the workflows. Seeded cases are modified copies of the real
tree and registry, so nothing is written to disk."""

from __future__ import annotations

import copy
from typing import Any

from tests.sentry.tooling import _ci_lanes as lanes
from tests.sentry.tooling import _companion_runs as runs

TREE = lanes.load()
DOC = runs.load()
PRESENT = ("native-companion.yml", "core-companion-present")
CANARY = "tests/security/test_output_metadata_canary.py::test_route_is_clean[auto_chunk_native]"


def found(tree: lanes.Tree | None = None, doc: dict[str, Any] | None = None) -> list[str]:
    return runs.findings(tree or TREE, doc or DOC)


def has(findings: list[str], text: str) -> bool:
    return any(text in f for f in findings)


def seeded() -> tuple[lanes.Tree, dict[str, Any]]:
    return copy.deepcopy(TREE), copy.deepcopy(DOC)


def steps(tree: lanes.Tree) -> list[dict[str, Any]]:
    return tree.workflows[PRESENT[0]]["jobs"][PRESENT[1]]["steps"]


def test_registry_matches_the_workflows() -> None:
    assert found() == []
    tree, doc = seeded()
    doc["cover"] = [e for e in doc["cover"] if e["path"] != "tests/native/test_native_version.py"]
    assert has(
        found(tree, doc), "C1 tests/native/test_native_version.py"
    )  # a path the registry lacks
    tree, doc = seeded()
    steps(tree).append({"run": "pytest tests/unit/new_companion_file.py -v"})
    assert has(found(tree, doc), "C1 tests/unit/new_companion_file.py")  # a step path, no row
    tree, doc = seeded()
    for step in steps(tree):
        if "test_native_version" in step.get("run", ""):
            step["run"] += " -k version"
    assert has(found(tree, doc), "C1 tests/native/test_native_version.py")  # -k covers nothing
    tree, doc = seeded()
    doc["cover"].append(
        {"path": "tests/native/test_gil_release.py", "job": "native-companion.yml:gone"}
    )
    assert has(found(tree, doc), "cover row that no companion job runs")


def test_every_cover_and_pending_path_exists() -> None:
    _tree, doc = seeded()
    doc["pending"].append({"path": "tests/physical/test_nope.py", "question": "q"})
    doc["cover"].append({"path": "tests/nope/*native*.py", "job": "x:y"})
    out = found(doc=doc)
    assert has(out, "C2 tests/physical/test_nope.py") and has(out, "C2 tests/nope/*native*.py")


def test_a_pending_path_that_a_lane_covers_is_a_finding() -> None:
    _tree, doc = seeded()
    doc["pending"].append({"path": "tests/native/test_native_version.py", "question": "q"})
    assert has(found(doc=doc), "C3 tests/native/test_native_version.py")


def test_pending_only_shrinks() -> None:
    assert {e["path"] for e in DOC["pending"]} <= runs.FROZEN_PENDING
    _tree, doc = seeded()
    doc["pending"].append({"path": "tests/physical/test_conftest.py", "question": "q"})
    assert has(found(doc=doc), "C4 tests/physical/test_conftest.py")


def test_skip_runner_names_a_real_job_or_never() -> None:
    _tree, doc = seeded()
    doc["skip"].append({"reason": "x", "runner": "ci.yml:no-such-job"})
    doc["skip"].append({"reason": "y", "runner": "never: "})
    out = found(doc=doc)
    assert has(out, "C5 skip 'x'") and has(out, "C5 skip 'y'")


def test_skip_runner_cannot_be_a_companion_job() -> None:
    _tree, doc = seeded()
    doc["skip"].append({"reason": "z", "runner": "native-companion.yml:core-companion-present"})
    assert has(found(doc=doc), "C6 skip 'z'")


def test_canary_cell_is_a_node_id_cover() -> None:
    assert {"path": CANARY, "job": "native-companion.yml:core-companion-present"} in DOC["cover"]
    for step in steps(TREE):
        run = step.get("run", "")
        if "test_output_metadata_canary" in run:
            assert " -k " not in run


def test_registry_schema_is_closed() -> None:
    cases = {
        "schema must be 1": lambda d: d.update(schema=2),
        "unknown table": lambda d: d.update(bogus=[]),
        "entry keys": lambda d: d["cover"][0].update(extra="x"),
        "non-empty": lambda d: d["skip"][0].update(reason=" "),
        "duplicate": lambda d: d["cover"].append(dict(d["cover"][0])),
    }
    for text, mutate in cases.items():
        _tree, doc = seeded()
        mutate(doc)
        assert has(found(doc=doc), "R1"), text
