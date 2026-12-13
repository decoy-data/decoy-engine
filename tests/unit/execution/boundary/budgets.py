"""The committed diff budget of every routing 1.x slice.

Plan: docs/plans/2026-12-10-routing-1x.md section 10 (last column) and 4.3. One line per slice:
`(scenario, field pattern, kind)`. A scenario is a name or `"*"`. A field pattern is a tuple of
path segments where `"*"` is one segment and a trailing `"**"` is any rest; nothing is a glob.
A slice with no line has the budget "none". This file changes only with a reviewed edit to the
plan, and never in a PR that touches `src/`; `scripts/dev/check_boundary_diff.py` enforces both.

This file is plain data: the checker runs it from a git blob in an empty namespace, so it
imports nothing.
"""

from __future__ import annotations

KINDS = ("evidence", "lane", "order", "rebaseline")

# Field paths where the unified slice and the oracle already differ on main for an admitted job.
# U0 fills this in from a run on main; until then no `lane` diff is allowed anywhere.
LANE_DIFF_PATHS: tuple[tuple[str, ...], ...] = ()

_QM = "quality_metrics"
_ACTIVATION = (_QM, "unified_slice_activation", "**")
_DECLINE = (_QM, "unified_slice_decline", "**")
_BY_TABLE = (
    (_QM, "unified_slice_by_table", "**"),
    (_QM, "unified_slice_decline_by_table", "**"),
)
_MULTI_TABLE = (
    "ff_multi_table",
    "ff_multi_table_three",
    "ff_multi_table_one_declines",
    "ff_multi_table_split",
    "ff_multi_table_split_small_residual",
)
_QUARANTINE = ("ff_quarantine_format_error", "ff_quarantine_no_row_error", "ff_validators_pass")


def _lines(
    scenarios: tuple[str, ...], fields: tuple[tuple[str, ...], ...], kind: str
) -> tuple[tuple[str, tuple[str, ...], str], ...]:
    return tuple((s, f, kind) for s in scenarios for f in fields)


BUDGETS = {
    # C0 re-baselines three existing record kinds and adds new scenarios (4.2, section 10).
    "C0": (
        ("*", ("tables", "*", "field_metadata"), "rebaseline"),
        ("*", ("sink_tables", "*", "field_metadata"), "rebaseline"),
        ("f_row_error_fails_closed", ("records", "**"), "rebaseline"),
        ("f_row_error_fails_closed_streamed", ("records", "**"), "rebaseline"),
    ),
    "F0": (),
    "F1": (
        *_lines(
            ("fk_stream_split", "fk_stream_both_roles"),
            ((_QM, "chunked_route", "**"), (_QM, "chunked_route_by_table", "**")),
            "evidence",
        ),
        ("f_fk_stream_python_and_payload", ("exception", "**"), "order"),
    ),
    "F2": (),
    "P0": (),
    "P1": (),
    "P2": _lines(("ff_decline_one_column_hash",), ((_QM, "full_frame_columns", "**"),), "evidence"),
    "P3": (),
    "U0": (),
    "U1": (),
    "U2a": (
        *_lines(_QUARANTINE, (_ACTIVATION, _DECLINE), "evidence"),
        *_lines(_QUARANTINE, LANE_DIFF_PATHS, "lane"),
        ("f_slice_validator_and_row_error", ("exception", "**"), "order"),
    ),
    "U2b": (
        *_lines(("ff_fidelity", "ff_post_validation"), (_ACTIVATION, _DECLINE), "evidence"),
        *_lines(("ff_fidelity", "ff_post_validation"), LANE_DIFF_PATHS, "lane"),
    ),
    "U3a": (),
    "U3b": (
        *_lines(_MULTI_TABLE, (*_BY_TABLE, _DECLINE), "evidence"),
        *_lines(_MULTI_TABLE, LANE_DIFF_PATHS, "lane"),
        *_lines(_MULTI_TABLE, (("warnings", "**"), ("row_errors", "**")), "order"),
        ("f_multi_table_two_fail", ("exception", "**"), "order"),
        ("f_multi_table_two_fail_swapped", ("exception", "**"), "order"),
    ),
    "U3c": (),
}
