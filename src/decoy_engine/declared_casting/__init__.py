"""Declared parsing, casting and protected quarantine (F06).

One engine-owned boundary applies a column's versioned contract (``decoy_engine.contracts.
declared_casting``) before masking and renders it after. Public names are re-exported here; this
package imports no execution module at import time (route owners import it lazily), so it stays
a leaf of the dependency graph.
"""

from __future__ import annotations

from decoy_engine._lexeme import lexeme_columns_by_table, profile_descriptors
from decoy_engine.contracts.declared_casting import declared_needs_resident
from decoy_engine.declared_casting._boundary import (
    CastBatch,
    DeclaredCastRun,
    arrow_type,
    arrow_type_for_spec,
    open_cast_run,
)
from decoy_engine.declared_casting._catalog import (
    FormatDescriptor,
    capability_manifest,
    compile_formatter,
    compile_inverse,
    compile_parser,
    descriptor_for,
    descriptors,
    format_value,
    generated_value_spec,
    match_sentinel,
    max_rendered_width,
    output_width,
    parse_value,
    validate_format_spec,
    validate_sentinel_spec,
)
from decoy_engine.declared_casting._counts import CastIssue, CastIssueLedger
from decoy_engine.declared_casting._eligibility import (
    ROUTES,
    CastRouteDecision,
    RuntimeCapabilities,
    declared_route_guard,
    evaluate_declared_casting,
    preflight_declared_casting,
)
from decoy_engine.declared_casting._numeric import round_to_scale
from decoy_engine.declared_casting._quarantine_local import LocalProtectedQuarantineSink
from decoy_engine.declared_casting._quarantine_protocol import (
    OpaqueRetrievalToken,
    ProtectedQuarantineRuntime,
    ProtectedQuarantineSink,
    PurgeResult,
    QuarantineAccessContext,
    QuarantineCapability,
    QuarantineEnvelope,
    QuarantinePolicy,
    QuarantineReceipt,
    QuarantineRecord,
    QuarantineRun,
    QuarantineSession,
)
from decoy_engine.declared_casting._stream import stage_typed_sources
from decoy_engine.declared_casting._texts import (
    keep_source_texts,
    source_texts,
    stayed_rows,
    text_columns,
)
from decoy_engine.declared_casting._types import CastOutcome

__all__ = [
    "ROUTES",
    "CastBatch",
    "CastIssue",
    "CastIssueLedger",
    "CastOutcome",
    "CastRouteDecision",
    "DeclaredCastRun",
    "FormatDescriptor",
    "LocalProtectedQuarantineSink",
    "OpaqueRetrievalToken",
    "ProtectedQuarantineRuntime",
    "ProtectedQuarantineSink",
    "PurgeResult",
    "QuarantineAccessContext",
    "QuarantineCapability",
    "QuarantineEnvelope",
    "QuarantinePolicy",
    "QuarantineReceipt",
    "QuarantineRecord",
    "QuarantineRun",
    "QuarantineSession",
    "RuntimeCapabilities",
    "arrow_type",
    "arrow_type_for_spec",
    "capability_manifest",
    "compile_formatter",
    "compile_inverse",
    "compile_parser",
    "declared_needs_resident",
    "declared_route_guard",
    "descriptor_for",
    "descriptors",
    "evaluate_declared_casting",
    "format_value",
    "generated_value_spec",
    "keep_source_texts",
    "lexeme_columns_by_table",
    "match_sentinel",
    "max_rendered_width",
    "open_cast_run",
    "output_width",
    "parse_value",
    "preflight_declared_casting",
    "profile_descriptors",
    "round_to_scale",
    "source_texts",
    "stage_typed_sources",
    "stayed_rows",
    "text_columns",
    "validate_format_spec",
    "validate_sentinel_spec",
]
