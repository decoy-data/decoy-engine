"""The chunked self-mask route follows the same REMAP key pair rule as every other route.

The gate judges the two declared dtypes through `remap_key_classes`; each chunk's real type must
then key like its declared type, so a real parent type pairs with a real child type. A refusal
names columns and types, never a value.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import reasons, run_mask_pipeline_chunked
from decoy_engine.execution import run_pipeline
from decoy_engine.execution._chunked import check_chunked_compatibility
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.plan import PlanCompileError
from decoy_engine.providers_v2 import get_default_registry
from tests.unit.execution import test_chunked_fk as base
from tests.unit.execution.run_stream import _support as rs

CODE = "chunked_fk_child_key_dtype_mismatch"
_VALUE = "1.25"
_REGISTRY = get_default_registry()


def _decimals(precision: int, name: str) -> pa.Table:
    return pa.table({name: pa.array([Decimal(_VALUE)], type=pa.decimal128(precision, 2))})


def _probe_config() -> dict[str, Any]:
    return base._fk_config(parent_dtype="decimal128(10, 2)", child_dtype="decimal128(12, 2)")


class _Chunks:
    """A chunk source that records whether anything pulled a chunk."""

    def __init__(self, table: pa.Table) -> None:
        self.table, self.pulled = table, False

    def __iter__(self) -> Any:
        self.pulled = True
        yield self.table


def _chunked(config: dict[str, Any], chunks: Any, table: str, schema: pa.Schema) -> Any:
    return run_mask_pipeline_chunked(
        config, chunks, table=table, source_schema=schema, engine_version=base._ENGINE
    )


def _entry_chunked(config: dict[str, Any], chunks: _Chunks) -> None:
    _chunked(config, chunks, "orders", chunks.table.schema)


def _entry_compat(config: dict[str, Any], chunks: _Chunks) -> None:
    check_chunked_compatibility(config, table="orders", registry=_REGISTRY)


ENTRIES: dict[str, Callable[[dict[str, Any], _Chunks], None]] = {
    "run_mask_pipeline_chunked": _entry_chunked,
    "check_chunked_compatibility": _entry_compat,
}


@pytest.mark.parametrize("entry", list(ENTRIES))
def test_precision_mismatch_refused_before_first_chunk(entry: str) -> None:
    chunks = _Chunks(_decimals(12, "customer_id"))
    with pytest.raises(PlanCompileError) as caught:
        ENTRIES[entry](_probe_config(), chunks)
    assert caught.value.code == CODE
    assert not chunks.pulled
    assert _VALUE not in str(caught.value)


def test_real_chunk_type_must_hold_the_judged_type() -> None:
    both = base._fk_config(parent_dtype="decimal128(10, 2)", child_dtype="decimal128(10, 2)")
    child = _decimals(12, "customer_id")
    with pytest.raises(ExecutionError) as caught:
        next(iter(_chunked(both, [child], "orders", child.schema)))
    assert caught.value.code == reasons.runtime.CHUNKED_FK_DECLARED_DTYPE_MISMATCH
    assert _VALUE not in str(caught.value)
    parent = _decimals(12, "id")
    with pytest.raises(ExecutionError) as caught:
        next(iter(_chunked(both, [parent], "customers", parent.schema)))
    assert caught.value.code == reasons.runtime.CHUNKED_FK_DECLARED_DTYPE_MISMATCH


def test_parent_of_a_fail_edge_is_not_held_to_the_remap_pair() -> None:
    # decimal64 hashes but is not a REMAP key class; a `fail` edge never remaps its keys.
    both = base._fk_config(
        parent_dtype="decimal64(9, 2)", child_dtype="decimal64(9, 2)", orphan_policy="fail"
    )
    parent = pa.table({"id": pa.array([Decimal(_VALUE)], type=pa.decimal64(9, 2))})
    (masked,) = list(_chunked(both, [parent], "customers", parent.schema))
    assert masked.column("id").to_pylist() != [Decimal(_VALUE)]
    remap = base._fk_config(parent_dtype="decimal64(9, 2)", child_dtype="decimal64(9, 2)")
    with pytest.raises(ExecutionError) as caught:
        next(iter(_chunked(remap, [parent], "customers", parent.schema)))
    assert caught.value.code == reasons.runtime.CHUNKED_FK_DECLARED_DTYPE_MISMATCH


def test_identical_pair_keeps_referential_integrity() -> None:
    both = base._fk_config(parent_dtype="decimal128(10, 2)", child_dtype="decimal128(10, 2)")
    parent, child = _decimals(10, "id"), _decimals(10, "customer_id")
    (masked_parent,) = list(_chunked(both, [parent], "customers", parent.schema))
    (masked_child,) = list(_chunked(both, [child], "orders", child.schema))
    assert masked_child.column("customer_id").to_pylist() == masked_parent.column("id").to_pylist()
    assert masked_child.column("customer_id").to_pylist() != [Decimal(_VALUE)]


def test_stream_mode_refuses_the_pair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from decoy_engine.execution import _pipeline_routing_signals as signals

    monkeypatch.setattr(
        signals, "out_of_core_admission", lambda *a, **k: (False, "unsupported_recipe")
    )
    cfg, lazy, _ = rs.fk_job(tmp_path)
    cfg["tables"][0]["columns"][0]["dtype"] = "decimal128(10, 2)"
    cfg["tables"][1]["columns"][0]["dtype"] = "decimal128(12, 2)"
    sink, _target = rs.real_sink(tmp_path)
    declines = rs.record_declines(monkeypatch)
    with pytest.raises(ExecutionError) as caught:
        run_pipeline(
            cfg,
            sources=lazy,
            sink=sink,
            engine_version=rs.ENGINE_VERSION,
            execution_mode="stream",
        )
    # The decline is the inner chunked gate on the mismatched pair, not an earlier stream decline.
    assert len(declines) == 1 and CODE in declines[0]
    assert caught.value.code == reasons.runtime.STREAMING_UNAVAILABLE
    # The chunked gate's code is not public text: the message is the catalog summary.
    assert (
        str(caught.value) == reasons.get("runtime", reasons.runtime.STREAMING_UNAVAILABLE).summary
    )
