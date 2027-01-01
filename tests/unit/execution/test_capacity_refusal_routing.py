"""The refusal `decide_execution_route` raises names only reasons that are true (memlimit M1)."""

from __future__ import annotations

from typing import Any

import pytest

from decoy_engine import reasons
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._pipeline_routing import SourceReach, decide_execution_route
from decoy_engine.relationships._graph import OrphanPolicy, RelationshipEdge, RelationshipGraph

_FULL_FRAME_REJECT_DEFAULT = 7_500_000


class _FakeProfile:
    """`decide_execution_route` only reads `.relationships`."""

    def __init__(self, *, relationships: tuple[Any, ...]) -> None:
        self.relationships = relationships
        self.tables = ()


def _acyclic_graph() -> RelationshipGraph:
    edge = RelationshipEdge(
        parent_table="parent",
        parent_columns=("id",),
        child_table="child",
        child_columns=("parent_id",),
        namespace="ns",
        orphan_policy=OrphanPolicy.PRESERVE,
    )
    return RelationshipGraph(edges=(edge,), ordering=())


def test_compatible_pure_mask_recipe_blocked_by_resident_post_scan_is_not_called_impure() -> None:
    """The recipe IS out-of-core-compatible (no reject code recorded); a resident post-scan
    and a no-fit estimate close both bounded routes. The refusal must not claim the recipe
    is not a pure-mask FK recipe."""
    with pytest.raises(ExecutionError) as exc_info:
        decide_execution_route(
            _FakeProfile(relationships=(object(),)),
            has_generate_table=False,
            has_mask_table=True,
            fidelity_report=False,
            vault_writer=None,
            execution_mode="auto",
            graph=_acyclic_graph(),
            post_scan_resident=reasons.route.POST_SCAN_MODELS_RESIDENT,
            out_of_core_compatible=True,
            out_of_core_reject_code=None,
            largest_table_rows=10,
            full_frame_reject_rows=_FULL_FRAME_REJECT_DEFAULT,
            use_byte_estimate_routing=True,
            full_frame_fits_estimate=False,
            reach=SourceReach(loader=True),
        )
    # The refusal text is the code's summary: the route reasons are no longer in it. The code
    # (not the `_estimated` form, not an impure-recipe code) is what pins the outcome.
    assert exc_info.value.code == "fk_full_frame_oom_risk_rejected"
    assert exc_info.value.message == reasons.catalog_summary(
        "runtime", "fk_full_frame_oom_risk_rejected"
    )
