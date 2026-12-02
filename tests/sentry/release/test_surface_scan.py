"""24zj W0e: the external source scan and the exclusion categories.

The fixture trees under `fixtures/surface_scan/` hold the CLI and platform shapes the scan must
read: an aliased private import, a callback at the logger slot, a dynamic lookup, and decoys.
"""

from __future__ import annotations

import functools
from pathlib import Path

import pytest

import decoy_engine
from decoy_engine.plan import ColumnSeed, TableSeed
from tests.sentry.release import _root_surface as rs
from tests.sentry.release import _surface_scan as ss
from tests.sentry.release import _type_closure as tc

TREES = Path(__file__).resolve().parent / "fixtures" / "surface_scan"
LOGGER = "decoy_engine.context.Logger"
DENIED = "decoy_engine.fileaccess._types.FileAccessDenied"
PHASE = "decoy_engine.reasons._types.Phase"
SEED = tc.qualified(ColumnSeed)
TABLE_SEED = tc.qualified(TableSeed)


@functools.cache
def _uses() -> list[ss.Use]:
    return ss.scan_tree(TREES / "cli", "cli") + ss.scan_tree(TREES / "platform", "platform")


def _objects() -> dict[str, object]:
    from decoy_engine.context import Logger
    from decoy_engine.fileaccess import FileAccessDenied
    from decoy_engine.reasons import Phase

    return {
        SEED: ColumnSeed,
        TABLE_SEED: TableSeed,
        LOGGER: Logger,
        DENIED: FileAccessDenied,
        PHASE: Phase,
    }


@pytest.mark.parametrize(
    ("name", "category", "needle"),
    [
        (SEED, "compiled-plan", "cli:src/decoy/aliased.py"),
        (LOGGER, "engine-sink", "platform:api/job_logger.py"),
        (DENIED, "access-capability", "platform:api/dynamic.py"),
        (TABLE_SEED, "config-model", "role and module give 'compiled-plan'"),
    ],
)
def test_the_seeded_fixtures_each_give_a_finding(name: str, category: str, needle: str) -> None:
    """AT-e1: an external consumer of an excluded type, or a category mismatch."""
    findings = ss.check({name: category}, _uses(), _objects())
    assert any(needle in f for f in findings), findings


def test_an_unrelated_same_name_enum_gives_no_finding() -> None:
    """AT-e2: a local `Phase` is not the engine's `Phase`."""
    assert ss.check({PHASE: "reason-record"}, _uses(), _objects()) == []
    assert not any(u.target_qualname == PHASE for u in _uses())


def test_uses_record_the_form_of_each_access() -> None:
    forms = {(u.path, u.form) for u in _uses()}
    assert ("src/decoy/imports.py", "from") in forms
    assert ("src/decoy/aliased.py", "import") in forms
    assert ("api/dynamic.py", "getattr") in forms


def test_every_exclusion_row_has_the_category_the_rules_derive() -> None:
    """AT-e3: the registry categories equal `category_of`, and a bad category fails."""
    categories, objects = ss.real_exclusions()
    assert ss.check(categories, [], objects) == []
    name = next(iter(categories))
    bad = ss.check({name: "config-modle"}, [], objects)
    assert bad and "not in EXCLUSION_CATEGORIES" in bad[0]
    assert ss.category_of("tests.nowhere.Thing", ss.Use) == "unknown"
    assert set(categories.values()) <= rs.EXCLUSION_CATEGORIES


def _clean_tree(root: Path, subtree: str) -> Path:
    (root / subtree).mkdir(parents=True)
    (root / subtree / "ok.py").write_text("VALUE = 1\n", encoding="utf-8")
    return root


@pytest.mark.parametrize("repo", ["cli", "platform"])
@pytest.mark.parametrize("shape", ["missing", "empty", "tests-only"])
def test_a_missing_or_empty_input_fails(
    repo: str, shape: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """AT-e4: no input is a different result from no uses."""
    sub = ss.SUBTREES[repo]
    bad = tmp_path / "bad"
    bad.mkdir()
    if shape == "empty":
        (bad / sub).mkdir()
    elif shape == "tests-only":
        (bad / sub / "tests").mkdir(parents=True)
        (bad / sub / "tests" / "test_x.py").write_text("X = 1\n", encoding="utf-8")
    with pytest.raises(ss.ScanInputError):
        ss.scan_tree(bad, repo)
    good = {"cli": TREES / "cli", "platform": TREES / "platform"}
    args = {"cli": str(good["cli"]), "platform": str(good["platform"])}
    args[repo] = str(bad)
    assert ss.main(["--cli", args["cli"], "--platform", args["platform"]]) == 2
    assert str(bad / sub) in capsys.readouterr().err


def test_a_valid_tree_with_no_hits_exits_zero(tmp_path: Path) -> None:
    cli = _clean_tree(tmp_path / "cli", "src")
    platform = _clean_tree(tmp_path / "platform", "api")
    assert ss.main(["--cli", str(cli), "--platform", str(platform)]) == 0


def test_a_protocol_use_needs_a_matching_signature() -> None:
    """AT-e5: the valid callback is a Logger use; the near-match is not."""
    protocol = [u for u in _uses() if u.form == "protocol" and u.target_qualname == LOGGER]
    assert [(u.path, u.line) for u in protocol] == [("api/job_logger.py", 16)]
    assert not any(u.path == "api/near_logger.py" and u.form == "protocol" for u in _uses())
    assert decoy_engine.ExecutionContext is not None
