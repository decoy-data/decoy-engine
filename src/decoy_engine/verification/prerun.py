"""The pre-run check of unmasked sensitive columns: the coverage rule plus the value origins.

`check_unmasked_columns` is the entry point a caller uses. Which rows of a column the run
replaces comes from `plan.column_access.ValueOrigins`, the walk `unmask` reverses by, so the two
cannot disagree. It sits here because that walk is above `profiling`, where the coverage rule
lives.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from decoy_engine.plan.column_access import MaskedRows, ValueOrigins
from decoy_engine.profiling import PreScanVerdict, evaluate_pre_scan
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.safe_output import safe_error_type

__all__ = ["check_unmasked_columns"]

_LOG = logging.getLogger(__name__)


def check_unmasked_columns(
    config: Mapping[str, Any], core: Mapping[str, Any], *, report_only: bool = False
) -> PreScanVerdict:
    """Which sensitive source columns does `config` leave unmasked. See `evaluate_pre_scan`.

    `config` is a validated config dict and `core` a `scan-set/v1` core of its mask sources.
    With `report_only` the verdict never blocks, and a check that raises gives `not_run`.
    """
    try:
        masked = _masked_rows(config, core)
        return evaluate_pre_scan(config, core, report_only=report_only, masked_rows=masked)
    except Exception as exc:
        if not report_only:
            raise
        # The class name only: a message can quote a cell.
        _LOG.warning("pre-run check did not run error=%s", safe_error_type(exc).value)
        return PreScanVerdict.not_run()


def _masked_rows(
    config: Mapping[str, Any], core: Mapping[str, Any]
) -> dict[str, dict[str, MaskedRows]]:
    origins = ValueOrigins.from_config(config, get_default_registry())
    return {
        table["name"]: {
            field["name"]: origins.masked_rows(table["name"], field["name"])
            for field in table.get("fields") or ()
        }
        for table in core.get("tables") or ()
    }
