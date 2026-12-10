"""BV-1, BV-4, BV-5: an explicit "1.0" is the no-key config to every hash and every compile entry.

Goldens in `golden/` were recorded on the base head (before the key existed), with the engine
version field fixed. They must hold on every later head.
Plan: docs/plans/2026-12-10-1-1d-behavior-version.md, sections A.2, A.4 and 6.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from decoy_engine import pipeline_config_hash
from decoy_engine.config import parse_pipeline_config
from decoy_engine.errors import PipelineValidationError
from decoy_engine.generation._pinned_compile import (
    compile_pinned_plan,
    compile_pinned_plan_with_generation,
)
from decoy_engine.generation.synthesize import generate_tables
from decoy_engine.plan import _compile as compile_module
from decoy_engine.plan._serialize import plan_from_yaml, plan_to_yaml
from tests.parity._fr0_support import fingerprints
from tests.unit.behavior import _support as s

CODE = "behavior_version_unknown"
# The hash of each config with no key, recorded on the base head.
MAIN_CONFIG_HASH = {"mask": "309cf8ed2d6b866ffab6ae26a60b4d07980e03bd4d2149561338584465900d3d"}
_NAMES = sorted(s.CONFIGS)


def _golden(name: str, route: str = "plan") -> str:
    return (s.GOLDEN / f"{name}_{route}.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", _NAMES)
def test_bv1_the_config_hash_ignores_an_explicit_default(name: str, tmp_path: Path) -> None:
    config = s.CONFIGS[name]() if name != "mask" else s.mask_config(tmp_path)
    plain = pipeline_config_hash(config)
    assert pipeline_config_hash(s.with_version(config, "1.0")) == plain
    # The same through the validated model, whose dump keeps the authored key.
    dump = parse_pipeline_config(s.with_version(config, "1.0")).model_dump()
    assert dump["global_settings"]["behavior_version"] == "1.0"
    assert pipeline_config_hash(dump) == pipeline_config_hash(
        parse_pipeline_config(config).model_dump()
    )
    if name in MAIN_CONFIG_HASH:
        assert plain == MAIN_CONFIG_HASH[name]


@pytest.mark.parametrize("name", _NAMES)
def test_bv4_a_direct_compile_matches_the_main_golden_with_and_without_the_key(name: str) -> None:
    config = s.CONFIGS[name]()
    assert plan_to_yaml(s.compile_raw(config)) == _golden(name)
    assert plan_to_yaml(s.compile_raw(s.with_version(config, "1.0"))) == _golden(name)


@pytest.mark.parametrize("name", _NAMES)
def test_bv4_the_validated_route_matches_the_main_golden(name: str, tmp_path: Path) -> None:
    base = s.CONFIGS[name]() if name != "mask" else s.mask_config(tmp_path)
    for config in (base, s.with_version(base, "1.0")):
        dump = parse_pipeline_config(config).model_dump()
        assert plan_to_yaml(s.compile_raw(dump)) == _golden(name, "validated")


def test_bv4_the_generate_plan_embeds_the_config_without_the_key() -> None:
    plan = s.compile_raw(s.with_version(s.generate_config(), "1.0"))
    assert plan.generation is not None
    assert "behavior_version" not in plan.generation.config_json
    assert "behavior_version" not in json.loads(plan.generation.config_json)["global_settings"]


def test_bv4_the_pinned_entry_on_a_dict_parsed_from_yaml_matches_the_no_key_result() -> None:
    import yaml

    base = s.generate_config()
    base["global_settings"]["reference_date"] = "2026-01-01T00:00:00Z"
    plain = compile_pinned_plan_with_generation(base)
    parsed: dict[str, Any] = yaml.safe_load(yaml.safe_dump(s.with_version(base, "1.0")))
    keyed = compile_pinned_plan_with_generation(parsed)
    assert keyed.generation.config_json == plain.generation.config_json
    assert keyed.pinned == plain.pinned
    assert "behavior_version" not in keyed.generation.config_json


@pytest.mark.parametrize("name", ["generate"])
def test_bv4_write_reload_and_generate_give_the_same_bytes(name: str) -> None:
    from tests.parity import _f0_fixtures as fx

    plain = s.compile_raw(s.CONFIGS[name]())
    keyed = s.compile_raw(s.with_version(s.CONFIGS[name](), "1.0"))
    reloaded = plan_from_yaml(plan_to_yaml(keyed))
    key = fx.pinned_derive_key
    expected = fingerprints(generate_tables(plain, derive_key=key, instance_default_locale="en_US"))
    for plan in (keyed, reloaded):
        got = fingerprints(generate_tables(plan, derive_key=key, instance_default_locale="en_US"))
        assert got == expected


def test_bv4_a_mask_run_gives_the_same_output_digest_with_and_without_the_key(
    tmp_path: Path,
) -> None:
    config = s.mask_config(tmp_path)
    plain = s.output_digests(parse_pipeline_config(config).model_dump())
    keyed = s.output_digests(parse_pipeline_config(s.with_version(config, "1.0")).model_dump())
    assert keyed == plain
    assert plain == {"mask": MAIN_MASK_OUTPUT_DIGEST}


MAIN_MASK_OUTPUT_DIGEST = "31d8eada01636a53dc8684476556db7f5e1b002a5adea5ca522fc7933072ecaf"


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


def _refused(call: Any) -> PipelineValidationError:
    with pytest.raises(PipelineValidationError) as raised:
        call()
    assert raised.value.code == CODE
    assert s.CANARY not in str(raised.value)
    assert "1.0" in str(raised.value)  # the newest version the engine lists
    return raised.value  # type: ignore[no-any-return]


def test_bv5_every_compile_entry_refuses_an_unlisted_version_before_a_snapshot_read() -> None:
    config = _unlisted_generate_config()
    _refused(lambda: s.compile_raw(config))
    _refused(lambda: compile_pinned_plan(config))
    _refused(lambda: compile_pinned_plan_with_generation(config))


def test_bv5_the_validated_route_refuses_before_any_compile() -> None:
    from decoy_engine.config import PipelineConfigError

    with pytest.raises(PipelineConfigError):
        parse_pipeline_config(s.with_version(s.mask_config(), s.CANARY))


def _calls(source: str, function: str) -> dict[str, list[int]]:
    func = next(
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.FunctionDef) and n.name == function
    )
    lines: dict[str, list[int]] = {}
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", None))
            if name:
                lines.setdefault(name, []).append(node.lineno)
    return lines


def test_bv5_admit_is_the_first_step_of_compile_plan() -> None:
    """Sentry: `admit` (resolve, then drop the default) runs before any check, hash or snapshot read."""
    source = Path(compile_module.__file__).read_text(encoding="utf-8")
    lines = _calls(source, "compile_plan")
    first = min(lines["admit"])
    for later in ("refuse_unreleased_delivery", "_hash_config", "pin_and_check_snapshots"):
        assert first < min(lines[later]), later


def test_bv5_admit_resolves_before_it_drops_the_default() -> None:
    from decoy_engine.behavior import _registry

    lines = _calls(Path(_registry.__file__).read_text(encoding="utf-8"), "admit")
    assert min(lines["resolve"]) < min(lines["without_default"])


def test_bv1_the_config_hash_function_drops_the_default_through_the_one_helper() -> None:
    source = Path(compile_module.__file__).read_text(encoding="utf-8")
    assert "without_default" in _calls(source, "_hash_config")
