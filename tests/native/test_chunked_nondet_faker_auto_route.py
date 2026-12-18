"""C5b-ii auto-router regression (plan tests 10 and 10b), now for the value-keyed faker.

`auto_chunk` is a transparent optimization, so a faker job must succeed and equal the forced
whole-frame run of the identical config for every source dtype, with the namespace configured
and unset. The multi-table split reclassifies each table through the single-table planner; a
below-threshold faker table keeps the full-frame group. The position-keyed cases (native versus
oracle leg evidence and frozen position values) were removed with the lane in MASK-VALUE-KEYED S2.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import run_pipeline
from tests.native._chunked_entry_support import (
    ENGINE_VERSION,
    NEEDS_COMPANION,
    TABLE,
    key_provider,
)
from tests.native._chunked_faker_support import (
    make_config,
    passthrough,
)

_ROWS = 10
_STRINGS = ["a", "b", None, "a", "b", "c", "a", "b", "c", "a"]


def _keyed_faker(name: str = "f", *, namespace: str | None = None) -> dict[str, Any]:
    """The default faker rule: value-keyed, no `deterministic` key written."""
    col: dict[str, Any] = {
        "name": name,
        "strategy": "faker",
        "provider": "person_first_name",
        "pool_size": 400,
    }
    if namespace is not None:
        col["namespace"] = namespace
    return col


def _source(kind: str) -> pa.Table:
    column = {
        "string": pa.array(_STRINGS, pa.string()),
        "int64": pa.array(range(_ROWS), pa.int64()),
        "float64": pa.array([None if i % 4 == 1 else float(i) for i in range(_ROWS)], pa.float64()),
        "null": pa.nulls(_ROWS),
    }[kind]
    return pa.table({"f": column, "p": pa.array(range(_ROWS), pa.int64())})


def _config(kind: str, tmp_path: Path, namespace: str | None) -> dict[str, Any]:
    cfg = make_config([_keyed_faker(namespace=namespace), passthrough("p")])
    path = str(tmp_path / f"{kind}.parquet")
    pq.write_table(_source(kind), path)
    cfg["sources"][TABLE] = {"type": "file", "format": "parquet", "path": path}
    cfg["targets"][TABLE] = {"type": "file", "format": "parquet", "path": path + ".out"}
    return cfg


def _run(cfg: dict[str, Any], kind: str, **kw: Any) -> Any:
    return run_pipeline(
        copy.deepcopy(cfg),
        {TABLE: _source(kind)},
        engine_version=ENGINE_VERSION,
        key_provider=key_provider(),
        **kw,
    )


@NEEDS_COMPANION
@pytest.mark.parametrize("namespace", [None, "ns_f"], ids=["none", "configured"])
@pytest.mark.parametrize("kind", ["string", "int64", "float64", "null"])
def test_the_auto_routed_job_succeeds_and_equals_the_full_frame_run(
    kind: str, namespace: str | None, tmp_path: Path
) -> None:
    cfg = _config(kind, tmp_path, namespace)
    auto = _run(cfg, kind, auto_chunk_threshold_rows=3, chunk_size_rows=4)
    full = _run(cfg, kind, auto_chunk=False)
    assert auto.quality_metrics["auto_chunk"]["mode"] == "chunked"
    assert full.quality_metrics["auto_chunk"]["mode"] == "full_frame"
    a, f = auto.outputs[TABLE], full.outputs[TABLE]
    assert a.schema.names == f.schema.names
    assert a.column("f").to_pylist() == f.column("f").to_pylist()
    assert a.column("p").to_pylist() == f.column("p").to_pylist()
    # The value-keyed lane keeps the type of the whole-frame run, a null type included.
    assert a.schema.field("f").type == f.schema.field("f").type
    if kind != "null":
        assert a.schema.field("f").type == pa.string()


# ---------------------------------------------------------------------------
# 10b. Multi-table split, end to end.
# ---------------------------------------------------------------------------


def _split_job(tmp_path: Path, *, a_rows: int) -> tuple[dict[str, Any], dict[str, pa.Table]]:
    from tests.unit.execution import _auto_chunk_support as support
    from tests.unit.execution import _multi_table_support as mt

    a_table = pa.table(
        {
            "f": pa.array([f"a{i}" for i in range(a_rows)]),
            "h": pa.array([f"h{i}" for i in range(a_rows)]),
        }
    )
    return mt.build_job(
        tmp_path,
        {
            "tbl_a": ([_keyed_faker("f"), support.hash_col("h", "ha")], a_table),
            "tbl_b": (mt.std_columns("b_ns"), mt.string_table(mt.BIG, "b")),
        },
    )


def test_a_below_threshold_faker_table_keeps_the_full_frame_group_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.unit.execution import _multi_table_support as mt

    cfg, sources = _split_job(tmp_path, a_rows=mt.SMALL)
    calls = mt.spy_split(monkeypatch)
    got = run_pipeline(cfg, sources=sources, **mt.kw())
    off = run_pipeline(cfg, sources=sources, **mt.kw(**mt.off_kw()))
    assert "tbl_a" not in mt.dispatched_tables(got)
    assert len(calls) <= 1
    # The full-frame table keeps its pandas metadata; a dispatched sibling differs from the
    # split-off run only in that metadata.
    assert got.outputs["tbl_a"].equals(off.outputs["tbl_a"], check_metadata=True)
    assert got.outputs["tbl_b"].equals(off.outputs["tbl_b"])
