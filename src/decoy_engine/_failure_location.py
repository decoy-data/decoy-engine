"""Name the table and column of a failure that a value caused.

The error carries them as `table` and `column`, and its reason record as `context.object_ref`
(`table.column`), the field a caller that shows only the reason can read. A name that fails
`approve_name` is left out; no cell and no path reaches either. The record goes through the
reason adapter's own channel, the one `tag_exception` uses.
"""

from __future__ import annotations

from typing import Any

from decoy_engine._safe_text._name import approve_name
from decoy_engine.reason_adapter import reason_from_exception, restore_capture
from decoy_engine.reasons import Phase, ReasonContext
from decoy_engine.reasons._record import approve_ref


def locate_failure(exc: BaseException, table: object, column: object) -> None:
    """Set `exc.table` and `exc.column` and put `table.column` on its reason record."""
    named: Any = exc
    named.table, named.column = approve_name(table), approve_name(column)
    context = None
    if named.table is not None and named.column is not None:
        ref = approve_ref(f"{named.table}.{named.column}")
        context = ReasonContext.build(object_ref=ref)
    restore_capture(exc, reason_from_exception(exc, phase=Phase.MASK, context=context))
