"""A whole number is one group value, whatever column type holds it or stands beside it."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import PipelineConfig
from decoy_engine.execution._pipeline import run_pipeline
from decoy_engine.execution.native._determinism_protocol import provider_for
from decoy_engine.execution.native._group_key_kernel import stringify_group_by_series
from decoy_engine.generation._grouped_windowed_generators import (
    _group_key_generate,
    _grouped_series_generate,
)
from decoy_engine.generators.derivation import TABLE_KEY
from decoy_engine.transforms.group_key import group_text
from decoy_engine.transforms.grouped_series import GroupedSeriesConfig, apply_grouped_series

EXACT = 2**53


def _masked(root: Path, rule: dict[str, Any], **columns: pa.Array) -> list[Any]:
    """The column `x` a run gives for a table of `columns`, with `rule` on `x`."""
    names = [{"name": name, "strategy": "passthrough"} for name in columns]
    table = pa.table({**columns, "x": pa.array(["a"] * len(next(iter(columns.values()))))})
    source = root / "t.parquet"
    pq.write_table(table, source)
    config = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": {"type": "file", "format": "parquet", "path": str(source)}},
        "targets": {"t": {"type": "file", "format": "parquet", "path": str(root / "o.parquet")}},
        "tables": [{"name": "t", "columns": [*names, {"name": "x", **rule}]}],
    }
    validated = PipelineConfig.model_validate(config).model_dump()
    done = run_pipeline(validated, {"t": table}, engine_version="0.1.0")
    return done.outputs["t"].column("x").to_pylist()


def _series(root: Path, generator: str, ids: list[int], group: Any, order: Any) -> list[Any]:
    config = {"group_by": "g", "order_by": "o", "generator": generator, "max_step": 9}
    rule = {"strategy": "grouped_series", "provider_config": config}
    return _masked(root, rule, g=pa.array(ids, group), o=pa.array(range(len(ids)), order))


@pytest.mark.parametrize("order", [pa.int64(), pa.uint64(), pa.float64()], ids=str)
@pytest.mark.parametrize("group", [pa.int64(), pa.uint64()], ids=str)
def test_neighbouring_large_ids_are_two_groups(tmp_path: Path, group: Any, order: Any) -> None:
    ids = [EXACT] * 3 + [EXACT + 1] * 3
    assert _series(tmp_path, "cumcount", ids, group, order) == [0, 1, 2, 0, 1, 2]
    walk = _series(tmp_path, "monotone_walk", ids, group, order)
    assert walk[0] == walk[3] == 1
    assert walk == _series(tmp_path, "monotone_walk", ids, pa.int64(), pa.int64())


@pytest.mark.parametrize("order", [pa.uint64(), pa.float64()], ids=str)
def test_a_walk_does_not_depend_on_the_type_of_the_order_column(tmp_path: Path, order: Any) -> None:
    ids = [1, 1, 1, 2, 2, 2]
    expected = _series(tmp_path, "monotone_walk", ids, pa.int64(), pa.int64())
    assert _series(tmp_path, "monotone_walk", ids, pa.int64(), order) == expected


def _keys(root: Path, values: list[Any], kind: Any) -> list[Any]:
    rule = {"strategy": "group_key", "provider_config": {"group_by": "g"}}
    return _masked(root, rule, g=pa.array(values, kind))


@pytest.mark.parametrize("kind", [pa.float32(), pa.float64()], ids=str)
def test_a_whole_float_has_the_key_of_the_integer_and_the_text(tmp_path: Path, kind: Any) -> None:
    ids = [101, 0, -7, None]
    expected = _keys(tmp_path, ids, pa.int64())
    assert expected[3] is None and len(set(expected)) == 4
    assert (
        _keys(tmp_path, [str(i) if i is not None else None for i in ids], pa.string()) == expected
    )
    assert _keys(tmp_path, [float(i) if i is not None else None for i in ids], kind) == expected
    assert _keys(tmp_path, [-0.0], kind) == [expected[1]]


def test_a_float_that_is_no_exact_integer_keeps_its_own_text(tmp_path: Path) -> None:
    values = [101.5, float(EXACT), float(EXACT) * 2, float("inf")]
    texts = [str(v) for v in values]
    assert _keys(tmp_path, values, pa.float64()) == _keys(tmp_path, texts, pa.string())
    largest = [float(EXACT - 1)]
    assert _keys(tmp_path, largest, pa.float64()) == _keys(tmp_path, [EXACT - 1], pa.int64())


# A generate column as the config hands it over: it knows its table.
_GENERATED = {TABLE_KEY: "t", "name": "x", "group_by": "g"}


@pytest.mark.parametrize("generator", ["cumcount", "monotone_walk"])
def test_a_generated_table_keeps_large_ids_apart_beside_an_empty_one(generator: str) -> None:
    col = {**_GENERATED, "order_by": "o", "generator": generator, "max_step": 9}
    ids = [EXACT, EXACT, EXACT + 1, EXACT + 1, None]
    got = _grouped_series_generate(col, len(ids), 7, {"g": ids, "o": list(range(len(ids)))})
    first = got[0]
    assert got[2] == first and got[1] >= first


def test_a_generated_group_key_keeps_large_ids_apart_beside_an_empty_one() -> None:
    col = _GENERATED
    keys = _group_key_generate(col, 3, 7, {"g": [EXACT, EXACT + 1, None]})
    alone = _group_key_generate(col, 2, 7, {"g": [EXACT, EXACT + 1]})
    assert keys == [*alone, None] and keys[0] != keys[1]


@pytest.mark.parametrize(
    "labels",
    [
        pd.Series([float("nan"), float("nan")]),
        pd.Series([pd.NA, pd.NA], dtype="Int64"),
        pd.Series([1, pd.NA, pd.NA], dtype="Int64"),
    ],
    ids=["float-nan", "all-na", "na-beside-a-value"],
)
def test_missing_group_labels_are_one_group(labels: pd.Series) -> None:
    config = GroupedSeriesConfig.from_dict({"group_by": "g", "order_by": "o"})
    frame = pd.DataFrame({"g": labels, "o": range(len(labels))})
    counted = apply_grouped_series(config, frame, seed=b"s" * 8, namespace="n")
    assert list(counted)[-2:] == [0, 1]


@pytest.mark.parametrize(
    "values",
    [
        pd.Series([101.0, None], dtype="category"),
        pd.Series(["101", None], dtype="category"),
        pd.Series(pd.to_datetime(["2024-01-01", None])),
        pd.Series([101, None], dtype="Int64"),
        pd.Series([True, False]),
    ],
    ids=["float-category", "text-category", "datetime", "nullable-int", "bool"],
)
def test_the_native_text_of_a_group_value_is_the_text_the_key_is_made_from(
    values: pd.Series,
) -> None:
    expected = [None if pd.isna(v) else group_text(v) for v in values]
    assert stringify_group_by_series(values).to_pylist() == expected


def test_a_nan_beside_a_null_in_a_nullable_float_is_the_same_missing_group() -> None:
    labels = pd.Series(
        pd.arrays.FloatingArray(np.array([np.nan, np.nan, 0.0]), np.array([False, False, True]))
    )
    frame = pd.DataFrame({"g": labels, "o": [2, 0, 1]})
    config = GroupedSeriesConfig.from_dict({"group_by": "g", "order_by": "o"})
    assert list(apply_grouped_series(config, frame, seed=b"s" * 8, namespace="n")) == [2, 0, 1]
    assert stringify_group_by_series(labels).to_pylist() == [None, None, None]


def _walk(labels: list[Any], kind: str | None = None) -> list[int]:
    config = GroupedSeriesConfig.from_dict(
        {"group_by": "g", "order_by": "o", "generator": "monotone_walk", "max_step": 9}
    )
    frame = pd.DataFrame({"g": pd.Series(labels, dtype=kind), "o": range(len(labels))})
    return list(apply_grouped_series(config, frame, seed=b"s" * 8, namespace="n"))


def test_a_walk_takes_the_text_of_its_group_value() -> None:
    assert _walk([101.0] * 4) == _walk([101] * 4) == _walk(["101"] * 4)


def test_the_missing_group_does_not_walk_like_the_text_none() -> None:
    assert _walk([None] * 6, "object") != _walk(["None"] * 6)


@pytest.mark.parametrize("label", [float("nan"), "nan", pd.NA], ids=["nan", "text-nan", "na"])
def test_the_native_walk_and_the_python_walk_take_the_same_stream(label: Any) -> None:
    provider = provider_for("mask.grouped_series_monotone_walk")
    native = provider.walk(b"s" * 8, "n", label, 6, start=1, step=1, max_step=9)
    assert native == _walk([label] * 6, "object")


def test_a_missing_label_does_not_walk_like_the_text_nan_on_the_native_route() -> None:
    provider = provider_for("mask.grouped_series_monotone_walk")
    walks = [
        provider.walk(b"s" * 8, "n", label, 6, start=1, step=1, max_step=9)
        for label in (float("nan"), "nan")
    ]
    assert walks[0] != walks[1]
