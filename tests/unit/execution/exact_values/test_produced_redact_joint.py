"""Produced values keep their exact integers: redact (both list builds) and joint_mask outputs.

EXACT-PRODUCED-INTS E4. A literal or a reference value that is an integer, written beside a
missing cell, used to go through a Python list that pandas read as `float64`. Values are
synthetic.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa

from decoy_engine.execution._strategies._redact import RedactHandler
from decoy_engine.plan._types import ColumnSeed
from decoy_engine.reference_tables import ReferenceTable
from decoy_engine.transforms.joint_mask import JointMaskConfig, apply_joint_mask

BIG = 2**53 + 1
U64_BIG = 2**63 + 5
_SEED = b"\x07" * 32


def _redact(
    df: pd.DataFrame, redact_with: Any, *, nested_child: bool = False
) -> tuple[pd.Series, str]:
    plan = ColumnSeed(
        namespace=None,
        strategy="redact",
        provider=None,
        backend_type="decoy_native",
        backend_version="1",
        cardinality_mode="bijective",
        deterministic=False,
        provider_config=(("redact_with", redact_with),),
    )
    ctx = SimpleNamespace(nested_outer_column="outer" if nested_child else "")
    out, _ = RedactHandler().run(df.copy(), "c", plan, ctx)  # type: ignore[arg-type]
    return out["c"], str(out["c"].dtype)


def _values(series: pd.Series) -> list[Any]:
    return [None if pd.isna(v) else int(v) for v in series]


def test_a_nested_child_literal_beside_a_missing_cell_stays_exact() -> None:
    # A nested child writes JSON leaves, so it always takes the list build.
    got, dtype = _redact(
        pd.DataFrame({"c": pd.array([1, None, 3], dtype="Int64")}), BIG, nested_child=True
    )
    assert dtype == "Int64"
    assert _values(got) == [BIG, None, BIG]


def test_the_fallback_branch_keeps_the_literal_exact() -> None:
    # A mixed object column makes `pa.array` raise, so the Arrow kernel is skipped.
    df = pd.DataFrame({"c": pd.Series([1, "a", None], dtype=object)})
    got, dtype = _redact(df, BIG)
    assert dtype == "Int64"
    assert _values(got) == [BIG, BIG, None]


def test_a_string_literal_is_unchanged() -> None:
    got, dtype = _redact(pd.DataFrame({"c": ["a", None, "b"]}), "XX")
    assert dtype == "object"
    assert got.tolist() == ["XX", None, "XX"]


def _config(rows: dict[str, list[Any]], columns: tuple[str, ...]) -> JointMaskConfig:
    n = len(next(iter(rows.values())))
    data = {"id": pa.array(range(n), pa.int64())}
    for name, cells in rows.items():
        fits = all(not isinstance(v, int) or v < 2**63 for v in cells)
        data[name] = pa.array(cells, None if fits else pa.uint64())
    table = ReferenceTable(pa.table(data), "synthetic")
    return JointMaskConfig(columns=columns, reference="synthetic", key_by="k", _table=table)


def _joint(config: JointMaskConfig, n: int) -> pd.DataFrame:
    frame = pd.DataFrame({"k": [f"k{i}" for i in range(n)], "big": ["x"] * n})
    return apply_joint_mask(frame, config, mode="gen", job_seed=_SEED, table="t")


def test_a_reference_integer_beside_a_missing_reference_cell_stays_exact() -> None:
    out = _joint(_config({"big": [BIG, None]}, ("big",)), 40)
    assert str(out["big"].dtype) == "Int64"
    assert set(_values(out["big"])) == {BIG, None}


def test_a_reference_integer_past_int64_stays_exact() -> None:
    out = _joint(_config({"big": [U64_BIG, None]}, ("big",)), 40)
    assert str(out["big"].dtype) == "UInt64"
    assert set(_values(out["big"])) == {U64_BIG, None}


def test_a_null_free_reference_integer_column_is_an_integer_column() -> None:
    out = _joint(_config({"big": [BIG, BIG + 2]}, ("big",)), 40)
    assert str(out["big"].dtype) == "int64"
    assert set(_values(out["big"])) == {BIG, BIG + 2}


def test_reference_text_columns_are_unchanged() -> None:
    out = _joint(_config({"big": ["a", None]}, ("big",)), 40)
    assert out["big"].dtype == object
    assert set(out["big"].tolist()) == {"a", None}


def test_rows_stay_whole_across_target_columns() -> None:
    config = _config({"big": [1, 2, 3, 4], "name": ["a", "b", "c", "d"]}, ("big", "name"))
    out = _joint(config, 30)
    pairs = {(int(a), b) for a, b in zip(out["big"], out["name"], strict=True)}
    assert pairs <= {(1, "a"), (2, "b"), (3, "c"), (4, "d")}


def test_an_empty_frame_keeps_the_target_column() -> None:
    out = _joint(_config({"big": [1, 2]}, ("big",)), 0)
    assert "big" in out.columns
    assert len(out) == 0
