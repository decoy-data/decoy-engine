"""The pre-run check of unmasked sensitive columns: the coverage rule plus the value origins.

`check_unmasked_columns` is the entry point a caller uses. Which rows of a column the run takes a
kind out of comes from `plan.column_access.ValueOrigins`, the walk `unmask` reverses by, so the
two cannot disagree. A column that a `derive` transform makes carries the kinds of the source
columns its expression reads, because transforms run before any rule masks them. It sits here
because both are above `profiling`, where the coverage rule lives.
"""

from __future__ import annotations

import logging
import unicodedata
from collections.abc import Mapping
from typing import Any

from decoy_engine.plan.column_access import MaskedRows, ValueOrigins, predicate_names
from decoy_engine.profiling import PreScanVerdict, evaluate_pre_scan
from decoy_engine.profiling.pre_scan import PreScanKind
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.safe_output import safe_error_type

__all__ = ["check_unmasked_columns"]

_LOG = logging.getLogger(__name__)


def check_unmasked_columns(
    config: Mapping[str, Any],
    core: Mapping[str, Any],
    *,
    report_only: bool = False,
    registry: Any = None,
) -> PreScanVerdict:
    """Which sensitive source columns does `config` leave unmasked. See `evaluate_pre_scan`.

    `config` is a validated config dict and `core` a `scan-set/v1` core of its mask sources.
    With `report_only` the verdict never blocks, and a check that raises gives `not_run`. `registry` is
    the run's provider registry (the default one when omitted).
    """
    try:
        origins = ValueOrigins.from_config(config, registry or get_default_registry())

        def masked_rows(table: str, column: str, kind: PreScanKind | None) -> MaskedRows:
            asked = None if kind is None else (kind.detector_id, kind.source)
            return origins.masked_rows(table, column, asked)

        return evaluate_pre_scan(
            config,
            _with_derived(config, core),
            report_only=report_only,
            masked_rows=masked_rows,
        )
    except Exception as exc:
        if not report_only:
            raise
        # The class name only: a message can quote a cell.
        _LOG.warning("pre-run check did not run error=%s", safe_error_type(exc).value)
        return PreScanVerdict.not_run()


def _with_derived(config: Mapping[str, Any], core: Mapping[str, Any]) -> Mapping[str, Any]:
    """`core` with a field for every column a `derive` makes from flagged columns."""
    ops_of = {t["name"]: t.get("transforms") or [] for t in config.get("tables") or ()}
    tables = []
    for table in core.get("tables") or ():
        fields = {f["name"]: f for f in table.get("fields") or ()}
        for op in ops_of.get(table["name"], ()):
            if op.get("op") == "derive":
                fields[op["column"]] = _derived_field(op, fields)
        tables.append({**table, "fields": list(fields.values())})
    return {**core, "tables": tables}


def _derived_field(op: Mapping[str, Any], fields: Mapping[str, Any]) -> dict[str, Any]:
    """The flags of every column the expression can read. One that cannot be read reads all."""
    names = predicate_names(str(op.get("expression")))
    read = [
        f for n, f in fields.items() if names is None or unicodedata.normalize("NFKC", n) in names
    ]
    candidates = [f for f in read if f.get("pii_candidate") is True]
    hits = dict.fromkeys(h for f in candidates for h in f.get("detector_hits") or ())
    return {
        "name": op["column"],
        "pii_candidate": bool(candidates),
        "detector_hits": list(hits),
        "model_hits": [h for f in read for h in f.get("model_hits") or ()],
    }
