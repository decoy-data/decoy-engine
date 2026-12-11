"""BV-10 (1.1d), characterization: the engine at the base refuses `global_settings.behavior_version`.

This pins what happens when a 1.1 pipeline, which carries the key, runs on a 1.0 engine: the
validated route (`parse_pipeline_config`) rejects it as an unknown key under `global_settings`.
There is no mutation by design. The test is meant to go red when BV-E1 adds the key; BV-E1 then
replaces it with BV-2 (refusal of unlisted versions) and BV-4 (the default is accepted).
Plan: docs/plans/2026-12-10-1-1d-behavior-version.md, section 6, row BV-10.
"""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine.config import PipelineConfigError, parse_pipeline_config

# A distinctive value: the refusal must name the key, never echo what was submitted for it.
_VERSION_VALUE = "1.0-bv10-canary"


def _config(global_settings: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": global_settings,
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": "./t.csv"}},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "c",
                        "strategy": "replace_with_synthetic",
                        "provider": "person_first_name",
                    }
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": "./out.csv"}},
    }


def test_config_without_the_key_validates() -> None:
    """Control: the fixture is valid, so the refusal below is caused by the key alone."""
    parse_pipeline_config(_config({"seed": 42}))


@pytest.mark.parametrize("value", [_VERSION_VALUE, "1.0", 1, None])
def test_behavior_version_key_is_refused_on_the_validated_route(value: object) -> None:
    with pytest.raises(PipelineConfigError) as exc_info:
        parse_pipeline_config(_config({"seed": 42, "behavior_version": value}))

    problems = exc_info.value.problems
    assert [(p.code, p.location) for p in problems] == [
        ("extra_forbidden", "global_settings.behavior_version")
    ]
    assert _VERSION_VALUE not in str(exc_info.value)
