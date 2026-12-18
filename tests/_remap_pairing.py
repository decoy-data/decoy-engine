"""Test builders for the REMAP `RemapPairing` proof the mints demand."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pyarrow as pa

from decoy_engine.internal.remap_pairing import RemapPairing, remap_key_classes


def pairing_for(edge: Any, types: list[pa.DataType] | None = None) -> RemapPairing:
    """A pairing for `edge` whose parent and child keys share `types` (default: text)."""
    columns = tuple(edge.parent_columns)
    child_columns = tuple(getattr(edge, "child_columns", columns))
    shared = list(types) if types else [pa.string()] * len(columns)
    stand_in = SimpleNamespace(
        parent_table=edge.parent_table,
        parent_columns=columns,
        child_table=getattr(edge, "child_table", "child"),
        child_columns=child_columns,
    )
    return remap_key_classes(stand_in, [(edge.parent_table, shared)], shared)  # type: ignore[arg-type]


def child_pairing(edge: Any, child: pa.Table) -> RemapPairing:
    """A pairing for `edge` over the child table's own key column types."""
    return pairing_for(edge, [child.schema.field(c).type for c in edge.child_columns])


# --- the sentry registry: every way REMAP output is produced, and every operation reaching one ---

# producer -> the judge sites: (module under src/decoy_engine, function or Class.method, the callee
# that judges the key pair there). A site's body must call that callee.
PRODUCERS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "pandas_join": (
        (
            "execution/_pandas_adapter.py",
            "PandasExecutionAdapter._resolve_fk_node",
            "remap_pairing_of",
        ),
    ),
    "out_of_core_join": (
        ("execution/out_of_core/_batch_join.py", "ChildFkBatchJoiner.__init__", "relation_pairing"),
        ("execution/out_of_core/_stream_join.py", "StreamFkJoiner.__init__", "relation_pairing"),
    ),
    "chunked_self_mask": (
        ("execution/_chunked_fk_edge_checks.py", "_remap_pair_undeclared", "remap_key_classes"),
    ),
}

# Every guarded name: a module that mentions one (import under any alias, attribute or bare name)
# is a row in the sentry's frozen list.
GUARDED_NAMES = frozenset(
    {
        "make_remap_fn",
        "mint_remap_values",
        "resolve_fk_keys",
        "remap_key_classes",
        "remap_pairing_of",
        "relation_pairing",
        "RemapPairing",
    }
)

# One row per callable that can run a job: the selector below finds the exported ones, and the two
# EXTRA rows are called directly though not exported. Each row is one of
#   ("produces", (producer, ...), (covering test, ...))   a REMAP producer is reachable from it
#   ("delegates", other row)                              it only calls that row
#   ("none", reason)                                      it mints nothing
_E = "tests/unit/execution/test_remap_pairing_entries.py::test_refused_pair_every_entry"
_C = "tests/unit/execution/test_chunked_fk_remap_pair.py::test_precision_mismatch_refused_before_first_chunk"
_S = "tests/unit/execution/test_chunked_fk_remap_pair.py::test_stream_mode_refuses_the_pair"
_CHUNK_GATE = "execution.check_chunked_compatibility"
OPERATIONS: dict[str, tuple[Any, ...]] = {
    "execution.ExecutionAdapter.run": ("none", "protocol declaration, no body"),
    "execution.PandasExecutionAdapter.run": ("produces", ("pandas_join",), (_E,)),
    "execution.PandasExecutionAdapter.run_sequential": ("produces", ("pandas_join",), (_E,)),
    "execution.PandasExecutionAdapter.run_single": (
        "delegates",
        "execution.PandasExecutionAdapter.run",
    ),
    "execution.StrategyContext.__init__": ("none", "data holder"),
    _CHUNK_GATE: ("produces", ("chunked_self_mask",), (_C,)),
    "execution.check_out_of_core_compatibility": ("none", "analysis only, mints nothing"),
    "execution.explain_pipeline": ("none", "plan only, mints nothing"),
    "execution.classify_job": ("none", "analysis only, mints nothing"),
    "execution.classify_table_kinds": ("none", "analysis only, mints nothing"),
    "execution.order_work": ("none", "analysis only, mints nothing"),
    "execution.native.plan_native_route": (
        "none",
        "planning only; the native route declines a table in a relationship",
    ),
    "execution.native.run_native_or_oracle_chunked": ("delegates", _CHUNK_GATE),
    "execution.out_of_core.ChildFkBatchJoiner.__init__": ("produces", ("out_of_core_join",), (_E,)),
    "execution.out_of_core.build_parent_key_relation": (
        "none",
        "builds the parent relation, mints nothing",
    ),
    "execution.out_of_core.build_parent_key_relation_from_tables": (
        "none",
        "builds the parent relation, mints nothing",
    ),
    "execution.out_of_core.check_out_of_core_compatibility": (
        "none",
        "analysis only, mints nothing",
    ),
    "execution.out_of_core.mask_child_fk": ("none", "places values its caller minted"),
    "execution.out_of_core.mask_child_fk_fail": ("none", "raises on an orphan, mints nothing"),
    "execution.out_of_core.null_free_int_columns": ("none", "analysis only, mints nothing"),
    "execution.out_of_core.predict_ooc_disk_bytes": ("none", "estimate only, mints nothing"),
    "execution.out_of_core.run_fk_out_of_core": ("produces", ("out_of_core_join",), (_E,)),
    "execution.probe_peak_bytes": ("delegates", "execution.run_pipeline"),
    "execution.run_job_with_governor": ("delegates", "execution.run_pipeline"),
    "execution.run_mask_chunked": ("delegates", _CHUNK_GATE),
    "execution.run_mask_pipeline_chunked": ("delegates", _CHUNK_GATE),
    "execution.run_pipeline": (
        "produces",
        ("pandas_join", "out_of_core_join", "chunked_self_mask"),
        (_E, _S),
    ),
    "execution.run_pipeline_isolated": ("delegates", "execution.run_pipeline"),
    "execution.stream_precheck": ("none", "config check only, mints nothing"),
    # Called directly, not exported:
    "execution._sequential.run_sequential": ("produces", ("pandas_join",), (_E,)),
    "execution.physical.drivers._sequential.SequentialAdapter.run": (
        "delegates",
        "execution._sequential.run_sequential",
    ),
}
EXTRA_OPERATIONS = frozenset(
    {
        "execution._sequential.run_sequential",
        "execution.physical.drivers._sequential.SequentialAdapter.run",
    }
)
