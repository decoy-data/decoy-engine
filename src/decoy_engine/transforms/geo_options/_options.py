"""The options of `geo_generalize`: the levels, what each option accepts, and the one check."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine import reasons
from decoy_engine._config_text import ConfigPosition, Problem, config_position, config_refusal
from decoy_engine._safe_text import SafeText
from decoy_engine.contracts.option_row import (
    Checked,
    OptionProblem,
    OptionSpec,
    OptionType,
    joined_names,
)
from decoy_engine.plan._errors import PlanCompileError, refusal_error
from decoy_engine.transforms.zip_codes import LARGE_AREA_PEOPLE

# Supported geo types.
GEO_TYPE_NAMES = (SafeText.const("zip"), SafeText.const("lat_lng"))

# The cascade level that ends every cascade.
_SUPPRESS_NAME = SafeText.const("suppress")
# The other levels, as text for a message. For lat_lng each has its H3 resolution.
ZIP_LEVEL_NAMES = (SafeText.const("zip5"), SafeText.const("zip3"), SafeText.const("state"))
_H3_RESOLUTIONS = (
    (SafeText.const("h3_resolution_9"), 9),
    (SafeText.const("h3_resolution_7"), 7),
    (SafeText.const("h3_resolution_5"), 5),
)
H3_LEVEL_NAMES = tuple(name for name, _ in _H3_RESOLUTIONS)
H3_LEVEL_TO_RESOLUTION: dict[str, int] = {str(name): res for name, res in _H3_RESOLUTIONS}

# All valid cascade level names across all types.
ZIP_LEVELS = frozenset(map(str, (*ZIP_LEVEL_NAMES, _SUPPRESS_NAME)))
H3_LEVELS = frozenset(map(str, (*H3_LEVEL_NAMES, _SUPPRESS_NAME)))

# Default HIPAA Safe Harbor population threshold: a geographic unit of 20,000 persons or fewer
# must be generalised to a coarser level (45 CFR 164.514(b)(2)(i)(B)).
HIPAA_K_THRESHOLD: int = LARGE_AREA_PEOPLE
# A group of one row is every row, so the lowest count that hides anything is 2.
MIN_K_THRESHOLD = 2


def cascade_problem(cfg: Mapping[str, Any]) -> str | None:
    """The plan reason of a `cascade` that the `type` cannot run, or None.

    A cascade is a list of the levels of its type. `suppress` is in it once and is the last level:
    every value stops there, so a level after it would never be used.
    """
    cascade = cfg.get("cascade")
    if not isinstance(cascade, (list, tuple)) or not cascade:
        return reasons.plan.GEO_GENERALIZE_INVALID_CASCADE
    if "suppress" not in cascade:
        return reasons.plan.GEO_GENERALIZE_MISSING_SUPPRESS
    levels = ZIP_LEVELS if cfg.get("type") == "zip" else H3_LEVELS
    if any(not isinstance(level, str) or level not in levels for level in cascade):
        return reasons.plan.GEO_GENERALIZE_INVALID_CASCADE_LEVEL
    if cascade.index("suppress") != len(cascade) - 1:
        return reasons.plan.GEO_GENERALIZE_INVALID_CASCADE
    return None


# The options of the strategy: plan compile and `validate_geo_generalize_config` judge the same three.
GEO_GENERALIZE_OPTIONS = (
    OptionSpec(
        SafeText.const("type"),
        (OptionType.TEXT,),
        required=True,
        choices=GEO_TYPE_NAMES,
        checked=Checked.ROW,
        reason=reasons.plan.GEO_GENERALIZE_UNSUPPORTED_TYPE,
    ),
    OptionSpec(
        SafeText.const("cascade"),
        (OptionType.LIST,),
        required=True,
        valid=SafeText.literal_template(
            "a list of levels that ends with suppress. The levels of type zip are {zip}, and those "
            "of type lat_lng are {h3}",
            texts={"zip": joined_names(ZIP_LEVEL_NAMES), "h3": joined_names(H3_LEVEL_NAMES)},
        ),
        rule=cascade_problem,
        checked=Checked.ROW,
        reason=reasons.plan.GEO_GENERALIZE_INVALID_CASCADE,
    ),
    OptionSpec(
        SafeText.const("k_threshold"),
        (OptionType.WHOLE_NUMBER,),
        default=HIPAA_K_THRESHOLD,
        minimum=MIN_K_THRESHOLD,
        valid=SafeText.const("a whole number of 2 or more"),
        checked=Checked.ROW,
        weakens=True,
    ),
)


def _refusal(at: ConfigPosition, found: OptionProblem) -> PlanCompileError:
    return refusal_error(
        reasons.plan.STRATEGY_OPTION_VALUE_REASONS[found.reason],
        config_refusal(at, Problem.NOT_ALLOWED),
    )


def validate_geo_generalize_config(cfg: Mapping[str, Any]) -> None:
    """Refuse a config with a value that `GEO_GENERALIZE_OPTIONS` does not accept.

    Called at execution time, pre-mutation, before any row is processed. Plan compile refuses the
    same values first.

    Raises:
        PlanCompileError: Any validation failure. It never shows the value.
    """
    for spec in GEO_GENERALIZE_OPTIONS:
        found = spec.problem(cfg)
        if found is not None:
            at = config_position("provider_config", str(spec.name))
            raise _refusal(at, found)
