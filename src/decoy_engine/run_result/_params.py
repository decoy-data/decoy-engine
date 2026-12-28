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
from dataclasses import dataclass, field
from typing import Final, Literal

from pydantic_core import PydanticCustomError

from decoy_engine._canonical import canonical_json_bytes
from decoy_engine.reasons import REMOTE_LOCATION
from decoy_engine.run_result._location import recorded_location
from decoy_engine.run_result._model import ParamBinding, ParamSource, RunResult
from decoy_engine.safe_output import scan_locator

__all__ = ["BoundParams", "RawParam", "bind_params"]

_DOMAIN: Final = "decoy-run-params/v1"


@dataclass(frozen=True)
class RawParam:
    """A resolved parameter. ``role`` comes from the declared parameter type, never from the
    string. A ``secret_ref`` takes no string: ``bind_params`` refuses one. ``raw`` is left out of
    ``repr``, so a location that holds a credential does not reach a log through this object."""

    name: str
    source: ParamSource
    role: Literal["location", "secret_ref"]
    raw: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class BoundParams:
    params: tuple[ParamBinding, ...]
    fingerprint: str

    def recorded_in(self, document: RunResult) -> RunResult:
        """`document` with the bindings and their fingerprint, checked as a whole again. A run
        with no declared parameter skips this step, and its document has neither key."""
        fields = {**dict(document), "params": self.params, "params_fingerprint": self.fingerprint}
        fields["schema"] = fields.pop("schema_tag")
        return RunResult(**fields)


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
    # Refused before any model sees it, so no error object carries the reference.
    if any(i.role == "secret_ref" and i.raw is not None for i in raw):
        raise PydanticCustomError("param_secret_ref", "a secret reference takes no value")
    # The binding model refuses a missing or non-string value on a location.
    bindings = tuple(
        ParamBinding(name=i.name, source=i.source, kind="secret_ref")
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
