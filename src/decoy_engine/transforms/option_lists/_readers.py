"""The config readers of the transforms refuse what plan compile refuses, from the same rows."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import ConfigPosition, Problem, config_position, config_refusal
from decoy_engine.contracts.option_row import OptionProblem
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.transforms.option_lists._strategies import STRATEGY_OPTION_KEYS

__all__ = ["refuse_wrong_options"]


def _refusal(at: ConfigPosition, found: OptionProblem) -> PlanCompileError:
    return refusal_error(
        reasons.plan.STRATEGY_OPTION_VALUE_REASONS[found.reason],
        config_refusal(at, Problem.NOT_ALLOWED),
    )


def refuse_wrong_options(strategy: str, cfg: Mapping[str, Any], *options: str) -> None:
    """Refuse the first of `options`, in the given order, whose value `strategy` cannot use.

    Raises:
        PlanCompileError: the reason of the option's description. It never shows the value.
    """
    specs = {str(spec.name): spec for spec in STRATEGY_OPTION_KEYS[strategy].specs}
    for option in options:
        found = specs[option].problem(cfg)
        if found is not None:
            raise _refusal(config_position("provider_config", option), found)
