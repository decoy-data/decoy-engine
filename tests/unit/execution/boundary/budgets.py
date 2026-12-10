"""The committed diff budget of every routing 1.x slice.

Plan: docs/plans/2026-12-10-routing-1x.md section 10 (last column) and 4.3. One entry per
slice, scenario pattern, field pattern and kind. A slice's allowlist (`allowed_diffs.py`)
must stay inside its budget. This file changes only with a reviewed edit to the plan, and
never in a PR that touches `src/`; `scripts/dev/check_boundary_diff.py` enforces both.

Patterns are `fnmatch` patterns over scenario names and dotted field paths (`a.b`, `a[2]`).
A slice that lists no entry has the budget "none": every baseline stays byte-identical.
"""

from __future__ import annotations

from typing import NamedTuple

KINDS = ("evidence", "lane", "order", "rebaseline")


class Entry(NamedTuple):
    scenario: str
    field: str
    kind: str
    reason: str = ""


_BY_TABLE = ("quality_metrics.unified_slice_decline*", "quality_metrics.*by_table*")
_ROUTE_BLOCKS = (
    "quality_metrics.unified_slice_activation*",
    "quality_metrics.unified_slice_decline*",
)


def _evidence(scenarios: tuple[str, ...], fields: tuple[str, ...]) -> tuple[Entry, ...]:
    return tuple(Entry(s, f, "evidence") for s in scenarios for f in fields)


# Field paths where the unified slice and the oracle already differ on main for an admitted job.
# U0 fills this in from a run on main; until then no `lane` diff is allowed anywhere.
LANE_DIFF_PATHS: tuple[str, ...] = ()


def _lane(scenarios: tuple[str, ...]) -> tuple[Entry, ...]:
    return tuple(Entry(s, f, "lane") for s in scenarios for f in LANE_DIFF_PATHS)


BUDGETS: dict[str, tuple[Entry, ...]] = {
    # C0 re-baselines three existing records and adds new scenarios (4.2, section 10).
    "C0": (
        Entry("*", "tables.*.field_metadata", "rebaseline"),
        Entry("*", "sink_tables.*.field_metadata", "rebaseline"),
        Entry("f_row_error_fails_closed", "records*", "rebaseline"),
        Entry("f_row_error_fails_closed_streamed", "records*", "rebaseline"),
    ),
    "F0": (),
    "F1": (
        *_evidence(
            ("fk_stream_split", "fk_stream_both_roles"),
            ("quality_metrics.chunked_route*",),
        ),
        Entry("f_fk_stream_python_and_payload", "exception*", "order"),
    ),
    "F2": (),
    "P0": (),
    "P1": (),
    "P2": _evidence(("ff_decline_one_column_hash",), ("quality_metrics.full_frame_columns*",)),
    "P3": (),
    "U0": (),
    "U1": (),
    "U2a": (
        *_evidence(
            ("ff_quarantine_format_error", "ff_quarantine_no_row_error", "ff_validators_pass"),
            _ROUTE_BLOCKS,
        ),
        *_lane(("ff_quarantine_format_error", "ff_quarantine_no_row_error", "ff_validators_pass")),
        Entry("f_slice_validator_and_row_error", "exception*", "order"),
    ),
    "U2b": (
        *_evidence(("ff_fidelity", "ff_post_validation"), _ROUTE_BLOCKS),
        *_lane(("ff_fidelity", "ff_post_validation")),
    ),
    "U3a": (),
    "U3b": (
        *_evidence(
            (
                "ff_multi_table",
                "ff_multi_table_three",
                "ff_multi_table_one_declines",
                "ff_multi_table_split",
                "ff_multi_table_split_small_residual",
            ),
            _BY_TABLE,
        ),
        *_lane(
            (
                "ff_multi_table",
                "ff_multi_table_three",
                "ff_multi_table_one_declines",
                "ff_multi_table_split",
                "ff_multi_table_split_small_residual",
            )
        ),
        *(
            Entry(s, f"{root}*", "order")
            for s in (
                "ff_multi_table",
                "ff_multi_table_three",
                "ff_multi_table_one_declines",
                "ff_multi_table_split",
                "ff_multi_table_split_small_residual",
            )
            for root in ("warnings", "row_errors")
        ),
        Entry("f_multi_table_two_fail", "exception*", "order"),
        Entry("f_multi_table_two_fail_swapped", "exception*", "order"),
    ),
    "U3c": (),
}
