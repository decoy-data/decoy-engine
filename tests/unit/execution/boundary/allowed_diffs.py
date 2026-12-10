"""The exact diffs the slice under test causes, inside its budget (`budgets.py`).

Plan: docs/plans/2026-12-10-routing-1x.md 4.3. Each slice replaces this list with its own
entries; `scripts/dev/check_boundary_diff.py` fails on a diff with no entry and on an entry with
no diff. C0 (this list) re-baselines three existing record kinds.
"""

from __future__ import annotations

from tests.unit.execution.boundary.budgets import Entry

ALLOWED: tuple[Entry, ...] = (
    Entry(
        "*", "tables.*.field_metadata", "rebaseline", "field metadata joins the table projection"
    ),
    Entry("*", "sink_tables.*.field_metadata", "rebaseline", "same key on tables read from a sink"),
    Entry("f_row_error_fails_closed", "records*", "rebaseline", "ordered row-error records"),
    Entry(
        "f_row_error_fails_closed_streamed", "records*", "rebaseline", "ordered row-error records"
    ),
)
