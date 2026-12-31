"""Where a hard memory cap on the isolated child can be set.

macOS refuses every finite `RLIMIT_DATA` and `RLIMIT_AS` with `ValueError`, so a child that
sets one stops before it starts. `run_pipeline_isolated` promises a ceiling, so it refuses
there; the probe, which only measures, runs its sample without one.
"""

from __future__ import annotations

from decoy_engine import reasons
from decoy_engine._execution_error import ExecutionError
from decoy_engine.fileaccess import host_is_darwin


def cap_supported() -> bool:
    return not host_is_darwin()


def require_cap_support(mem_cap_bytes: int | None) -> None:
    """Refuse a requested cap that the child could not set, before one starts."""
    if mem_cap_bytes is not None and not cap_supported():
        raise ExecutionError(code=reasons.runtime.ISOLATED_MEMORY_CAP_UNSUPPORTED)
