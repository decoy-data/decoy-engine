"""Unit tests for the compat pre-flight gate logic (scripts/check_compat_preflight.py)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from scripts.release.frozen_map import MAP_PATH, frozen_prefixes

ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = ROOT / "scripts" / "check_compat_preflight.py"
_spec = importlib.util.spec_from_file_location("check_compat_preflight", _SCRIPT)
assert _spec and _spec.loader
preflight = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(preflight)

# A fully-ticked section-9 checklist.
_TICKED_CHECKLIST = """
## Pre-flight checklist
- [x] I read this document.
- [x] My change is additive, OR follows the section 5 decision.
- [x] No name/vN artifact shape changed under its existing tag.
- [x] No determinism golden baseline changed.
- [x] Vault read/write is untouched.
- [x] No released disguise version was edited in place.
- [x] Any CLI/API removal goes through a deprecation shim with a CHANGELOG entry.
- [x] The cross-version compatibility corpus still passes.
"""


def test_touched_frozen_detects_frozen_paths() -> None:
    changed = ["README.md", "src/decoy_engine/vault/_format.py", "tests/unit/test_x.py"]
    assert preflight.touched_frozen(changed) == ["src/decoy_engine/vault/_format.py"]


def test_touched_frozen_ignores_non_frozen() -> None:
    changed = ["README.md", "tests/unit/test_x.py", "docs/guide.md"]
    assert preflight.touched_frozen(changed) == []


def test_env_var_readers_are_frozen() -> None:
    # ENV-FREEZE E1: a file that reads a public DECOY_* name is on the pre-flight.
    assert preflight.touched_frozen(["src/decoy_engine/connectors/sftp.py"])


def test_determinism_dir_is_frozen() -> None:
    assert preflight.touched_frozen(["src/decoy_engine/determinism/_derive.py"])


def test_checklist_satisfied_when_all_ticked() -> None:
    assert preflight.checklist_problems(_TICKED_CHECKLIST) == []


def test_checklist_empty_body_reports_all_items() -> None:
    problems = preflight.checklist_problems("")
    assert len(problems) == len(preflight.CHECKLIST_ITEMS)


def test_checklist_flags_unticked_item() -> None:
    # Same checklist but the vault line is left unchecked.
    body = _TICKED_CHECKLIST.replace("- [x] Vault read/write", "- [ ] Vault read/write")
    problems = preflight.checklist_problems(body)
    assert problems == ["vault read/write"]


def test_single_crammed_line_does_not_satisfy_all() -> None:
    # One ticked line with every fragment must satisfy only one item, not all.
    crammed = (
        "- [x] read this document additive artifact shape determinism golden baseline "
        "vault read/write released disguise version deprecation shim compatibility corpus"
    )
    problems = preflight.checklist_problems(crammed)
    assert len(problems) == len(preflight.CHECKLIST_ITEMS) - 1


def test_fenced_code_block_checkboxes_do_not_count() -> None:
    body = "```\n" + _TICKED_CHECKLIST + "\n```\n"
    assert len(preflight.checklist_problems(body)) == len(preflight.CHECKLIST_ITEMS)


def test_config_prefix_is_precise() -> None:
    # config.py and config/ are frozen; an unrelated configuration.py is not.
    assert preflight.touched_frozen(["src/decoy_engine/config/loader.py"])
    assert preflight.touched_frozen(["src/decoy_engine/configuration_helper.py"]) == []


def test_run_result_and_reasons_are_frozen_prefixes() -> None:
    # REL-GATE RG-F1: the run-result model, the reason registry and the schema snapshots.
    changed = [
        "src/decoy_engine/run_result/_model.py",
        "src/decoy_engine/reasons/_registry.py",
        "tests/snapshots/frozen_schemas/run-result.schema.json",
    ]
    assert all((ROOT / path).exists() for path in changed[:2])
    assert preflight.touched_frozen(changed) == changed


def _map_prefixes() -> tuple[str, ...]:
    return frozen_prefixes(MAP_PATH.read_text(encoding="utf-8"))


def test_every_owning_path_in_the_map_counts_as_frozen() -> None:
    prefixes = _map_prefixes()
    assert len(prefixes) > 30, "the map lost its owning paths"
    assert prefixes == preflight.FROZEN_PREFIXES
    # A directory prefix is tried through a file under it; a file path is tried as is.
    cases = [p + "x.py" if p.endswith("/") else p for p in prefixes]
    assert preflight.touched_frozen(cases) == cases


def test_surfaces_the_old_hand_list_missed_are_frozen() -> None:
    changed = [
        "src/decoy_engine/verification/postmask/types.py",
        "src/decoy_engine/quality/report.py",
        "src/decoy_engine/profiling/scan_set.py",
        "src/decoy_engine/records/_envelope.py",
        "src/decoy_engine/release.py",
    ]
    assert preflight.touched_frozen(changed) == changed


def test_a_path_the_map_does_not_own_is_not_frozen() -> None:
    changed = ["src/decoy_engine/not_in_the_map.py", "src/decoy_engine/vault_helper.py"]
    assert not any(c.startswith(_map_prefixes()) for c in changed)
    assert preflight.touched_frozen(changed) == []
