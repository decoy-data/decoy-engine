"""The engine-owned, versioned registry of machine-readable reason codes (F29).

One catalog assigns every reason a stable ``(namespace, code)`` identity, a fixed safe summary,
a kind, the phases it may occur in and, per phase, a severity, outcome category and retry class.
Producers reference the symbols in the namespace modules below (``reasons.runtime.X``); the
symbol's value is the legacy wire string, so existing ``.code`` values are unchanged byte for byte.

Codes are append-only. A retired code stays readable as a tombstone with its replacement link.
Nothing here imports execution, planning, the CLI or the platform: it is a leaf that they import.
Consumers (CLI, platform) read the published manifest instead of keeping a second taxonomy.
"""

from __future__ import annotations

from decoy_engine._safe_text._name import MAX_NAME_LEN, approve_name
from decoy_engine.reasons import (
    config,
    connector,
    decoy,
    evidence,
    physical,
    plan,
    platform,
    post_scan,
    pre_scan,
    provider,
    quality,
    route,
    runtime,
    safe_output,
    subset,
    verification,
    warning,
)
from decoy_engine.reasons._identity import (
    REASONS,
    REGISTRY_SCHEMA,
    ReasonRef,
    UnknownReasonError,
    get_reason,
    reason_ref_payload,
    require_known,
)
from decoy_engine.reasons._location import REMOTE_LOCATION, is_remote, local_form
from decoy_engine.reasons._record import (
    COUNT_KEYS,
    MAX_COUNTS,
    REGISTRY_VERSION_RE,
    CleanupState,
    Operation,
    PublicationState,
    ReasonContext,
    ReasonRecord,
    approve_ref,
)
from decoy_engine.reasons._record import _is_count as is_count
from decoy_engine.reasons._refusal import (
    CodedRefusal,
    TypeProblem,
    refusal_boundary,
    type_problem_text,
)
from decoy_engine.reasons._registry import (
    EVENT_SCHEMA_VERSION,
    REASON_SCHEMA_VERSION,
    REGISTRY_VERSION,
    catalog_summary,
    check_integrity,
    find,
    freeze_catalog,
    get,
    is_registered,
    lookup,
    manifest,
    namespaces,
    pending_summary_edits,
    safe_reason_summary,
    specs,
)
from decoy_engine.reasons._types import (
    UNRELEASED,
    Kind,
    Outcome,
    Phase,
    PhaseRule,
    ReasonCode,
    ReasonSpec,
    RetryClass,
    Severity,
)

__all__ = [
    "COUNT_KEYS",
    "EVENT_SCHEMA_VERSION",
    "MAX_COUNTS",
    "MAX_NAME_LEN",
    "REASONS",
    "REASON_SCHEMA_VERSION",
    "REGISTRY_SCHEMA",
    "REGISTRY_VERSION",
    "REGISTRY_VERSION_RE",
    "REMOTE_LOCATION",
    "UNRELEASED",
    "CleanupState",
    "CodedRefusal",
    "Kind",
    "Operation",
    "Outcome",
    "Phase",
    "PhaseRule",
    "PublicationState",
    "ReasonCode",
    "ReasonContext",
    "ReasonRecord",
    "ReasonRef",
    "ReasonSpec",
    "RetryClass",
    "Severity",
    "TypeProblem",
    "UnknownReasonError",
    "approve_name",
    "approve_ref",
    "catalog_summary",
    "check_integrity",
    "config",
    "connector",
    "decoy",
    "evidence",
    "find",
    "get",
    "get_reason",
    "is_count",
    "is_registered",
    "is_remote",
    "local_form",
    "lookup",
    "manifest",
    "namespaces",
    "pending_summary_edits",
    "physical",
    "plan",
    "platform",
    "post_scan",
    "pre_scan",
    "provider",
    "quality",
    "reason_ref_payload",
    "refusal_boundary",
    "require_known",
    "route",
    "runtime",
    "safe_output",
    "safe_reason_summary",
    "specs",
    "subset",
    "type_problem_text",
    "verification",
    "warning",
]

freeze_catalog()  # after every catalog module above has declared its reasons
