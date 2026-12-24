"""Coded refusals about a source table, shared by the source readers and their callers.

Lives in `io` so a reader in this package can refuse without importing from `profile`.
"""

from __future__ import annotations

from decoy_engine.errors import PipelineValidationError


def source_refusal(code: str, table: str, detail: str) -> PipelineValidationError:
    """The one constructor of source refusals: coded, names the table, no value."""
    return PipelineValidationError(f"{code}: source {table} {detail}", code=code)
