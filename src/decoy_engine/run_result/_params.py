"""Run parameters as the run result records them: bound once, recorded in export form.

A location parameter records only what a default export would leave of it (its file name, or the
placeholder), so an export never changes ``params``. A secret-reference parameter records its kind
alone. The fingerprint is computed here and nowhere else, over a preimage that is hashed and never
recorded, so it can tell two locations apart that record the same file name.

Pattern: the fingerprint follows the opaque digest of ``links.evidence.manifest_hash``; the
recorded form follows the allowlist rule of ``reasons._location``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

from pydantic_core import PydanticCustomError

from decoy_engine._canonical import canonical_json_bytes
from decoy_engine.reasons import REMOTE_LOCATION, is_remote
from decoy_engine.run_result._model import ParamBinding, ParamSource, is_recordable_location
from decoy_engine.safe_output import scan_locator

__all__ = ["BoundParams", "RawParam", "bind_params", "recorded_location"]

_DOMAIN: Final = "decoy-run-params/v1"


def recorded_location(raw: str) -> str:
    """What a location leaves a run result or a default export as: its file name when it is
    provably local and the name is recordable, else the placeholder. Total: it never raises.

    The file name is never taken first, since a URL's last segment can be a token.
    """
    if not isinstance(raw, str) or is_remote(raw):
        return REMOTE_LOCATION
    parts = [p for p in raw.replace("\\", "/").split("/") if p]
    name = parts[-1] if parts else raw
    return name if is_recordable_location(name) else REMOTE_LOCATION


@dataclass(frozen=True)
class RawParam:
    """A resolved parameter. ``role`` comes from the declared parameter type, never from the
    string. A ``secret_ref`` takes no string, so none can reach this module."""

    name: str
    source: ParamSource
    role: Literal["location", "secret_ref"]
    raw: str | None = None


@dataclass(frozen=True)
class BoundParams:
    params: tuple[ParamBinding, ...]
    fingerprint: str


def _preimage_row(item: RawParam) -> dict[str, str]:
    if item.role == "secret_ref":
        return {"name": item.name, "kind": "secret_ref"}
    scan = scan_locator(item.raw or "")
    value = scan.shown if scan.published is not None else REMOTE_LOCATION
    return {"name": item.name, "value": value}


def bind_params(raw: Sequence[RawParam]) -> BoundParams:
    """The recorded bindings and the one fingerprint of a run's parameters.

    The fingerprint covers each name with its kind, or with the scanner's display form of its
    location (the placeholder when the scanner withholds it), sorted by name. The supplying layer
    is not hashed. The preimage never leaves this function.
    """
    if not raw:
        raise PydanticCustomError("params_empty", "there are no parameters to bind")
    # The binding model refuses a value on a secret reference and a missing or non-string value
    # on a location, so a role never decides what is recorded.
    bindings = tuple(
        ParamBinding(name=i.name, source=i.source, kind="secret_ref", value=i.raw)
        if i.role == "secret_ref"
        else ParamBinding(
            name=i.name,
            source=i.source,
            value=recorded_location(i.raw) if isinstance(i.raw, str) else i.raw,
        )
        for i in raw
    )
    rows = sorted((_preimage_row(i) for i in raw), key=lambda r: r["name"])
    digest = hashlib.sha256(canonical_json_bytes({"domain": _DOMAIN, "params": rows})).hexdigest()
    return BoundParams(params=bindings, fingerprint=f"sha256:{digest}")
