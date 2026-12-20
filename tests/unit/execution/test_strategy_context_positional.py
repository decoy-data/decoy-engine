"""`StrategyContext` is exported: its positional fields keep their order, and the REMAP schemas
field is keyword-only so no existing positional caller shifts."""

from __future__ import annotations

from dataclasses import fields, replace

import pyarrow as pa
import pytest

from decoy_engine.execution import StrategyContext
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships import NamespaceRegistry
from decoy_engine.relationships._graph import RelationshipGraph

# The positional fields as they stand on main, in order.
POSITIONAL = [
    "registry",
    "pool_cache",
    "relationship_graph",
    "namespace_registry",
    "job_seed",
    "mask_key",
    "row_errors",
    "code_set_corpora",
    "current_table",
    "nested_outer_column",
    "nested_rule_index",
    "code_set_records",
    "group_anchor_snapshots",
    "source_snapshot_columns",
    "current_operation",
    "row_offset",
    "declared_date_columns",
    "column_shapes",
    "exact_int_sources",
    "exact_outputs",
    "gate_positions",
    "source_row_count",
    "date_preserved",
    "seq_native",
    "vault_writer",
]
_GRAPH = RelationshipGraph(edges=(), ordering=())
_NS = NamespaceRegistry(bindings=())


def test_positional_field_order_is_the_one_on_main() -> None:
    assert [f.name for f in fields(StrategyContext) if not f.kw_only] == POSITIONAL


def test_a_positional_call_still_binds_current_table() -> None:
    ctx = StrategyContext(get_default_registry(), {}, _GRAPH, _NS, b"seed", b"", [], {}, "orders")
    assert ctx.current_table == "orders"
    assert ctx.source_schemas == {}


def test_source_schemas_cannot_be_passed_positionally() -> None:
    schemas = {"orders": pa.schema([pa.field("k", pa.int64())])}
    with pytest.raises(TypeError):
        StrategyContext(  # type: ignore[misc]
            *([None] * len(POSITIONAL)), schemas
        )
    ctx = StrategyContext(
        get_default_registry(), {}, _GRAPH, _NS, b"s", b"", source_schemas=schemas
    )
    assert replace(ctx, current_table="x").source_schemas == schemas


def test_an_old_style_call_with_exact_int_sources_binds_every_later_field() -> None:
    """Main's callers pass the deprecated slot by position or by keyword; nothing after it shifts."""
    old = {("t", "n"): pa.chunked_array([pa.array([1, None], type=pa.int64())])}
    marker = object()
    head = [get_default_registry(), {}, _GRAPH, _NS, b"seed", b"", [], {}, "orders"]
    head += [None, None, {}, {}, None, None, 0, frozenset(), {}]
    assert len(head) == POSITIONAL.index("exact_int_sources")
    ctx = StrategyContext(*head, old, marker)  # type: ignore[arg-type]
    assert ctx.exact_int_sources == old
    assert ctx.exact_outputs is marker
    assert ctx.current_table == "orders"
    by_keyword = StrategyContext(
        get_default_registry(), {}, _GRAPH, _NS, b"s", b"", exact_int_sources=old
    )
    assert by_keyword.exact_int_sources == old and by_keyword.exact_outputs is None
