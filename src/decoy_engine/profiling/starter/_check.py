"""Validate a starter config: a namespace placeholder must be the only thing that fails it.

Split out of `_starter_config` to keep that module within its size budget; the direct-module cap
of `profiling/` keeps it here. Public names are re-exported there.
"""

from __future__ import annotations

import copy
from typing import Any

from decoy_engine import reasons
from decoy_engine.config import (
    NAMESPACE_PLACEHOLDER_PREFIX,
    PipelineConfig,
    PipelineConfigError,
    parse_pipeline_config,
)
from decoy_engine.safe_output import ConfigProblem

__all__ = ["check_starter_config", "swap_placeholder_namespaces"]

_CHECK_NAMESPACE = "starter-check"


def _problems_of(raw: dict[str, Any]) -> tuple[ConfigProblem, ...] | None:
    """The value-free problems `raw` fails with, or None when it validates."""
    try:
        parse_pipeline_config(raw)
    except PipelineConfigError as err:
        return err.problems
    return None


def swap_placeholder_namespaces(config: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """A copy of `config` with every placeholder namespace set to a real one, and how many."""
    swapped = copy.deepcopy(config)
    placeholders = 0
    for table in swapped["tables"]:
        for column in table["columns"]:
            if str(column.get("namespace", "")).startswith(NAMESPACE_PLACEHOLDER_PREFIX):
                column["namespace"] = _CHECK_NAMESPACE
                placeholders += 1
    return swapped, placeholders


def check_starter_config(config: dict[str, Any]) -> PipelineConfig:
    """Validate the config; a placeholder must be the only thing that fails it.

    A failure here is a builder bug, so the error names codes and locations, never values.
    """
    expected = str(reasons.config.NAMESPACE_PLACEHOLDER_UNSET)
    swapped, placeholders = swap_placeholder_namespaces(config)
    failed = _problems_of(swapped)
    if failed is not None:
        raise PipelineConfigError.from_problems(failed, prefix="starter config failed validation")
    validated = parse_pipeline_config(swapped)
    if not placeholders:
        return validated
    problems = _problems_of(config)
    if problems is None:
        raise PipelineConfigError("starter config accepted a placeholder namespace")
    if problems and all(p.code == expected for p in problems):
        return validated
    raise PipelineConfigError.from_problems(problems, prefix="starter config failed validation")
