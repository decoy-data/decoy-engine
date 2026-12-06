"""The table stage reads one `StageContext`, and that context is complete (GEN-PER-COLUMN S0a)."""

from __future__ import annotations

import dataclasses
from typing import Any

from decoy_engine._progress_events import PhaseEvent
from decoy_engine.generation._streamed import run_generation
from decoy_engine.generation.stream._table_stage import StageContext
from decoy_engine.progress import use_progress
from tests.parity import _f0_fixtures as fx

# The free variables of the two closures this module replaced, read from their compiled code
# (`co_freevars`) at the slice base. `_pg` is the progress channel, named `progress` here.
STAGE_FIELDS = frozenset(
    {
        "admission",
        "bounds",
        "config",
        "derive_key",
        "enforce_widths",
        "inputs",
        "instance_default_locale",
        "key_pools",
        "keys",
        "ledger",
        "on_warning",
        "parent_rows",
        "policies",
        "provider_snapshot",
        "scored_bytes",
        "seed",
        "batch_of",
        "counts",
        "index_bytes",
        "layout",
        "layout_bytes",
        "referenced",
        "stream_it",
        "tables",
        "progress",
    }
)


class _Spy:
    def __init__(self) -> None:
        self.events: list[Any] = []

    def on_event(self, event: Any) -> None:
        self.events.append(event)


def test_the_stage_context_holds_exactly_the_closure_variables() -> None:
    names = {f.name for f in dataclasses.fields(StageContext)}
    assert names == STAGE_FIELDS
    assert len(names) == 25


def test_the_stage_and_the_consumer_report_to_the_same_progress_channel() -> None:
    config = fx.config(
        [
            fx.table("a", 30, [{"name": "n", "type": "faker", "faker_type": "first_name"}]),
            fx.table("b", 20, [{"name": "n", "type": "faker", "faker_type": "last_name"}]),
        ]
    )
    spy = _Spy()
    with use_progress(spy):
        result = run_generation(config, batch_rows=8)
    assert result.row_counts == {"a": 30, "b": 20}
    phases = [
        (e.table, e.status)
        for e in spy.events
        if isinstance(e, PhaseEvent) and e.name == "generate"
    ]
    assert phases == [("a", "start"), ("a", "finish"), ("b", "start"), ("b", "finish")]
    done: dict[str, int] = {}
    for e in spy.events:
        if hasattr(e, "rows_done"):
            done[e.table] = max(done.get(e.table, 0), e.rows_done)
    assert done == {"a": 30, "b": 20}
