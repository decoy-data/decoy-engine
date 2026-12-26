"""A config with no behavior-version key and one with `"1.0"` give the same bytes everywhere.

Config hashes, plans and outputs, on every compile entry. The goldens in `golden/` and the digests
below fix the engine version field, so only a change to what the engine computes moves them.
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import yaml

import decoy_engine
from decoy_engine import pipeline_config_hash
from decoy_engine.config import PipelineConfigError, parse_pipeline_config
from decoy_engine.errors import PipelineValidationError
from decoy_engine.generation._pinned_compile import (
    compile_pinned_plan,
    compile_pinned_plan_with_generation,
)
from decoy_engine.generation._reproducibility import build_envelope
from decoy_engine.generation.synthesize import generate_tables
from decoy_engine.plan import _compile as compile_module
from decoy_engine.plan._serialize import plan_from_yaml, plan_to_yaml
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import fingerprints
from tests.unit.behavior import _support as s
from tests.unit.config.test_scan_ml_hash_stability import BASELINE, LEGACY_RAW, _config_fixtures

MAIN_CONFIG_HASH = {
    "generate": "0cb46bb17f581b95e1981f8001dd8e060758694fe3d222727953f15e792a68a5",
    "mask": "309cf8ed2d6b866ffab6ae26a60b4d07980e03bd4d2149561338584465900d3d",
}
MAIN_MASK_OUTPUT_DIGEST = "31d8eada01636a53dc8684476556db7f5e1b002a5adea5ca522fc7933072ecaf"
MAIN_GENERATE_OUTPUT_DIGEST = "ecb015be4a7b76b403074382375db0cc05d30b699ac3946fd285edc9c95a3abb"
_NAMES = sorted(s.CONFIGS)
_KEYS = [{}, {"behavior_version": "1.0"}]
_KEY_IDS = ["no-key", "default"]
CODE = "behavior_version_unknown"


def _with(config: dict[str, Any], key: dict[str, str]) -> dict[str, Any]:
    return s.with_version(config, key["behavior_version"]) if key else config


def _golden(name: str, route: str = "plan") -> str:
    return (s.GOLDEN / f"{name}_{route}.yaml").read_text(encoding="utf-8")


def _base(name: str, root: Path) -> dict[str, Any]:
    return s.mask_config(root) if name == "mask" else s.CONFIGS[name]()


@pytest.mark.parametrize("name", _NAMES)
def test_bv1_the_config_hash_ignores_an_explicit_default(name: str, tmp_path: Path) -> None:
    config = _base(name, tmp_path)
    keyed = s.with_version(config, "1.0")
    assert pipeline_config_hash(config) == MAIN_CONFIG_HASH[name]
    assert pipeline_config_hash(keyed) == MAIN_CONFIG_HASH[name]
    # The same through the validated model, whose dump keeps the authored key.
    dump = parse_pipeline_config(keyed).model_dump()
    assert dump["global_settings"]["behavior_version"] == "1.0"
    assert pipeline_config_hash(dump) == pipeline_config_hash(
        parse_pipeline_config(config).model_dump()
    )


def test_bv1_every_hash_stability_config_keeps_its_hash_with_the_default() -> None:
    legacy = parse_pipeline_config(s.with_version(LEGACY_RAW, "1.0")).model_dump()
    assert pipeline_config_hash(legacy) == BASELINE["pipeline_config_hash"]
    fixtures = _config_fixtures()
    assert fixtures
    for name, raw in fixtures:
        keyed = dict(raw)
        keyed["global_settings"] = {**(raw.get("global_settings") or {}), "behavior_version": "1.0"}
        assert pipeline_config_hash(keyed) == pipeline_config_hash(raw), name


@pytest.mark.parametrize("key", _KEYS, ids=_KEY_IDS)
@pytest.mark.parametrize("name", _NAMES)
def test_bv4_a_direct_compile_matches_the_golden(name: str, key: dict[str, str]) -> None:
    assert plan_to_yaml(s.compile_raw(_with(s.CONFIGS[name](), key))) == _golden(name)


@pytest.mark.parametrize("key", _KEYS, ids=_KEY_IDS)
@pytest.mark.parametrize("name", _NAMES)
def test_bv4_the_validated_route_matches_the_golden(
    name: str, key: dict[str, str], tmp_path: Path
) -> None:
    dump = parse_pipeline_config(_with(_base(name, tmp_path), key)).model_dump()
    assert plan_to_yaml(s.compile_raw(dump)) == _golden(name, "validated")


def test_bv4_the_pinned_entry_on_a_dict_parsed_from_yaml_matches_the_no_key_result() -> None:
    base = s.generate_config()
    base["global_settings"]["reference_date"] = "2026-01-01T00:00:00Z"
    plain = compile_pinned_plan_with_generation(base)
    parsed: dict[str, Any] = yaml.safe_load(yaml.safe_dump(s.with_version(base, "1.0")))
    keyed = compile_pinned_plan_with_generation(parsed)
    assert keyed.generation.config_json == plain.generation.config_json
    assert keyed.pinned == plain.pinned
    assert "behavior_version" not in keyed.generation.config_json


def _generate_digest(plan: Any) -> str:
    got = fingerprints(
        generate_tables(plan, derive_key=fx.pinned_derive_key, instance_default_locale="en_US")
    )
    return hashlib.sha256(json.dumps(got, sort_keys=True).encode()).hexdigest()


@pytest.mark.parametrize("key", _KEYS, ids=_KEY_IDS)
def test_bv4_a_written_and_reloaded_generate_plan_gives_the_recorded_output(
    key: dict[str, str],
) -> None:
    plan = s.compile_raw(_with(s.generate_config(), key))
    assert _generate_digest(plan) == MAIN_GENERATE_OUTPUT_DIGEST
    assert _generate_digest(plan_from_yaml(plan_to_yaml(plan))) == MAIN_GENERATE_OUTPUT_DIGEST


@pytest.mark.parametrize("key", _KEYS, ids=_KEY_IDS)
def test_bv4_a_mask_run_gives_the_recorded_output(key: dict[str, str], tmp_path: Path) -> None:
    dump = parse_pipeline_config(_with(s.mask_config(tmp_path), key)).model_dump()
    assert s.output_digests(dump) == {"mask": MAIN_MASK_OUTPUT_DIGEST}


def test_the_reproducibility_envelope_digest_ignores_an_explicit_default() -> None:
    config = s.generate_config()
    keyed = s.with_version(config, "1.0")
    assert build_envelope(keyed).config_digest == build_envelope(config).config_digest


def _unlisted_generate_config() -> dict[str, Any]:
    """An unlisted version beside a statistical column whose snapshot file does not exist.

    If the version were checked after the snapshot read, the missing file would be the error.
    """
    config = s.with_version(s.generate_config(), s.CANARY)
    config["global_settings"]["reference_date"] = "2026-01-01T00:00:00Z"
    config["tables"][0]["generate_columns"].append(
        {"name": "x", "type": "statistical", "snapshot_file": "/nonexistent/bv-snapshot.json"}
    )
    return config


@pytest.mark.parametrize(
    "entry", [s.compile_raw, compile_pinned_plan, compile_pinned_plan_with_generation]
)
def test_bv5_every_compile_entry_refuses_an_unlisted_version(entry: Any) -> None:
    with pytest.raises(PipelineValidationError) as raised:
        entry(_unlisted_generate_config())
    assert raised.value.code == CODE
    assert s.CANARY not in str(raised.value)
    assert "1.0" in str(raised.value)  # the version the engine lists


def test_bv5_the_validated_route_refuses_before_any_compile() -> None:
    with pytest.raises(PipelineConfigError):
        parse_pipeline_config(s.with_version(s.mask_config(), s.CANARY))


def _called(func: ast.AST) -> dict[str, list[ast.Call]]:
    calls: dict[str, list[ast.Call]] = {}
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            if name:
                calls.setdefault(name, []).append(node)
    return calls


def _functions() -> dict[str, ast.AST]:
    root = Path(decoy_engine.__file__).parent
    found: dict[str, ast.AST] = {}
    for path in sorted(root.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found[f"{path.relative_to(root).as_posix()}::{node.name}"] = node
    return found


def test_bv5_admit_is_the_first_step_of_compile_plan() -> None:
    """`admit` (resolve, then drop the default) runs before any check, hash or snapshot read."""
    calls = _called(_functions()["plan/_compile.py::compile_plan"])
    first = calls["admit"][0].lineno
    for later in ("config_bindings", "_hash_config", "pin_and_check_snapshots"):
        assert first < min(call.lineno for call in calls[later]), later
    assert Path(compile_module.__file__).name == "_compile.py"


def test_bv5_admit_resolves_before_it_drops_the_default() -> None:
    calls = _called(_functions()["behavior/_registry.py::admit"])
    assert calls["resolve"][0].lineno < calls["without_default"][0].lineno


_ENCODERS = ("canonical_json_bytes", "canonical_config_bytes", "seed_fingerprint_bytes", "dumps")
# Functions that hash a whole config mapping, each through `without_default`.
_THROUGH_THE_HELPER = {
    "behavior/_registry.py::admit",
    "execution/physical/_inputs.py::_canonical_config_json",
    "generation/_reproducibility.py::build_envelope",
    "plan/_compile.py::_hash_config",
}
# Functions that encode something called `config` and need no helper.
_EXEMPT = {
    # A provider's own `config`, not the pipeline's.
    "generation/pool/_builder.py::_config_hash",
    # Embeds the mapping `compile_plan` has already passed through `admit`, or on a stored-plan
    # load the one that plan already embeds.
    "plan/_generation.py::build_generation_plan",
    # The encoder `_hash_config` hands its stripped mapping to.
    "plan/checks/_config_json.py::canonical_config_bytes",
}


def test_every_function_that_hashes_a_config_mapping_drops_the_default() -> None:
    helper_callers: set[str] = set()
    encoders: set[str] = set()
    for key, func in _functions().items():
        calls = _called(func)
        if "without_default" in calls:
            helper_callers.add(key)
        for name in _ENCODERS:
            for call in calls.get(name, []):
                named = {
                    getattr(n, "id", getattr(n, "attr", None))
                    for arg in call.args[:1]
                    for n in ast.walk(arg)
                }
                if named & {"config", "semantic_config"}:
                    encoders.add(key)
    assert helper_callers == _THROUGH_THE_HELPER
    assert encoders - _THROUGH_THE_HELPER == _EXEMPT
