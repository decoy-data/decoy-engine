"""Safe output (F31): closed, validated records that carry no exception text or cell value.

``SafeEvent`` holds only exact, bounded fields (a registry reason, a closed exception label, an
approved step name, closed counts and flags); ``safe_error_type`` labels an exception by exact
type; ``validation_problems`` turns a Pydantic ``ValidationError`` into value-free
``ConfigProblem`` records. The wire functions arrive with the line serializer.
``output_schema`` and ``output_table`` apply the one rule for the key/value metadata of a
published Parquet file (see ``_file_metadata``). ``SafeRecordFilter`` rewrites log records so a
handler prints exception type labels, never exception text.
"""

from __future__ import annotations

from decoy_engine._config_text import yaml_error_text
from decoy_engine._error_base import safe_text_of
from decoy_engine._safe_text import (
    WITHHELD,
    SafeCount,
    SafeName,
    SafePath,
    SafeText,
    register_mint_callers,
    strict_checks,
    strict_checks_enabled,
)
from decoy_engine._safe_text._locator import LocatorKind, LocatorScan, scan_locator
from decoy_engine.safe_output import _memory_fit as _memory_fit
from decoy_engine.safe_output._closed_text import safe_error_label, safe_reason_summary
from decoy_engine.safe_output._event import EventKind, Flag, SafeEvent, StepRef
from decoy_engine.safe_output._exception import SafeErrorType, safe_error_type
from decoy_engine.safe_output._file_metadata import (
    attach_output_metadata,
    output_schema,
    output_table,
    read_projection,
    sanitized_schema_metadata,
)
from decoy_engine.safe_output._log_filter import SafeRecordFilter
from decoy_engine.safe_output._render import render_failure
from decoy_engine.safe_output._validation import (
    ConfigProblem,
    validation_problems,
    validation_structure,
)

__all__ = [
    "WITHHELD",
    "ConfigProblem",
    "EventKind",
    "Flag",
    "LocatorKind",
    "LocatorScan",
    "SafeCount",
    "SafeErrorType",
    "SafeEvent",
    "SafeName",
    "SafePath",
    "SafeRecordFilter",
    "SafeText",
    "StepRef",
    "attach_output_metadata",
    "output_schema",
    "output_table",
    "read_projection",
    "register_mint_callers",
    "render_failure",
    "safe_error_label",
    "safe_error_type",
    "safe_reason_summary",
    "safe_text_of",
    "sanitized_schema_metadata",
    "scan_locator",
    "strict_checks",
    "strict_checks_enabled",
    "validation_problems",
    "validation_structure",
    "yaml_error_text",
]
