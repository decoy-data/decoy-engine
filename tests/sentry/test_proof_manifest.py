"""Proof-manifest drift sentry.

`docs/proof-manifest.json` is generated from the live registries and real
pipeline runs by `scripts/gen_proof_manifest.py`. This guard re-renders the
manifest from current code and asserts it equals the committed file. A new
capability (or a changed sample) that is not regenerated fails CI.

To fix a failure, run:

    python scripts/gen_proof_manifest.py

and commit the updated docs/proof-manifest.json.
"""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import _safe_text

REPO_ROOT = Path(__file__).resolve().parents[2]
GENERATOR = REPO_ROOT / "scripts" / "gen_proof_manifest.py"
MANIFEST = REPO_ROOT / "docs" / "proof-manifest.json"


def _load_generator():
    spec = importlib.util.spec_from_file_location("gen_proof_manifest", GENERATOR)
    assert spec and spec.loader, f"cannot load generator at {GENERATOR}"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def _built() -> dict[str, Any]:
    """Holder for the one build of this module. It stays empty until a test needs the build."""
    return {}


def _build_once(holder: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    """Run `build()` on first use, inside the calling test, after the autouse fixtures.

    A module-scoped build would run before `_safe_text_strict`, so a SafeText refusal would
    only log. Nothing is stored when `build()` raises, so no later test can pass on a failed build.
    """
    if "built" not in holder:
        gen = _load_generator()
        strict = _safe_text._strict_active()
        built = gen.build()
        holder["strict"] = strict
        holder["built"] = (gen, built)
    return holder["built"]


@pytest.fixture
def manifest(_built: dict[str, Any]) -> dict[str, Any]:
    """This test's own copy of the manifest built once for the module."""
    # A deep copy keeps value types (a tuple stays a tuple) and isolates each test.
    return copy.deepcopy(_build_once(_built)[1])


@pytest.fixture
def gen(_built: dict[str, Any]) -> Any:
    """The loaded generator module, for tests that read its helpers."""
    return _build_once(_built)[0]


def test_generator_build_has_required_top_level_keys(manifest):
    for key in (
        "engine_version",
        "generated_at",
        "surface",
        "hero",
        "capabilities",
        "providers",
        "generation_strategies",
        "benchmarks",
    ):
        assert key in manifest, f"manifest missing top-level key {key!r}"


def test_surface_counts_match_capability_matrix(manifest):
    surface = manifest["surface"]
    # Mask count is the matrix's count.
    # SP-08 (2026-06-28): added joint_mask + geo_generalize -> 13 + 2 = 15.
    # SP-09b (2026-06-28): added code_set -> 15 + 1 = 16.
    # SP-10 (2026-06-28): added derived -> 16 + 1 = 17.
    # SP-08b (2026-06-28): added bucket_perturb -> 17 + 1 = 18.
    # SP-10b (2026-06-28): added derived_aggregate -> 18 + 1 = 19.
    # SP-10c (2026-06-29): added grouped_series, windowed_date, group_key -> 19 + 3 = 22.
    # HC-3b (2026-07-17): added top_code (age 90+ generalization) -> 22 + 1 = 23.
    # B-6 (2026-10-26): added tokenize (keyed vault substitution) -> 23 + 1 = 24.
    # MASK-VALUE-KEYED S6 (2026-12-21): nested is a user-set strategy -> 24 + 1 = 25.
    # MASK-KEEP.1 (2026-12-26): added email_mask -> 25 + 1 = 26.
    # MASK-KEEP.3 (2026-12-26): added ip_prefix -> 26 + 1 = 27.
    assert surface["mask"] == 27
    # SP-10 remediation (2026-06-28): derived wired into generate path -> 7 + 1 = 8.
    # SP-10b (2026-06-28): derived_aggregate wired into generate path -> 8 + 1 = 9.
    # SP-10c (2026-06-29): grouped_series, windowed_date, group_key -> 9 + 3 = 12.
    # GEN-TYPES E1 (2026-11-10): constant -> 12 + 1 = 13 (distribution was already listed as a
    # legacy ColumnGenerator key).
    # GEN-TYPES E3 (2026-11-12): lookup -> 13 + 1 = 14.
    # GEN-PROVIDERS E1 (2026-11-17): provider -> 14 + 1 = 15.
    # GEN-INHERIT E1 (2026-11-14): inherit -> 15 + 1 = 16 once both are on main.
    assert surface["generate"] == 16
    # GEN-PROVIDERS E3 (2026-11-23): person_first_name_female and _male -> 34 + 2 = 36.
    assert surface["providers"] == 36


def test_hero_has_input_output_and_audit_log(manifest):
    hero = manifest["hero"]
    assert hero["disguise"] == "hipaa"
    table_names = {t["name"] for t in hero["tables"]}
    assert {"members", "claims", "providers"} <= table_names
    members = next(t for t in hero["tables"] if t["name"] == "members")
    assert len(members["input"]) == len(members["output"]) >= 1
    # ssn is masked: at least one row's ssn changes.
    assert any(
        i["ssn"] != o["ssn"] for i, o in zip(members["input"], members["output"], strict=True)
    )
    assert len(hero["audit_log"]) >= 1
    assert isinstance(hero["invariants"], list) and hero["invariants"]


def test_capabilities_include_fpe_and_redact_with_invariants(manifest):
    caps = {c["id"]: c for c in manifest["capabilities"]}
    assert "mask.fpe" in caps and "mask.redact" in caps
    fpe = caps["mask.fpe"]
    assert fpe["kind"] == "mask"
    assert fpe["invariant"]
    assert fpe["config_yaml"].strip()
    assert len(fpe["input"]) == len(fpe["output"]) >= 1
    # fpe preserves length on the masked column.
    col = fpe["column"]
    assert all(len(i[col]) == len(o[col]) for i, o in zip(fpe["input"], fpe["output"], strict=True))
    # redact replaces the value (output differs from input).
    red = caps["mask.redact"]
    rcol = red["column"]
    assert all(i[rcol] != o[rcol] for i, o in zip(red["input"], red["output"], strict=True))


def test_every_mask_strategy_is_proven_or_waived(gen, manifest):
    m = gen._capability_matrix_module()
    registry_strategies = {name for name, _gdpr in m._mask_strategies()}
    proven = {c["id"].split(".", 1)[1] for c in manifest["capabilities"] if c["kind"] == "mask"}
    waived = gen.WAIVED_MASK_STRATEGIES
    missing = registry_strategies - proven - waived
    assert not missing, f"mask strategies with no proof and no waiver: {sorted(missing)}"
    assert waived <= registry_strategies, (
        f"waiver names not in registry: {sorted(waived - registry_strategies)}"
    )


def test_providers_and_generation_strategies_listed(manifest):
    provs = manifest["providers"]
    assert len(provs) == manifest["surface"]["providers"]
    assert all("name" in p and "backend" in p for p in provs)
    gens = manifest["generation_strategies"]
    assert "sequence" in gens and "categorical" in gens and "faker" in gens


def test_benchmarks_are_dated_and_sourced(manifest):
    benches = manifest["benchmarks"]
    # The list may be empty: a figure is published only when a run whose method
    # it honestly describes exists. Whatever is present must carry its provenance.
    assert isinstance(benches, list)
    for b in benches:
        assert b["measured_at"], "benchmark missing measured_at"
        assert b["source"], "benchmark missing source"
        assert b["throughput"]
        assert b["shape"]


def test_proof_manifest_is_up_to_date(manifest):
    expected = json.dumps(manifest, indent=2, sort_keys=False) + "\n"
    assert MANIFEST.exists(), f"{MANIFEST} is missing. Run `python scripts/gen_proof_manifest.py`."
    actual = MANIFEST.read_text(encoding="utf-8")
    assert actual == expected, (
        "docs/proof-manifest.json is stale: regenerate with "
        "`python scripts/gen_proof_manifest.py` and commit the result."
    )


def test_build_is_called_only_in_the_module_fixture():
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    callers: list[str] = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "build"
            ):
                callers.append(fn.name)
    # Nested defs are walked once per enclosing def, so test the set of callers and the
    # count of distinct call nodes separately.
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "build"
    ]
    assert len(calls) == 1, f"expected one build() call, found {len(calls)}"
    assert set(callers) == {"_build_once"}, f"build() called from {sorted(set(callers))}"


def test_build_ran_under_strict_safe_text(_built: dict[str, Any], manifest: dict[str, Any]):
    assert _built["strict"] is True


def test_each_test_gets_its_own_copy(_built: dict[str, Any], manifest: dict[str, Any]):
    built = _built["built"][1]
    assert manifest == built
    assert manifest is not built
    assert manifest["hero"] is not built["hero"]
    assert manifest["capabilities"] is not built["capabilities"]
