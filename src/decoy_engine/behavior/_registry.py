"""The closed list of behavior versions, the resolver, and the default-dropping helper.

A version is a release name, and one exists only for a release that changed behavior. The list
has one entry. The key `global_settings.behavior_version` is optional; a missing
key and the default `"1.0"` mean the same config, so `without_default` removes the default before a
config is hashed or embedded in a plan. No other module holds a version literal.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from decoy_engine import reasons
from decoy_engine._config_text import Problem, config_refusal, config_root_position
from decoy_engine.errors import PipelineValidationError

# A second entry also needs its own handling in the plan format, the snapshot format, fit and
# generate, pinned plans and run records; tests/unit/behavior/test_registry.py fails on any other
# tuple.
VERSIONS: Final[tuple[str, ...]] = ("1.0",)
DEFAULT_VERSION: Final[str] = VERSIONS[0]
NEWEST_VERSION: Final[str] = VERSIONS[-1]

_KEY = "behavior_version"
_SECTION = "global_settings"


class _Missing:
    """The type of `MISSING`: a key the config does not carry, which is not the value `None`."""

    def __repr__(self) -> str:
        return "MISSING"


MISSING: Final = _Missing()


def is_listed(value: object) -> bool:
    """True when `value` is a version this engine lists. A missing key is not a value."""
    return isinstance(value, str) and value in VERSIONS


def resolve(value: object = MISSING) -> str:
    """The version `value` names: the default for a missing key, else the listed version.

    Anything else is refused with `config.behavior_version_unknown`. The text lists the versions
    this engine knows and never the submitted value, so a mistyped secret does not echo.
    """
    if value is MISSING:
        return DEFAULT_VERSION
    if is_listed(value):
        return str(value)
    refusal = config_refusal(
        config_root_position("global_settings", "behavior_version"),
        Problem.NOT_ALLOWED,
        choices=VERSIONS,
        code=reasons.config.BEHAVIOR_VERSION_UNKNOWN,
    )
    raise PipelineValidationError(
        refusal.text, path=refusal.key, code=reasons.config.BEHAVIOR_VERSION_UNKNOWN
    )


def without_default(config: Mapping[str, Any]) -> Mapping[str, Any]:
    """`config` with `global_settings.behavior_version` removed when it equals the default.

    The one helper every config hash goes through. The caller's mapping is never edited: a
    changed copy is returned, and the same object when there is nothing to remove. A value that is
    not the default stays, so a hash cannot hide an unlisted version (`resolve` refuses it first).
    """
    settings = config.get(_SECTION)
    if not isinstance(settings, Mapping) or settings.get(_KEY, MISSING) != DEFAULT_VERSION:
        return config
    kept = {k: v for k, v in settings.items() if k != _KEY}
    return {**config, _SECTION: kept}


def admit(config: dict[str, Any]) -> dict[str, Any]:
    """The compile entry's first step: refuse an unlisted version, then drop the default.

    Returns `config` itself when there is nothing to drop, else a shallow copy without it, so the
    caller's mapping is never edited. The version is read from the raw mapping, so every caller of
    `compile_plan` is covered, not only the validated route.
    """
    settings = config.get(_SECTION)
    resolve(settings.get(_KEY, MISSING) if isinstance(settings, Mapping) else MISSING)
    stripped = without_default(config)
    return config if stripped is config else dict(stripped)
