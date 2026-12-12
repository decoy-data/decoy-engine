"""BV-2: `global_settings.behavior_version` is validated at parse, with a fixed refusal.

Replaces the BV-10 characterization test (the base refused the key as an unknown one).
Plan: docs/plans/2026-12-10-1-1d-behavior-version.md, sections A.1 and 6.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from decoy_engine.config import (
    GlobalSettings,
    PipelineConfig,
    PipelineConfigError,
    parse_pipeline_config,
)
from tests.unit.behavior._support import CANARY, mask_config, with_version

CODE = "behavior_version_unknown"


def test_the_listed_version_validates_and_the_dump_keeps_the_authored_key() -> None:
    cfg = parse_pipeline_config(with_version(mask_config(), "1.0"))
    assert cfg.global_settings.behavior_version == "1.0"
    assert cfg.model_dump()["global_settings"]["behavior_version"] == "1.0"
    assert cfg.model_dump_json().count('"behavior_version":"1.0"') == 1


def test_an_unset_key_is_left_out_of_every_dump() -> None:
    """Hash stability: a config with no key must dump as it does on main."""
    cfg = parse_pipeline_config(mask_config())
    assert "behavior_version" not in cfg.model_dump()["global_settings"]
    assert "behavior_version" not in cfg.model_dump_json()
    assert "behavior_version" not in GlobalSettings(seed=1).model_dump()


@pytest.mark.parametrize(
    "value", ["1.1", "", " ", "1.0 ", "1.00", "v1.0", CANARY, 1, 1.0, None, True, ["1.0"], {"a": 1}]
)
def test_bv2_an_unlisted_or_mistyped_version_is_refused_with_the_code(value: Any) -> None:
    with pytest.raises(PipelineConfigError) as raised:
        parse_pipeline_config(with_version(mask_config(), value))
    problems = raised.value.problems
    assert [(p.code, p.location) for p in problems] == [(CODE, "global_settings.behavior_version")]


def test_bv2_the_refusal_never_echoes_the_submitted_value() -> None:
    with pytest.raises(PipelineConfigError) as raised:
        parse_pipeline_config(with_version(mask_config(), CANARY))
    assert CANARY not in str(raised.value)
    assert all(CANARY not in p.text and "input_value" not in p.text for p in raised.value.problems)
    with pytest.raises(ValidationError) as direct:
        PipelineConfig.model_validate(with_version(mask_config(), CANARY))
    assert CANARY not in str(direct.value)
    assert [e["type"] for e in direct.value.errors()] == [CODE]


def test_direct_settings_validation_never_echoes_the_input() -> None:
    """An SDK client that shows `str(exc)` must not display a pasted credential."""
    from decoy_engine.config import GlobalSettings

    for call in (
        lambda: GlobalSettings(behavior_version=CANARY),
        lambda: GlobalSettings.model_validate({"behavior_version": CANARY}),
    ):
        with pytest.raises(ValidationError) as direct:
            call()
        assert CANARY not in str(direct.value)
        # `hide_input_in_errors` removes the input from the rendered text only; `errors()` keeps
        # it unless the caller passes `include_input=False`, which is Pydantic's own contract.
        assert CANARY not in repr(direct.value.errors(include_input=False))


def test_the_dp_settings_model_hides_its_input_too() -> None:
    from decoy_engine.config._global_settings import DpGenerateSettings

    with pytest.raises(ValidationError) as direct:
        DpGenerateSettings.model_validate({"epsilon": CANARY})
    assert CANARY not in str(direct.value)
