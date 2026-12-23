"""BV-3: the frozen config schema gains one optional property, and the contract says so."""

from __future__ import annotations

from pathlib import Path

from decoy_engine import PipelineConfig

ROOT = Path(__file__).resolve().parents[3]


def test_bv3_the_schema_has_one_optional_behavior_version_property() -> None:
    schema = PipelineConfig.model_json_schema(mode="validation")
    settings = schema["$defs"]["GlobalSettings"]
    assert "behavior_version" in settings["properties"]
    assert "behavior_version" not in settings.get("required", [])


def test_bv3_the_compatibility_contract_names_the_key_and_its_refusal() -> None:
    text = (ROOT / "docs" / "compatibility-contract.md").read_text(encoding="utf-8")
    assert "global_settings.behavior_version" in text
    assert "config.behavior_version_unknown" in text


def test_the_schema_enum_equals_the_registry_list() -> None:
    from decoy_engine.behavior import VERSIONS

    schema = PipelineConfig.model_json_schema(mode="validation")
    prop = schema["$defs"]["GlobalSettings"]["properties"]["behavior_version"]
    assert prop["enum"] == list(VERSIONS)
    assert prop["type"] == "string"
