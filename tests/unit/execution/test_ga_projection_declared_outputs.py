"""GA output projection: a derive target and the stored pandas index are not undeclared columns.

At GA `unconfigured_column_policy` defaults to `error`. These jobs omit the policy, so the
release-phase default decides. Two valid jobs used to be refused: a mask job whose `derive`
target is not in `columns`, and a sequential run over a source that stores a pandas index.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine import reasons, run_pipeline
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._output_projection import enforce_output_projection
from decoy_engine.execution._transforms_gate import transform_declared_outputs
from tests.unit.execution._transform_testkit import ENGINE_VERSION, single_table_config
from tests.unit.execution.when import _write_support as ws

CODE = "undeclared_output_columns"


@pytest.fixture(autouse=True)
def _ga_phase(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("decoy_engine.release.RELEASE_PHASE", "ga")


def _run(tmp_path: Path, ops: list[dict[str, Any]]) -> pa.Table:
    table = pa.table({"id": pa.array([-2, 1, 3]), "s": ["a", "b", "c"]})
    cfg = single_table_config(tmp_path, table, transforms=ops)
    return run_pipeline(cfg, {"t": table}, engine_version=ENGINE_VERSION).outputs["t"]


def test_a_surviving_derive_target_is_a_declared_output_at_ga(tmp_path: Path) -> None:
    out = _run(tmp_path, [{"op": "derive", "column": "d", "expression": "abs(id)"}])
    assert out.column("d").to_pylist() == [2, 1, 3]


def test_a_dropped_derive_target_is_not_declared() -> None:
    config = {
        "tables": [
            {
                "name": "t",
                "transforms": [
                    {"op": "derive", "column": "d", "expression": "abs(id)"},
                    {"op": "drop_column", "columns": ["d"]},
                    {"op": "derive", "column": "e", "expression": "abs(id)"},
                ],
            }
        ]
    }
    declared = transform_declared_outputs(config)["t"]
    assert declared == {"e"}
    plan = ws.plan([("s", ws.seed("redact"))])
    with pytest.raises(ExecutionError) as refused:
        enforce_output_projection("t", ["s", "d"], plan, extra_known=declared)
    assert refused.value.code == CODE
    assert refused.value.message == reasons.catalog_summary("runtime", CODE)
    # The refusal text names no column; the warn policy reports the same undeclared set.
    (dropped,) = enforce_output_projection("t", ["s", "d"], plan, "warn", extra_known=declared)
    assert sorted(dropped.detail["undeclared_columns"]) == ["d"]
    with pytest.raises(ExecutionError) as other:
        enforce_output_projection("t", ["s", "e", "z"], plan, extra_known=declared)
    assert other.value.code == CODE
    (extra,) = enforce_output_projection("t", ["s", "e", "z"], plan, "warn", extra_known=declared)
    assert sorted(extra.detail["undeclared_columns"]) == ["z"]


def _indexed(**columns: list[Any]) -> pa.Table:
    index = pd.Index([10, 20, 30], name="g")
    return pa.Table.from_pandas(pd.DataFrame(columns, index=index), preserve_index=True)


def test_the_sequential_route_does_not_emit_the_stored_index() -> None:
    table = _indexed(a=["x", "y", "z"])
    out = ws.run_sequential(ws.plan([("a", ws.seed("redact"))]), table, bound=(("a",),))
    assert out.column_names == ["a"]
    assert out.column("a").to_pylist() == ["REDACTED"] * 3


def test_the_sequential_route_still_refuses_an_undeclared_data_column_beside_an_index() -> None:
    table = _indexed(a=["x", "y", "z"], extra=["p", "q", "r"])
    with pytest.raises(ExecutionError) as refused:
        ws.run_sequential(ws.plan([("a", ws.seed("redact"))]), table, bound=(("a",),))
    assert refused.value.code == CODE
    assert refused.value.message == reasons.catalog_summary("runtime", CODE)


def test_an_ordinary_column_named_like_the_index_field_is_refused() -> None:
    table = pa.table({"a": ["x", "y"], "__index_level_0__": [7, 8]})
    with pytest.raises(ExecutionError) as refused:
        ws.run_sequential(ws.plan([("a", ws.seed("redact"))]), table, bound=(("a",),))
    assert refused.value.code == CODE
    assert refused.value.message == reasons.catalog_summary("runtime", CODE)


def test_under_explicit_warn_the_sequential_route_still_carries_the_stored_index() -> None:
    from decoy_engine.execution import PandasExecutionAdapter
    from decoy_engine.relationships import NamespaceBinding, NamespaceRegistry

    emitted: dict[str, pa.Table] = {}
    result = PandasExecutionAdapter().run_sequential(
        ws.plan([("a", ws.seed("redact"))]),
        lambda name: _indexed(a=["x", "y", "z"]),
        config={},
        registry=ws.REG,
        relationship_graph=ws.NO_GRAPH,
        namespace_registry=NamespaceRegistry(bindings=(NamespaceBinding("nm", (("t", ("a",)),)),)),
        sink=lambda name, out: emitted.__setitem__(name, out),
        unconfigured_column_policy="warn",
    )
    assert emitted["t"].column_names == ["a", "g"]
    assert emitted["t"].column("g").to_pylist() == [10, 20, 30]
    assert result.warnings


def test_a_declared_passthrough_index_level_is_kept_under_error() -> None:
    plan = ws.plan([("a", ws.seed("redact")), ("g", ws.seed("passthrough"))])
    out = ws.run_sequential(
        plan, _indexed(a=["x", "y", "z"]), bound=(("a",),), unconfigured_column_policy="error"
    )
    assert out.column_names == ["a", "g"]
    assert out.column("g").to_pylist() == [10, 20, 30]


def test_a_derive_target_is_not_reported_as_undeclared_under_warn(tmp_path: Path) -> None:
    table = pa.table({"id": pa.array([-2, 1, 3]), "s": ["a", "b", "c"]})
    cfg = single_table_config(
        tmp_path, table, transforms=[{"op": "derive", "column": "d", "expression": "abs(id)"}]
    )
    cfg["global_settings"]["unconfigured_column_policy"] = "warn"
    result = run_pipeline(cfg, {"t": table}, engine_version=ENGINE_VERSION)
    assert result.outputs["t"].column("d").to_pylist() == [2, 1, 3]
    assert [w for w in result.warnings if w.code == "undeclared_output_columns"] == []


class _OldSignatureAdapter:
    """A delegate whose `run` accepts only the keywords the full-frame driver sent before."""

    def __init__(self) -> None:
        self.calls = 0

    def run(
        self,
        plan: Any,
        sources: Any,
        *,
        registry: Any,
        pool_cache: Any = None,
        relationship_graph: Any,
        namespace_registry: Any,
        unconfigured_column_policy: Any = None,
        generate_output_tables: Any = frozenset(),
        key_provider: Any = None,
        row_offset: int = 0,
        code_set_records: Any = None,
    ) -> str:
        self.calls += 1
        return "ran"


def test_the_full_frame_driver_sends_the_old_keywords_when_no_transform_outputs_exist() -> None:
    from decoy_engine.execution.physical.drivers import FullFrameAdapter

    delegate = _OldSignatureAdapter()
    driver = FullFrameAdapter(delegate)  # type: ignore[arg-type]
    result = driver.run(
        object(),  # type: ignore[arg-type]
        {},
        registry=object(),  # type: ignore[arg-type]
        relationship_graph=object(),  # type: ignore[arg-type]
        namespace_registry=object(),  # type: ignore[arg-type]
    )
    assert result == "ran" and delegate.calls == 1
