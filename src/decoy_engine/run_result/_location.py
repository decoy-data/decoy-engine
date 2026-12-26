"""The one rule for a location a run result records.

A location parameter is recorded as its file name when it is provably local, else as the
placeholder. The ``Location`` type accepts exactly what this rule would produce, so binding and
validation cannot disagree and no second structural check exists.

Pattern: the allowlist of ``reasons._location``, as the default export applies it. The result is
a value ``records.export_name`` leaves unchanged, so an export never edits a recorded location. The file name is never taken first, since a URL's
last segment can be a token.
"""

from __future__ import annotations

from typing import Final

from decoy_engine.reasons import REMOTE_LOCATION, is_remote

__all__ = ["is_recordable_location", "recorded_location"]

_MAX_NAME_LEN: Final = 255


def recorded_location(raw: str) -> str:
    """What a location leaves a run result or a default export as. Total: it never raises."""
    if not isinstance(raw, str) or is_remote(raw):
        return REMOTE_LOCATION
    parts = [p for p in raw.replace("\\", "/").split("/") if p]
    name = parts[-1] if parts else raw
    if not name or len(name) > _MAX_NAME_LEN or name in (".", ".."):
        return REMOTE_LOCATION
    return name


def is_recordable_location(value: str) -> bool:
    """True when ``value`` is a form ``recorded_location`` leaves as it is."""
    return recorded_location(value) == value
