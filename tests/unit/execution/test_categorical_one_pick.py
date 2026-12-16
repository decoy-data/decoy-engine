"""MASK-VALUE-KEYED S2 round cap: one keyed categorical pick behind both routes.

The full-frame handler and the out-of-core adapter call `keyed_categorical_picks` with the same
values and the same missing mask, so a uniform pick, a weighted bucket and a bucket that sits on
a CDF threshold agree on both. The out-of-core adapter refuses a floating array (its missing mask
would not match pandas `isna()`), and a nested leaf keeps its integer key beside a fraction.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from decoy_engine.determinism import derive_index
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.execution._strategies._categorical import (
    _WEIGHTED_CDF_RES,
    CategoricalStrategyHandler,
    keyed_categorical_picks,
)
from decoy_engine.execution._strategies.nested import NestedStrategyHandler
from decoy_engine.execution.out_of_core._mask_group_b import categorical_array
from decoy_engine.generation.pool._canonicalize import faker_key_bytes
from decoy_engine.plan._types import ColumnSeed

MK = (0x0123456789).to_bytes(8, "big")
NS = "ns"
CATS = ["A", "B", "C", "D"]


@dataclass(frozen=True)
class _Ctx:
    mask_key: bytes = MK
    row_offset: int = 0
    job_seed: bytes = MK
    current_table: str = "t"
    gate_positions: Any = None
    source_snapshot_columns: Any = field(default_factory=dict)
    row_errors: list[Any] = field(default_factory=list)


def _seed(
    config: dict[str, Any], *, strategy: str = "categorical", namespace: str = NS
) -> ColumnSeed:
    return ColumnSeed(
        namespace=namespace,
        strategy=strategy,
        provider=None,
        backend_type="decoy_native",
        backend_version="1",
        cardinality_mode="bijective",
        deterministic=True,
        provider_config=tuple(sorted(config.items())),
        when=None,
    )


def _handler_picks(values: list[Any], cfg: dict[str, Any]) -> list[Any]:
    out, _ = CategoricalStrategyHandler().run(
        pd.DataFrame({"col": values}), "col", _seed(cfg), _Ctx()
    )
    return out["col"].tolist()


def _adapter_picks(values: list[Any], cfg: dict[str, Any]) -> list[Any]:
    got = categorical_array(
        pa.array(values, pa.string()), job_seed=MK, namespace=NS, deterministic=True, cfg=cfg
    )
    return got.to_pylist()


_VALUES: list[Any] = [f"v{i % 40}" if i % 7 else None for i in range(300)]
_UNIFORM: dict[str, Any] = {"categories": CATS}
_WEIGHTED: dict[str, Any] = {"categories": CATS, "weights": [4, 3, 2, 1]}


@pytest.mark.parametrize("cfg", [_UNIFORM, _WEIGHTED], ids=["uniform", "weighted"])
def test_both_adapters_pick_the_same_label_for_the_same_values_and_mask(
    cfg: dict[str, Any],
) -> None:
    from_handler = _handler_picks(_VALUES, cfg)
    from_adapter = _adapter_picks(_VALUES, cfg)
    assert from_handler == from_adapter
    # Nulls stay null and every present value is a configured label, so equality is not vacuous.
    assert [g is None for g in from_handler] == [v is None for v in _VALUES]
    assert {g for g in from_handler if g is not None} <= set(CATS)
    assert len({g for g in from_handler if g is not None}) > 1


def test_a_bucket_that_sits_on_a_cdf_threshold_takes_the_next_category_on_both_routes() -> None:
    # Weights [b, RES - b] give the CDF [b, RES], so this value's bucket equals the first
    # threshold: a right bisect puts it in the second category, a left bisect in the first.
    bucket = derive_index(MK, NS, faker_key_bytes("edge"), pool_size=_WEIGHTED_CDF_RES)
    assert 0 < bucket < _WEIGHTED_CDF_RES
    cfg = {"categories": ["lo", "hi"], "weights": [bucket, _WEIGHTED_CDF_RES - bucket]}
    assert _handler_picks(["edge"], cfg) == ["hi"]
    assert _adapter_picks(["edge"], cfg) == ["hi"]


def test_the_shared_pick_emits_null_for_every_row_the_caller_marks_missing() -> None:
    got = keyed_categorical_picks(
        ["a", "b", "c"],
        [False, True, False],
        key=MK,
        namespace=NS,
        categories=CATS,
        cdf=None,
    )
    assert got[1] is None
    assert got[0] in CATS
    assert got[2] in CATS


@pytest.mark.parametrize("typ", [pa.float64(), pa.float32()], ids=["f64", "f32"])
@pytest.mark.parametrize("chunked", [False, True], ids=["array", "chunked"])
def test_the_out_of_core_adapter_refuses_a_floating_array(typ: pa.DataType, chunked: bool) -> None:
    values: Any = pa.array([float("nan"), None, 1.5], typ)
    if chunked:
        values = pa.chunked_array([values])
    with pytest.raises(ExecutionError) as exc:
        categorical_array(
            values, job_seed=MK, namespace=NS, deterministic=True, cfg={"categories": ["X"]}
        )
    assert exc.value.code == "out_of_core_categorical_source_type_drift"


# 2**53 and 2**53 + 1 are different integers, and pandas float64 cannot tell them apart. Under this
# namespace and pool of four labels, 2**53 + 1 keys to "A" and 2**53 (what a float64 leaf holds) to
# "D", so a leaf that widens to float64 changes its label.
_BIG = 2**53 + 1
_NESTED_NS = "k"
_NESTED_CATS = ["A", "B", "C", "D"]
_PINNED_LABEL = "A"
_ROUNDED_LABEL = "D"


def _nested_labels(cells: list[Any]) -> list[Any]:
    seed = _seed(
        {
            "target": "$.items[*].k",
            "strategy": "categorical",
            "strategy_config": {"categories": _NESTED_CATS},
        },
        strategy="nested",
        namespace=_NESTED_NS,
    )
    out, _ = NestedStrategyHandler().run(pd.DataFrame({"data": cells}), "data", seed, _Ctx())
    return [None if c is None else json.loads(c)["items"][0]["k"] for c in out["data"]]


def test_the_fixture_keys_exact_and_rounded_integers_to_different_labels() -> None:
    exact = derive_index(MK, _NESTED_NS, faker_key_bytes(_BIG), pool_size=len(_NESTED_CATS))
    rounded = derive_index(
        MK, _NESTED_NS, faker_key_bytes(float(_BIG)), pool_size=len(_NESTED_CATS)
    )
    assert _NESTED_CATS[exact] == _PINNED_LABEL
    assert _NESTED_CATS[rounded] == _ROUNDED_LABEL


@pytest.mark.parametrize("beside", [None, 0.5], ids=["alone", "beside_a_fraction"])
def test_a_nested_integer_leaf_keeps_its_exact_key_whatever_other_leaves_hold(
    beside: float | None,
) -> None:
    cells = [json.dumps({"items": [{"k": _BIG}]})]
    if beside is not None:
        cells.append(json.dumps({"items": [{"k": beside}]}))
    assert _nested_labels(cells)[0] == _PINNED_LABEL
