"""The bytes a config with no behavior-version key gives: config hashes, plans and outputs.

The goldens in `golden/` and the digests below fix the engine version field, so only a change to
what the engine computes moves them.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from decoy_engine import pipeline_config_hash
from decoy_engine.config import parse_pipeline_config
from decoy_engine.generation.synthesize import generate_tables
from decoy_engine.plan._serialize import plan_from_yaml, plan_to_yaml
from tests.parity import _f0_fixtures as fx
from tests.parity._fr0_support import fingerprints
from tests.unit.behavior import _support as s

MAIN_CONFIG_HASH = {
    "generate": "0cb46bb17f581b95e1981f8001dd8e060758694fe3d222727953f15e792a68a5",
    "mask": "309cf8ed2d6b866ffab6ae26a60b4d07980e03bd4d2149561338584465900d3d",
}
MAIN_MASK_OUTPUT_DIGEST = "31d8eada01636a53dc8684476556db7f5e1b002a5adea5ca522fc7933072ecaf"
MAIN_GENERATE_OUTPUT_DIGEST = "ecb015be4a7b76b403074382375db0cc05d30b699ac3946fd285edc9c95a3abb"
_NAMES = sorted(s.CONFIGS)


def _golden(name: str, route: str = "plan") -> str:
    return (s.GOLDEN / f"{name}_{route}.yaml").read_text(encoding="utf-8")


def _base(name: str, root: Path) -> dict[str, object]:
    return s.mask_config(root) if name == "mask" else s.CONFIGS[name]()


@pytest.mark.parametrize("name", _NAMES)
def test_the_config_hash_of_a_config_with_no_key(name: str, tmp_path: Path) -> None:
    assert pipeline_config_hash(_base(name, tmp_path)) == MAIN_CONFIG_HASH[name]


@pytest.mark.parametrize("name", _NAMES)
def test_a_direct_compile_matches_the_golden(name: str) -> None:
    assert plan_to_yaml(s.compile_raw(s.CONFIGS[name]())) == _golden(name)


@pytest.mark.parametrize("name", _NAMES)
def test_the_validated_route_matches_the_golden(name: str, tmp_path: Path) -> None:
    dump = parse_pipeline_config(_base(name, tmp_path)).model_dump()
    assert plan_to_yaml(s.compile_raw(dump)) == _golden(name, "validated")


def _generate_digest(plan: object) -> str:
    got = fingerprints(
        generate_tables(plan, derive_key=fx.pinned_derive_key, instance_default_locale="en_US")
    )
    return hashlib.sha256(json.dumps(got, sort_keys=True).encode()).hexdigest()


def test_a_written_and_reloaded_generate_plan_gives_the_recorded_output() -> None:
    plan = s.compile_raw(s.generate_config())
    assert _generate_digest(plan) == MAIN_GENERATE_OUTPUT_DIGEST
    assert _generate_digest(plan_from_yaml(plan_to_yaml(plan))) == MAIN_GENERATE_OUTPUT_DIGEST


def test_a_mask_run_gives_the_recorded_output(tmp_path: Path) -> None:
    dump = parse_pipeline_config(s.mask_config(tmp_path)).model_dump()
    assert s.output_digests(dump) == {"mask": MAIN_MASK_OUTPUT_DIGEST}
