"""The kind registry: one entry per record kind, the single source for everything per-kind.

The CLI's ``list --kind``, diff dispatch, export path stripping and the canary fixtures all read
a kind's spec from here instead of keeping their own table.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from decoy_engine import reasons
from decoy_engine.records._errors import RecordError
from decoy_engine.records._export_rules import ExportRule
from decoy_engine.records._grammar import family_major, is_kind, major_of

__all__ = ["KindSpec", "family_major", "kind_spec", "major_of", "register_kind", "registered_kinds"]

_registry: dict[str, KindSpec] = {}


@dataclass(frozen=True)
class KindSpec:
    """What this version knows about one kind.

    A reserved kind has no models: the name and its link types are stable now, and building a
    record of it is refused until its plan adds the model. ``path_fields`` are JSON-pointer
    patterns (``*`` matches every key or index) over the envelope, used by export.
    ``locator_fields`` use the same patterns for fields that locate a remote store but are not
    paths: export cannot reduce them, so a record that holds one is listed as unstripped.
    ``name_fields`` use the same patterns for loose names; a last segment ``~keys`` selects the
    keys of the map it reaches.
    ``read_aliases`` are exact older payload tags this kind reads with its current read model.
    Writers stamp only ``payload_schema``; an alias is never a family, so ``t-local-2`` is not
    read because ``t-local-1`` is.
    """

    kind: str
    payload_schema: str
    write_model: type[BaseModel] | None = None
    read_model: type[BaseModel] | None = None
    path_fields: tuple[str, ...] = ()
    locator_fields: tuple[str, ...] = ()
    name_fields: tuple[str, ...] = ()
    # How the default export proves a payload free of paths and values; required for a writable
    # kind, so a new kind cannot ship an export that strips only what was remembered.
    export_rule: ExportRule | None = None
    # A claim the payload makes that no export may carry unproven, even with ``keep_paths``;
    # it returns the payload with such claims dropped (a scan-set's unproven keys).
    claim_rule: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    # The model a default export's reduced payload must still fit, when the rule removes a field
    # the write model requires (a read model); the write model itself when unset.
    export_model: type[BaseModel] | None = None
    diff_rule: str | None = None
    canary_fixture: str | None = None
    read_aliases: frozenset[str] = frozenset()
    # The payload field that repeats the envelope tag (evidence: ``schema_version``), or None.
    inner_tag_field: str | None = None

    def is_read_alias(self, tag: object) -> bool:
        """Whether ``tag`` is one of this kind's exact read aliases (never a family match)."""
        return isinstance(tag, str) and tag in self.read_aliases

    def accepts_tag(self, tag: object) -> bool:
        """Whether ``tag`` is this kind's write tag or one of its exact read aliases. Export
        shares this check; the decoder asks ``is_read_alias`` first because an alias skips the
        family and minor checks."""
        return tag == self.payload_schema or self.is_read_alias(tag)

    def inner_tag_agrees(self, parsed: BaseModel, outer_tag: str) -> bool:
        """Whether the payload's own tag field, if this kind declares one, equals ``outer_tag``.

        The one check for build and decode, so a writer cannot stamp the older spelling and a
        stored record cannot disagree with its envelope."""
        return self.inner_tag_field is None or getattr(parsed, self.inner_tag_field) == outer_tag

    @property
    def reserved(self) -> bool:
        return self.write_model is None

    def __post_init__(self) -> None:
        if not is_kind(self.kind) or major_of(self.payload_schema) is None:
            raise ValueError("invalid kind spec")
        if (self.write_model is None) != (self.read_model is None):
            raise ValueError("a kind has both models or neither")
        if self.reserved and (
            self.read_aliases
            or self.inner_tag_field
            or self.path_fields
            or self.locator_fields
            or self.name_fields
            or self.export_rule
            or self.claim_rule
            or self.diff_rule
            or self.canary_fixture
        ):
            raise ValueError("a reserved kind declares no paths, diff rule or canary")
        own = major_of(self.payload_schema)
        for alias in self.read_aliases:
            parsed = major_of(alias)
            if parsed is None or alias == self.payload_schema:
                raise ValueError("a read alias is a valid tag other than the write tag")
            if own is not None and parsed[0] == own[0] and parsed[1] >= own[1]:
                # Same family at the same or a later major is not older: it keeps its
                # needs-newer handling.
                raise ValueError("a read alias is older than the write tag")
        if self.inner_tag_field is not None and not self.inner_tag_field.isidentifier():
            raise ValueError("the inner tag field is a field name")
        pointers = (*self.path_fields, *self.locator_fields, *self.name_fields)
        if any(not p.startswith("/payload/") for p in pointers):
            raise ValueError("path fields point into the payload")
        if any("~keys" in p.split("/")[:-1] for p in self.name_fields) or any(
            "~keys" in p.split("/") for p in (*self.path_fields, *self.locator_fields)
        ):
            raise ValueError("~keys ends a name pointer")
        if not self.reserved and (self.diff_rule is None or self.canary_fixture is None):
            raise ValueError("a writable kind declares a diff rule and a canary fixture")
        if not self.reserved and self.export_rule is None:
            raise ValueError("a writable kind declares a default-export rule")


def register_kind(spec: KindSpec) -> KindSpec:
    """Add ``spec`` and return it. A kind is registered once."""
    if spec.kind in _registry:
        raise ValueError("kind already registered")
    _registry[spec.kind] = spec
    return spec


def registered_kinds() -> tuple[KindSpec, ...]:
    """Every registered kind, sorted by name."""
    return tuple(_registry[k] for k in sorted(_registry))


def kind_spec(kind: str) -> KindSpec | None:
    """The spec of ``kind``, or ``None`` when this version does not know the name."""
    return _registry.get(kind)


def require_writable(kind: str) -> KindSpec:
    """The spec to build a record of ``kind`` from. Unknown names are refused; ``build`` refuses a
    reserved kind where it needs the write model."""
    spec = _registry.get(kind)
    if spec is None:
        raise RecordError(reasons.runtime.RECORD_INVALID, (("kind",),))
    return spec
