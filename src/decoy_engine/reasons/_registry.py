"""The reason registry: declaration, lookup, manifest and the safe fallback.

Every ``(namespace, code)`` is declared once, at import time, by a catalog module. Declaration
rejects a duplicate identity, so two producers cannot silently share or re-define a code.
Entries are never removed: a retired code is kept as a tombstone with its replacement link.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from types import MappingProxyType

from decoy_engine._safe_text import SafeText
from decoy_engine.reasons._types import (
    Kind,
    Outcome,
    Phase,
    PhaseRule,
    ReasonCode,
    ReasonSpec,
    RetryClass,
    Severity,
)

REGISTRY_VERSION = "1.49.0"
REASON_SCHEMA_VERSION = 1
EVENT_SCHEMA_VERSION = 1
# Released identities whose summary carries an editorial correction the next release ships as a
# patch. Release prep empties the set when it stamps the registry.
PENDING_SUMMARY_EDITS: frozenset[tuple[str, str]] = frozenset(
    {
        ("runtime", "declared_currency_invalid"),
        ("runtime", "declared_date_invalid"),
        ("runtime", "declared_decimal_invalid"),
        ("runtime", "declared_integer_invalid"),
    }
)

_SPECS: dict[tuple[str, str], ReasonSpec] = {}
_BY_CODE: dict[str, list[ReasonSpec]] = {}
# A read-only copy of each summary string, taken once after the catalog modules have declared
# their reasons. It holds no ``ReasonSpec``, so changing a spec later cannot change it.
# ``safe_reason_summary`` reads only this copy, so a reason declared later (by any
# spelling) is registered for every other use but its summary can never be sealed as safe text.
_SNAPSHOT: Mapping[tuple[str, str], str] | None = None


def symbol_for(code: str) -> str:
    """The default module attribute for a wire string: upper case, non-identifier characters to ``_``."""
    sym = re.sub(r"[^0-9A-Za-z]", "_", code).upper()
    return f"_{sym}" if sym[:1].isdigit() else sym


def declare(spec: ReasonSpec) -> ReasonCode:
    """Register ``spec`` and return its wire string. A repeated identity is a programming error."""
    if spec.identity in _SPECS:
        raise ValueError(f"reason {spec.namespace}.{spec.code} is declared twice")
    _SPECS[spec.identity] = spec
    _BY_CODE.setdefault(spec.code, []).append(spec)
    return ReasonCode(spec.code, spec.namespace)


def freeze_catalog() -> None:
    """Take the catalog snapshot. ``reasons/__init__`` calls it once, last; a second call is a no-op."""
    global _SNAPSHOT
    if _SNAPSHOT is None:
        _SNAPSHOT = MappingProxyType({k: str(v.summary) for k, v in _SPECS.items()})


def catalog_snapshot() -> Mapping[tuple[str, str], str]:
    """The snapshot (empty before it is taken). The summary sentry reads the same copy."""
    return _SNAPSHOT if _SNAPSHOT is not None else MappingProxyType({})


def catalog_summary(namespace: str, code: str) -> str | None:
    """The snapshot summary for ``(namespace, code)``; ``None`` for a pair that was not declared
    at import. It never reads ``_SPECS`` or a ``ReasonSpec``."""
    return catalog_snapshot().get((namespace, code))


_KEY_TYPES = (str, ReasonCode)


def safe_reason_summary(namespace: str, code: str) -> SafeText | None:  # pragma: no mutate block
    """The catalog summary of a reason declared at import, or ``None``: the closed text source.

    Named in ``_safe_text._closed.CLOSED_SOURCES``, the only place that may call
    ``SafeText.from_closed_source``; it sits in the registry tier so the coded exception families
    can seal their text from it, and ``safe_output`` re-exports the same function object.
    ``namespace`` and ``code`` are exact ``str`` or ``ReasonCode`` and only select an entry of the
    import-time snapshot; the text comes from that entry. The closed-sources baseline pins the
    body hash, so edit it only with an owner row for the new hash. The ``pragma`` keeps
    ``mutmut`` from rewriting the body; the mutations are run by hand.
    """
    if type(namespace) not in _KEY_TYPES or type(code) not in _KEY_TYPES:
        return None
    summary = catalog_summary(str(namespace), str(code))
    if summary is None:
        return None
    text = SafeText.from_closed_source(summary)
    return text if isinstance(text, SafeText) else None


class Declarer:
    """Builds the specs of one catalog section that shares a namespace, owner and profile."""

    def __init__(
        self,
        namespace: str,
        owner: str,
        *,
        kind: Kind,
        phases: tuple[Phase, ...],
        severity: Severity,
        outcome: Outcome,
        retry: RetryClass,
    ) -> None:
        self._namespace = namespace
        self._owner = owner
        self._kind = kind
        self._phases = phases
        self._severity = severity
        self._outcome = outcome
        self._retry = retry

    def __call__(
        self,
        code: str,
        summary: str,
        *,
        symbol: str | None = None,
        kind: Kind | None = None,
        phases: tuple[Phase, ...] | None = None,
        severity: Severity | None = None,
        outcome: Outcome | None = None,
        retry: RetryClass | None = None,
        context: tuple[str, ...] = (),
        since: str = "1.0.0",
        deprecated_in: str | None = None,
        replaced_by: tuple[str, str] | None = None,
    ) -> ReasonCode:
        rules = tuple(
            PhaseRule(
                phase,
                severity or self._severity,
                outcome or self._outcome,
                retry or self._retry,
            )
            for phase in (phases or self._phases)
        )
        return declare(
            ReasonSpec(
                namespace=self._namespace,
                code=code,
                symbol=symbol or symbol_for(code),
                summary=summary,
                owner=self._owner,
                kind=kind or self._kind,
                rules=rules,
                context=context,
                since=since,
                deprecated_in=deprecated_in,
                replaced_by=replaced_by,
            )
        )


def get(namespace: str, code: str) -> ReasonSpec:
    """The entry for ``(namespace, code)``; ``KeyError`` when it was never declared."""
    return _SPECS[(namespace, code)]


def find(namespace: str, code: object) -> ReasonSpec | None:
    """Like :func:`get` but total: ``None`` for an unregistered or non-string code."""
    if not isinstance(code, str):
        return None
    return _SPECS.get((namespace, code))


def lookup(code: object) -> tuple[ReasonSpec, ...]:
    """Every entry whose wire string is ``code``, across namespaces."""
    if not isinstance(code, str):
        return ()
    return tuple(_BY_CODE.get(code, ()))


def is_registered(code: object, namespaces: Iterable[str] | None = None) -> bool:
    """Whether ``code`` is an engine-registered wire string (optionally within ``namespaces``).

    Character shape is not trust: an exception from a parser or a user callback can carry a
    data-derived ``code`` that is still lowercase and underscores. Only registry membership is.
    """
    specs = lookup(code)
    if namespaces is None:
        return bool(specs)
    allowed = set(namespaces)
    return any(s.namespace in allowed for s in specs)


def specs() -> tuple[ReasonSpec, ...]:
    """Every entry, tombstones included, ordered by identity."""
    return tuple(_SPECS[k] for k in sorted(_SPECS))


def pending_summary_edits() -> frozenset[tuple[str, str]]:
    """The ``(namespace, code)`` identities whose summary correction awaits a release."""
    return PENDING_SUMMARY_EDITS


def namespaces() -> tuple[str, ...]:
    return tuple(sorted({ns for ns, _ in _SPECS}))


def manifest() -> dict[str, object]:
    """The deterministic, JSON-safe catalog export that the compatibility fixture pins."""
    entries = []
    for spec in specs():
        entries.append(
            {
                "namespace": spec.namespace,
                "code": spec.code,
                "symbol": spec.symbol,
                "summary": spec.summary,
                "owner": spec.owner,
                "kind": spec.kind.value,
                "rules": [
                    {
                        "phase": r.phase.value,
                        "severity": r.severity.value,
                        "outcome": r.outcome.value,
                        "retry": r.retry.value,
                    }
                    for r in spec.rules
                ],
                "context": list(spec.context),
                "since": spec.since,
                "deprecated_in": spec.deprecated_in,
                "replaced_by": list(spec.replaced_by) if spec.replaced_by else None,
            }
        )
    return {
        "registry_version": REGISTRY_VERSION,
        "reason_schema_version": REASON_SCHEMA_VERSION,
        "event_schema_version": EVENT_SCHEMA_VERSION,
        "entries": entries,
    }


def check_integrity(catalog: Iterable[ReasonSpec] | None = None) -> list[str]:
    """Structural problems in the catalog (the live one by default); empty means consistent."""
    problems: list[str] = []
    if catalog is None:
        by_id = dict(_SPECS)
    else:
        by_id = {}
        for spec in catalog:
            if spec.identity in by_id:
                problems.append(f"{spec.namespace}.{spec.code}: duplicate identity in the catalog")
            else:
                by_id[spec.identity] = spec
    for spec in by_id.values():
        name = f"{spec.namespace}.{spec.code}"
        if not spec.rules:
            problems.append(f"{name}: no phase rules")
        if spec.replaced_by is None:
            continue  # live, or retired with no successor
        if spec.deprecated_in is None:
            problems.append(f"{name}: a replacement is only meaningful on a deprecated entry")
        end = by_id.get(spec.replaced_by)
        if end is None:
            problems.append(f"{name}: replacement {spec.replaced_by} is not a declared identity")
            continue
        seen = {spec.identity}
        # A tombstone's shipped pin cannot move, so a chain may be any length: walk to a
        # terminal entry or a repeated identity rather than a fixed number of links.
        while end is not None and end.deprecated_in is not None:
            nxt = end.replaced_by
            if nxt is None:
                break
            if end.identity in seen:
                problems.append(f"{name}: replacement chain loops")
                end = None
                break
            seen.add(end.identity)
            end = by_id.get(nxt)
        if end is not None and end.deprecated_in is not None:
            problems.append(f"{name}: replacement chain has no live end")
    return problems
