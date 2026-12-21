"""F31 summary-only refusals: the public paths that echoed physical data now carry the summary.

Each case goes through its public entry with three markers in the input: a URL with a password,
an ordinary cell token that passes `approve_name`, and an integer ID. The text of the raised
error, its repr, its args and a pickled copy hold none of them, and the code keeps its
registered identity. The markers are checked first, so on the old head these fail on the leak.
"""

from __future__ import annotations

import dataclasses
import json
import pickle
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons
from decoy_engine.execution import _pipeline_auto_chunk as auto_chunk
from decoy_engine.execution._adapter import StrategyContext
from decoy_engine.execution._chunked_output_sink import stream_table
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._exact_int_sources import gated_context
from decoy_engine.execution._pandas_adapter import PandasExecutionAdapter
from decoy_engine.execution._strategies._date_shift import DateShiftStrategyHandler
from decoy_engine.execution._substrate import select_execution_adapter
from decoy_engine.execution.native._chunk_schema import NativeChunkSchemaDriftError
from decoy_engine.generation.pool._cache import PoolCache
from decoy_engine.plan.validate import validate_plan
from decoy_engine.relationships._namespace import NamespaceBinding, NamespaceRegistry
from tests.native._b8_support import run_native_or_oracle_chunked_below_gate
from tests.unit.execution.when import _write_support as ws
from tests.unit.plan.test_validate import _VERSION, _profile, _valid_config

URL = "postgres://svc:Hunter2pw@db.internal:5432/x"
CELL = "Jsmith4417q"
INT_ID = "88231947"
MARKERS = (URL, "Hunter2pw", CELL, INT_ID)


def _own_texts(exc: BaseException) -> list[str]:
    return [str(exc), repr(exc), str(getattr(exc, "message", "")), *map(str, exc.args)]


def _assert_clean(exc: BaseException, code: str, namespace: str) -> None:
    # The live exception first, so a leak is the reported failure.
    for text in _own_texts(exc):
        for marker in MARKERS:
            assert marker not in text
    copy = pickle.loads(pickle.dumps(exc))  # noqa: S301 - the test's own exception
    assert type(copy) is type(exc)
    for text in _own_texts(copy):
        for marker in MARKERS:
            assert marker not in text
    assert exc.code == code  # type: ignore[attr-defined]
    assert exc.code.namespace == namespace  # type: ignore[attr-defined]


# 1. Chunk join: the resident join and the streamed sink.
@pytest.mark.parametrize(
    "chunks",
    [
        [pa.table({CELL: ["x"]}), pa.table({URL: ["x"]})],
        [pa.table({CELL: ["x"]}), pa.table({CELL: [int(INT_ID)]})],
    ],
    ids=["names", "types"],
)
def test_a_resident_join_mismatch_names_no_header(chunks: list[pa.Table]) -> None:
    with pytest.raises(ExecutionError) as err:
        auto_chunk.join_dispatcher_chunks(chunks, table=INT_ID)
    _assert_clean(err.value, "chunked_schema_mismatch", "runtime")


class _DrainSink:
    def write_batches(self, table: str, batches: Any, *, schema: Any) -> None:
        for _ in batches:
            pass


def test_a_streamed_join_mismatch_names_no_header() -> None:
    chunks = [pa.table({CELL: ["x"]}), pa.table({URL: ["x"]})]
    with pytest.raises(ExecutionError) as err:
        stream_table(_DrainSink(), INT_ID, iter(chunks), fixed_columns=frozenset())
    _assert_clean(err.value, "chunked_schema_mismatch", "runtime")


# 2. Later-chunk drift on the native route.
_DRIFT_CONFIG = {
    "global_settings": {"seed": 42},
    "tables": [{"name": "w", "columns": [{"name": "p", "strategy": "passthrough"}]}],
}


@pytest.mark.parametrize(
    ("second", "kind"),
    [
        (pa.table({"p": [3, 4], URL: [CELL, INT_ID]}), "columns"),
        (
            pa.table({"p": pa.array([{CELL: 1}, {CELL: 2}], pa.struct([(CELL, pa.int64())]))}),
            "type_changed",
        ),
    ],
    ids=["extra-header", "struct-child"],
)
def test_a_later_chunk_drift_names_no_header_or_type(second: pa.Table, kind: str) -> None:
    first = pa.table({"p": [1, 2]})
    if kind == "type_changed":
        first = pa.table({"p": pa.array([{"a": 1}, {"a": 2}], pa.struct([("a", pa.int64())]))})
    it = run_native_or_oracle_chunked_below_gate(
        _DRIFT_CONFIG, iter([first, second]), table="w", engine_version="test"
    )
    next(it)
    with pytest.raises(NativeChunkSchemaDriftError) as err:
        next(it)
    _assert_clean(err.value, "native_chunk_schema_drift", "runtime")
    assert (err.value.table, err.value.chunk_index, err.value.detail) == ("w", 1, kind)


# 3. A work-order cycle under a marker table key, through all three entries.
def _cycle_call(entry: str, name: str) -> None:
    table = pa.table({"a": pa.array(["1"] * 4), "b": pa.array(["2"] * 4)})
    cyclic = ws.plan(
        [("a", ws.derived('concat(b, "!")')), ("b", ws.derived('concat(a, "?")'))], table=name
    )
    names = NamespaceRegistry(bindings=(NamespaceBinding("nm", ((name, ("a",)),)),))
    adapter = PandasExecutionAdapter()
    common = {"registry": ws.REG, "relationship_graph": ws.NO_GRAPH, "namespace_registry": names}
    if entry == "classify_job":
        from decoy_engine.execution._planner import classify_job

        config = {"tables": [{"name": name, "columns": [{"name": "a"}, {"name": "b"}]}]}
        classify_job(
            config,
            plan=cyclic,
            registry=ws.REG,
            relationship_graph=ws.NO_GRAPH,
            substrate="pandas",
            source_tables={name: table},
        )
    elif entry == "run_single":
        adapter.run_single(cyclic, table, **common)
    else:
        adapter.run_sequential(
            cyclic, lambda _n: table, config={}, sink=lambda _n, _o: None, **common
        )


@pytest.mark.parametrize("entry", ["classify_job", "run_single", "run_sequential"])
@pytest.mark.parametrize("name", [CELL, INT_ID, URL], ids=["cell", "int-id", "url"])
def test_a_work_order_cycle_names_no_table(entry: str, name: str) -> None:
    with pytest.raises(ExecutionError) as err:
        _cycle_call(entry, name)
    _assert_clean(err.value, "cyclic_work_ordering", "runtime")


# 4. A short pre-mask snapshot under a marker table: date shift and joint mask.
def _date_run(name: str) -> None:
    ctx = StrategyContext(
        registry=ws.REG,
        pool_cache=PoolCache(),
        relationship_graph=ws.NO_GRAPH,
        namespace_registry=NamespaceRegistry(bindings=()),
        job_seed=ws.SEED,
        mask_key=b"\x01" * 32,
        group_anchor_snapshots={(name, "g"): pd.Series(["g0", "g1", "g2"])},
        source_snapshot_columns={},
    )
    object.__setattr__(ctx, "current_table", name)
    pos = np.array([0, 1])
    cfg = (("max_shift_days", 30), ("group_by", "g"), ("date_format", "%Y-%m-%d"))
    seed = ws.seed("date_shift", provider_config=cfg, namespace="nm", deterministic=True)
    frame = pd.DataFrame({"d": ["2020-01-01", "2020-02-01", "2020-03-01", "2020-04-01"]})
    DateShiftStrategyHandler().run(
        frame.iloc[pos].copy(), "d", seed, gated_context(ctx, "d", pos, 4)
    )


@pytest.mark.parametrize("name", [CELL, INT_ID, URL], ids=["cell", "int-id", "url"])
def test_a_short_date_shift_snapshot_names_no_table(name: str) -> None:
    with pytest.raises(ExecutionError) as err:
        _date_run(name)
    _assert_clean(err.value, "date_shift_group_anchor_snapshot_misaligned", "runtime")


@pytest.mark.parametrize("name", [CELL, INT_ID], ids=["cell", "int-id"])
def test_a_short_joint_mask_snapshot_names_no_table(
    name: str, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.execution import _pandas_adapter

    real = _pandas_adapter.take_source_snapshots

    def take(*args: Any, **kwargs: Any) -> dict[tuple[str, str], pd.Series]:
        out = real(*args, **kwargs)
        return {key: (s.iloc[:-1] if key[1] == "k" else s) for key, s in out.items()}

    monkeypatch.setattr(_pandas_adapter, "take_source_snapshots", take)
    ref = ws.reference(tmp_path / "c.parquet", city=["C0", "C1"], state=["S0", "S1"])
    joint = ws.plan(
        [
            ("a_status", ws.seed("redact")),
            ("city", ws.joint(ref, ["city", "state"], when="a_status == 'go'")),
        ],
        table=name,
    )
    table = pa.table(
        {
            "k": ["k0", "k1", "k2", "k3"],
            "a_status": ["go", "go", "no", "no"],
            "city": ["c0", "c1", "c2", "c3"],
            "state": ["s0", "s1", "s2", "s3"],
        }
    )
    names = NamespaceRegistry(bindings=(NamespaceBinding("nm", ((name, ("k",)),)),))
    with pytest.raises(ExecutionError) as err:
        PandasExecutionAdapter().run(
            joint,
            {name: table},
            registry=ws.REG,
            relationship_graph=ws.NO_GRAPH,
            namespace_registry=names,
        )
    _assert_clean(err.value, "joint_mask_key_by_snapshot_misaligned", "runtime")


# 5. A count knob holding the markers.
def test_an_invalid_count_knob_echoes_no_value() -> None:
    with pytest.raises(ExecutionError) as err:
        select_execution_adapter(fpe_chunk_count=f"{URL} {CELL} {INT_ID}")  # type: ignore[arg-type]
    _assert_clean(err.value, "invalid_execution_knob", "runtime")


# 6. validate_plan with the markers as a rejected provider.
def test_validate_plan_with_a_rejected_provider_reports_the_code_and_no_value() -> None:
    result = validate_plan(
        _valid_config(provider=f"{URL} {CELL} {INT_ID}"), _profile(), decoy_engine_version=_VERSION
    )
    assert result.ok is False and result.plan is None and result.error is not None
    error = result.error
    serialized = json.dumps(dataclasses.asdict(error))
    for text in (error.message, str(error.path), serialized, repr(result)):
        for marker in MARKERS:
            assert marker not in text
    assert error.code == "unknown_provider"
    assert error.code.namespace == "plan"  # type: ignore[attr-defined]
    assert isinstance(error.message, str) and error.message
    assert error.path is None or all(part.isidentifier() for part in error.path.split("."))
    assert json.loads(serialized)["code"] == "unknown_provider"


def test_reasons_registry_still_has_every_code_used_here() -> None:
    for namespace, code in (
        ("runtime", "chunked_schema_mismatch"),
        ("runtime", "native_chunk_schema_drift"),
        ("runtime", "cyclic_work_ordering"),
        ("runtime", "date_shift_group_anchor_snapshot_misaligned"),
        ("runtime", "joint_mask_key_by_snapshot_misaligned"),
        ("runtime", "invalid_execution_knob"),
        ("plan", "unknown_provider"),
    ):
        assert reasons.find(namespace, code) is not None
