"""The exact diffs the slice under test causes, inside its budget (`budgets.py`).

Plan: docs/plans/2026-12-10-routing-1x.md 4.3. Each slice replaces this file with its own `SLICE`
and entries `(scenario, field pattern, kind, reason)`. `scripts/dev/check_boundary_diff.py` fails
on a diff with no entry, on an entry with no diff, and when `SLICE` is not the slice under test.
Plain data: the checker runs it from a git blob, so it imports nothing.
"""

from __future__ import annotations

SLICE = "C0"

ALLOWED = (
    (
        "*",
        ("tables", "*", "field_metadata"),
        "rebaseline",
        "field metadata joins the table projection",
    ),
    (
        "*",
        ("sink_tables", "*", "field_metadata"),
        "rebaseline",
        "same key on tables read from a sink",
    ),
    (
        "f_row_error_fails_closed",
        ("records", "**"),
        "rebaseline",
        "ordered row-error records",
    ),
    (
        "f_row_error_fails_closed_streamed",
        ("records", "**"),
        "rebaseline",
        "ordered row-error records",
    ),
)
