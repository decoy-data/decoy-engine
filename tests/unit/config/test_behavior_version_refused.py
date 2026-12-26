"""What an engine does with a `global_settings` key it does not know.

An engine without `behavior_version` treats it as an unknown key, so a pipeline that carries it is
refused there on the validated route and never runs with the line ignored.
"""

from __future__ import annotations

import pytest

from decoy_engine.config import PipelineConfigError, parse_pipeline_config
from tests.unit.behavior._support import CANARY, mask_config


def test_bv10_an_unknown_global_setting_is_refused_on_the_validated_route() -> None:
    config = mask_config()
    config["global_settings"]["behavior_version_of_a_later_engine"] = CANARY

    with pytest.raises(PipelineConfigError) as raised:
        parse_pipeline_config(config)

    assert [(p.code, p.location) for p in raised.value.problems] == [
        ("extra_forbidden", "global_settings.behavior_version_of_a_later_engine")
    ]
    assert CANARY not in str(raised.value)
