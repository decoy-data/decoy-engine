"""E6b: nodes that read a failed column see its cell as missing, so a derived copy, an aggregate
and a sentinel-mode expression all behave as for a missing value, never as for the raw cell.

The `hash` handler of the adapter is replaced by one that records a row error for the value 99.0
and keeps the raw cell, the way a handler that cannot mask a value does.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.execution import PandasExecutionAdapter
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._row_errors import RowError
from decoy_engine.plan._types import ColumnSeed, SeedEnvelope, TableSeed
from decoy_engine.providers_v2 import get_default_registry
from decoy_engine.relationships._graph import RelationshipGraph
from decoy_engine.relationships._namespace import NamespaceRegistry

_FAILED = 99.0


class _FailsOnLarge:
    def run(self, df: pd.DataFrame, col: str, plan_slice: Any, ctx: Any) -> Any:
        for i, value in enumerate(df[col].tolist()):
            if value == _FAILED:
                ctx.row_errors.append(RowError(col, i, "mask_error", "cannot mask"))
        return df, []


def _seed(strategy: str, config: tuple[tuple[str, Any], ...] = ()) -> ColumnSeed:
    return ColumnSeed(
        namespace="ns" if strategy == "hash" else None,
        strategy=strategy,
        provider="hash" if strategy == "hash" else "x_nobackend",
        backend_type="faker",
        backend_version="v",
        cardinality_mode="reuse",
        deterministic=strategy == "hash",
        provider_config=config,
        coherent_with=(),
    )


def _run(*readers: tuple[str, ColumnSeed]) -> pa.Table:
    per_column = (("b", _seed("hash")), *readers)
    plan = SimpleNamespace(
        seed_envelope=SeedEnvelope(
            job_seed=(0xABCD).to_bytes(8, "big"),
            per_table=(("t", TableSeed(per_column=per_column, per_group=())),),
        )
    )
    table = pa.table({name: pa.array([1.0, _FAILED, 2.0]) for name, _ in per_column})
    adapter = PandasExecutionAdapter()
    adapter._handlers["hash"] = _FailsOnLarge()  # type: ignore[assignment]
    result = adapter.run(
        plan,
        {"t": table},
        registry=get_default_registry(),
        relationship_graph=RelationshipGraph(edges=(), ordering=()),
        namespace_registry=NamespaceRegistry(bindings=()),
    )
    assert [(r.column, r.row_index) for r in result.row_errors] == [("b", 1)]
    return result.outputs["t"]


def test_an_aggregate_over_a_failed_sole_maximum_uses_the_valid_inputs() -> None:
    agg = _seed("derived_aggregate", (("op", "max"), ("column", "b")))
    out = _run(("m", agg))
    assert out.column("m").to_pylist() == [2.0, 2.0, 2.0]
    assert out.column("b").to_pylist()[1] is None


def test_a_derived_copy_with_explicit_null_is_null_at_the_failed_row() -> None:
    copy = _seed("derived", (("expression", "b"),))
    out = _run(("c", copy))
    assert out.column("c").to_pylist() == [1.0, None, 2.0]


@pytest.mark.parametrize("mode", ["sentinel", "default"])
def test_a_replacement_value_that_cannot_be_used_fails_with_a_value_free_coded_error(
    mode: str,
) -> None:
    expr = _seed("derived", (("expression", "b + 1"), ("null_propagation", mode)))
    if mode == "default":
        out = _run(("c", expr))  # the replacement 0 evaluates: no failure
        assert out.column("c").to_pylist() == [2.0, 1.0, 3.0]
        return
    with pytest.raises(ExecutionError) as exc:
        _run(("c", expr))
    assert exc.value.code == "derived_evaluation_failed"
    assert str(int(_FAILED)) not in str(exc.value)
