"""The evidence records keep their positional slots; a new field is keyword-only or last."""

from __future__ import annotations

import inspect

from decoy_engine.execution.native import NativeRouteEvidence
from decoy_engine.execution.physical._shadow_operators import OperatorCallEvidence


def _positional(cls: type) -> list[str]:
    params = inspect.signature(cls).parameters.values()
    return [p.name for p in params if p.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD]


def test_native_route_evidence_positional_slots_are_pinned() -> None:
    assert _positional(NativeRouteEvidence) == [
        "table",
        "native_admitted",
        "reroute_reason",
        "node_routes",
        "compiled_kernel_executed",
        "kernel_calls",
        "kernel_elapsed_s",
        "pool_select_executed",
        "pool_select_calls",
        "decline_records",
    ]


def test_operator_call_evidence_positional_slots_are_pinned() -> None:
    assert _positional(OperatorCallEvidence) == [
        "planned_operator",
        "actual_operator",
        "executed",
        "compiled_kernel_executed",
        "batches_run",
        "rows_seen",
        "rows_selected",
        "text_mask_sub_floor_notices",
        "preserved_rows",
        "top_code_over",
        "top_code_under",
    ]


def test_a_ten_argument_native_route_evidence_call_keeps_its_decline_records() -> None:
    records = ("marker",)
    ev = NativeRouteEvidence("t", True, None, (), True, {}, {}, False, 3, records)  # type: ignore[arg-type]
    assert ev.decline_records == records
    assert ev.pool_select_calls == 3
    assert ev.ran_backend == {}
