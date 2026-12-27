"""AT-6: a null group_by value gets a null group_key, on every admitted route.

`Series.astype(str)` used to turn a null group_by cell into "None", "<NA>" or "nan", so it
shared a key with a real string of that spelling. The approved vector (decided 2026-12-02) is
`[null, "<NA>", "None", "nan"]`: row 0 gets a null key, rows 1 to 3 get three distinct keys.

The four inputs come from a pandas-written Parquet file and from a CSV read with the group_by
column declared as exact text and `""` as its null sentinel. The default CSV reader turns all
three literal spellings into null before masking, so the decoded inputs are checked first.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

from decoy_engine import RunTuning, run_pipeline
from decoy_engine.determinism import strategy_root
from decoy_engine.execution._unified_slice import QUALITY_METRICS_KEY
from decoy_engine.execution.native._companion_status import native_companion_status
from decoy_engine.execution.out_of_core._compat import check_out_of_core_compatibility
from decoy_engine.io.bounded_reader import ChunkBudget, iter_csv_chunks
from tests.native._chunked_group_key_support import (
    GB,
    MASK_KEY,
    TARGET,
    columns,
    expected_key,
    gk_source,
    key_provider,
    make_config,
    run_one,
    split,
)
from tests.parity._d2b_shapes import run_full, run_seq
from tests.parity.support.rule_vectors import GROUP_KEY_NULL
from tests.parity.test_phase_d_group_key_seq import _shape
from tests.physical._shadow_helpers import (
    ENGINE_VERSION,
    build_config,
    write_read_only_fixture,
)
from tests.unit.execution import _auto_chunk_support as auto_support
from tests.unit.execution import _b6a_support as b6a

NEEDS_COMPANION = pytest.mark.skipif(
    not native_companion_status().ok,
    reason="compiled decoy-engine-native companion unavailable",
)

INPUTS = list(GROUP_KEY_NULL.inputs)
KEYS = list(GROUP_KEY_NULL.keys)
_BUDGET = ChunkBudget(chunk_budget_bytes=1 << 20, max_chunk_rows=100, max_row_bytes=1 << 16)
_CSV_TEXT = "g,k,p\n,x,0\n<NA>,x,1\nNone,x,2\nnan,x,3\n"


def _pandas_parquet(tmp_path: Path, dtype: str) -> pa.Table:
    frame = pd.DataFrame({GB: pd.array(INPUTS, dtype=dtype), TARGET: ["x"] * 4, "p": range(4)})
    path = tmp_path / f"pandas_{dtype}.parquet"
    pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), path)
    return pq.read_table(path)


def _read_csv(tmp_path: Path, *, declared: bool) -> pa.Table:
    path = tmp_path / "in.csv"
    path.write_text(_CSV_TEXT, encoding="utf-8")
    lexemes = frozenset({GB}) if declared else frozenset()
    table = pa.concat_tables(iter_csv_chunks(str(path), _BUDGET, table="t", lexeme_columns=lexemes))
    if not declared:
        return table
    # The declared sentinel (`sentinel/exact/v1`, values [""]): the exact empty field is null.
    blank = pc.equal(table.column(GB), "")
    return table.set_column(
        0, GB, pc.if_else(blank, pa.scalar(None, pa.string()), table.column(GB))
    )


def _source(tmp_path: Path, kind: str) -> pa.Table:
    if kind == "csv_declared":
        return _read_csv(tmp_path, declared=True)
    return _pandas_parquet(tmp_path, "object" if kind == "parquet_object" else "string")


_KINDS = ["parquet_object", "parquet_string", "csv_declared"]


@pytest.mark.parametrize("kind", _KINDS)
def test_the_decoded_inputs_are_the_four_spellings(tmp_path: Path, kind: str) -> None:
    assert _source(tmp_path, kind).column(GB).to_pylist() == INPUTS


def test_the_default_csv_reader_would_lose_the_spellings(tmp_path: Path) -> None:
    # Why the CSV source is declared: the default reader nulls "<NA>", "None" and "nan" too.
    assert _read_csv(tmp_path, declared=False).column(GB).to_pylist() == [None] * 4


def _assert_vector(got: list[Any]) -> None:
    assert got == KEYS
    assert got[0] is None
    assert len({*got[1:]}) == 3 and None not in got[1:]


def test_the_recorded_keys_are_the_scalar_formula() -> None:
    root = strategy_root(MASK_KEY, "group_key")
    assert KEYS[1:] == [expected_key(v, mask_key=root) for v in INPUTS[1:]]


def _chunked(table: pa.Table) -> list[Any]:
    run = run_one(make_config(columns()), split(table, 2))
    assert run.ev[0].native_admitted is True
    return [k for out in run.out for k in out.column(TARGET).to_pylist()]


def _pipeline(tmp_path: Path, table: pa.Table, *, unified: bool) -> tuple[list[Any], Any]:
    path = write_read_only_fixture(tmp_path, table, f"fx_{unified}")
    gk = {"group_by": GB, "length": 16, "prefix": ""}
    cols = [
        {"name": GB, "strategy": "passthrough"},
        {"name": TARGET, "strategy": "group_key", "provider_config": gk},
        {"name": "p", "strategy": "passthrough"},
    ]
    result = run_pipeline(
        build_config(tmp_path, "t", path, cols),
        {"t": pq.read_table(path)},
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        tuning=RunTuning(unified_slice=unified),
    )
    return result.outputs["t"].column(TARGET).to_pylist(), result


def _native_nodes(result: Any) -> list[Any]:
    nodes = result.quality_metrics.get(QUALITY_METRICS_KEY, {}).get("nodes", {})
    return [ev for ev in nodes.values() if ev["operator"] == "native_group_key"]


@pytest.mark.parametrize("kind", _KINDS)
def test_full_frame_route_gives_the_vector(tmp_path: Path, kind: str) -> None:
    got, result = _pipeline(tmp_path, _source(tmp_path, kind), unified=False)
    _assert_vector(got)
    assert not any(ev["executed"] for ev in _native_nodes(result))  # the pandas oracle ran


@NEEDS_COMPANION
@pytest.mark.parametrize("kind", _KINDS)
def test_unified_route_gives_the_vector(tmp_path: Path, kind: str) -> None:
    got, result = _pipeline(tmp_path, _source(tmp_path, kind), unified=True)
    _assert_vector(got)
    (node,) = _native_nodes(result)
    assert node["executed"] is True


@NEEDS_COMPANION
@pytest.mark.parametrize("kind", _KINDS)
def test_chunked_native_route_gives_the_vector(tmp_path: Path, kind: str) -> None:
    _assert_vector(_chunked(_source(tmp_path, kind)))


@NEEDS_COMPANION
@pytest.mark.parametrize("kind", _KINDS)
def test_sequential_route_gives_the_oracle_vector(tmp_path: Path, kind: str) -> None:
    # The sequential harness derives its own mask key, so its keys are compared with the
    # full-frame oracle on the same shape, not with the recorded literals.
    shape = _shape(_source(tmp_path, kind).column(GB).combine_chunks())
    seq = run_seq(shape)
    got = seq.outputs["t"].column("g").to_pylist()
    assert got == run_full(shape).outputs["t"].column("g").to_pylist()
    assert got[0] is None
    assert len({*got[1:]}) == 3 and None not in got[1:]
    (entry,) = [e for e in seq.quality_metrics["sequential_group_key"] if e["column"] == "g"]
    assert entry["executed_backend"] == "rust_companion"


def test_forced_out_of_core_is_refused_and_auto_falls_back(tmp_path: Path) -> None:
    from decoy_engine.execution._runner import build_work_list, order_work
    from decoy_engine.providers_v2 import get_default_registry

    shape = _shape(pa.array(INPUTS, pa.string()))
    work = order_work(build_work_list(shape.plan, get_default_registry()), shape.graph)
    codes = [
        r.code for r in check_out_of_core_compatibility(shape.plan, work, shape.graph).rejections
    ]
    assert "out_of_core_cross_row_strategy_unsupported" in codes
    with pytest.raises(Exception) as refused:  # the existing refusal on the forced route
        _run_job(tmp_path, "forced", execution_mode="out_of_core")
    assert "out_of_core" in str(refused.value)
    auto = _run_job(tmp_path, "auto", out_of_core_threshold_rows=1, auto_chunk_threshold_rows=1)
    assert auto.quality_metrics["execution"]["execution_mode"] != "out_of_core"
    _assert_vector(auto.outputs["t"].column(TARGET).to_pylist())


def _run_job(tmp_path: Path, name: str, **kwargs: Any) -> Any:
    table = _source(tmp_path, "parquet_object")
    path = write_read_only_fixture(tmp_path, table, name)
    gk = {"group_by": GB, "length": 16, "prefix": ""}
    cols = [
        {"name": GB, "strategy": "passthrough"},
        {"name": TARGET, "strategy": "group_key", "provider_config": gk},
        {"name": "p", "strategy": "passthrough"},
    ]
    return run_pipeline(
        build_config(tmp_path, "t", path, cols),
        {"t": pq.read_table(path)},
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        **kwargs,
    )


def test_leading_null_groups_do_not_hold_back_a_streamed_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A chunk of only null groups must still type the key column `string`; otherwise the
    # writer waits for a later chunk and a sink without spill raises hold_back_spill_unavailable.
    source = gk_source([None] * 32 + ["x"], pa.large_string())
    cfg = auto_support.make_cfg(
        columns(), path=auto_support.write_source(source, tmp_path / "src.parquet")
    )
    monkeypatch.setattr(b6a.sink_module(), "ROW_GROUP_ROWS", 16)
    sink = b6a.RecordingSink()
    b6a.run_streamed(cfg, source, sink, key_provider=key_provider())
    keys = sink.table("t").column(TARGET).to_pylist()
    assert keys[:32] == [None] * 32 and isinstance(keys[32], str)
    assert sink.count("commit") == 1


@NEEDS_COMPANION
def test_sequential_all_null_sibling_records_no_kernel_call() -> None:
    shape = _shape(pa.array([None, None, None], pa.string()))
    seq = run_seq(shape)
    assert seq.outputs["t"].column("g").to_pylist() == [None, None, None]
    (entry,) = [e for e in seq.quality_metrics["sequential_group_key"] if e["column"] == "g"]
    assert "executed_backend" not in entry  # no observed row work names no backend (ROA E2)
