"""The pre-run check of unmasked sensitive columns: the coverage rule plus the writer query.

`check_unmasked_columns` is the entry point a caller uses. It sits here because the writer query
(`plan.column_access`) is above `profiling`, where the coverage rule lives.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from decoy_engine.profiling import PreScanVerdict, evaluate_pre_scan

__all__ = ["check_unmasked_columns"]


def check_unmasked_columns(
    config: Mapping[str, Any], core: Mapping[str, Any], *, report_only: bool = False
) -> PreScanVerdict:
    """Which sensitive source columns does `config` leave unmasked. See `evaluate_pre_scan`.

    `config` is a validated config dict and `core` a `scan-set/v1` core of its mask sources.
    """
    return evaluate_pre_scan(config, core, report_only=report_only)
