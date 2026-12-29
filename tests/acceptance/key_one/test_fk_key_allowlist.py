"""KEY-ONE E3: a REMAP foreign key runs only over a declared pair of key types.

An orphan is minted from its raw child value, so it keys like the parent row that later holds the
same value only when the two key types are in `REMAP_KEY_PAIRS`. Every other pair is refused with
one value-free code before a row is read, on every route.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from decoy_engine import PlanCompileError
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.generation.pool._errors import GenerationError
from tests.acceptance.key_one._helpers import fk_output

CODE = "out_of_core_fk_key_dtype_unsupported"
MODES = ["sequential", "out_of_core", "auto"]
SECRET = 987654321
SECRET_TEXT = "SECRETKEYVALUE"
AWARE = datetime(2031, 5, 6, 7, 8, 9, tzinfo=timezone.utc)
NAIVE = datetime(2031, 5, 6, 7, 8, 9)

REFUSED: dict[str, tuple[pa.Array, pa.Array]] = {
    "bool/int": (pa.array([False]), pa.array([SECRET], type=pa.int64())),
    "int/bool": (pa.array([0], type=pa.int64()), pa.array([True])),
    "int/float": (pa.array([0], type=pa.int64()), pa.array([float(SECRET) + 0.5])),
    "float/int": (pa.array([0.5]), pa.array([SECRET], type=pa.int64())),
    "decimal/float": (
        pa.array([Decimal("1.50")], type=pa.decimal128(10, 2)),
        pa.array([9876.54321]),
    ),
    "float/decimal": (
        pa.array([1.5]),
        pa.array([Decimal("9876.54")], type=pa.decimal128(10, 2)),
    ),
    "string/int": (pa.array(["a"]), pa.array([SECRET], type=pa.int64())),
    "naive/aware": (
        pa.array([NAIVE], type=pa.timestamp("us")),
        pa.array([AWARE], type=pa.timestamp("us", tz="UTC")),
    ),
    "aware-us/aware-ns": (
        pa.array([AWARE], type=pa.timestamp("us", tz="UTC")),
        pa.array([AWARE], type=pa.timestamp("ns", tz="UTC")),
    ),
    "date/timestamp": (
        pa.array([date(2031, 1, 1)], type=pa.date32()),
        pa.array([NAIVE], type=pa.timestamp("us")),
    ),
}


# The pair is judged when the child is joined. On the out-of-core route the parent is masked first,
# so a parent whose own key hashing refuses its source type (float) fails there, before anything
# is published, with that check's code instead of the pair code.
OUT_OF_CORE_PARENT_REFUSES: dict[tuple[str, str], tuple[type[Exception], str]] = {
    ("float/int", "out_of_core"): (GenerationError, "float_canonicalization_unsupported"),
    ("float/decimal", "out_of_core"): (GenerationError, "float_canonicalization_unsupported"),
}
# Types that never have an equal key: the plan refuses the relationship under every orphan policy.
NEVER_MATCH = {"string/int", "naive/aware", "date/timestamp"}


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("pair", list(REFUSED))
def test_refused_pair(tmp_path: Path, pair: str, mode: str) -> None:
    parent, child = REFUSED[pair]
    error_type, code = OUT_OF_CORE_PARENT_REFUSES.get((pair, mode), (ExecutionError, CODE))
    if pair in NEVER_MATCH:
        error_type, code = PlanCompileError, "relationship_key_types_differ"
    with pytest.raises(error_type) as caught:
        fk_output(tmp_path, parent, child, mode)
    assert caught.value.code == code
    message = str(caught.value)
    assert str(SECRET) not in message and SECRET_TEXT not in message and "9876" not in message
    assert not (tmp_path / "published").exists()
    assert not list(tmp_path.glob("*.out.parquet"))


# (parent type, base parent value, child values, hash admits the pair)
ADMITTED: dict[str, tuple[pa.DataType, list[Any], pa.DataType, list[Any], bool]] = {
    "int32/int64": (pa.int32(), [0], pa.int64(), [5, 7], True),
    "uint32/int64": (pa.uint32(), [0], pa.int64(), [5, 7], True),
    "string/large_string": (pa.string(), ["a"], pa.large_string(), ["b", "c"], True),
    "naive-s/naive-ns": (
        pa.timestamp("s"),
        [datetime(2024, 1, 1)],
        pa.timestamp("ns"),
        [datetime(2024, 1, 2), datetime(2024, 1, 3, 4, 5, 6)],
        False,
    ),
    "bool/bool": (pa.bool_(), [False], pa.bool_(), [True, False], False),
    "float32/float64": (pa.float32(), [1.0], pa.float64(), [2.0, 1.5], False),
    "date32/date32": (
        pa.date32(),
        [date(2024, 1, 1)],
        pa.date32(),
        [date(2024, 1, 2), date(2024, 1, 3)],
        False,
    ),
}


@pytest.mark.parametrize("pair", list(ADMITTED))
def test_admitted_pair_parity(tmp_path: Path, pair: str) -> None:
    """The orphan's fake equals the fake it gets once the parent row exists; where `hash` admits
    the pair, the sequential output equals the out-of-core output."""
    parent_type, base, child_type, child_values, hashable = ADMITTED[pair]
    child = pa.array(child_values, type=child_type)
    orphan_parent = pa.array(base, type=parent_type)
    full_parent = pa.array(base + [v for v in child_values if v not in base], type=parent_type)
    orphan = fk_output(tmp_path / "a", orphan_parent, child, "sequential")
    matched = fk_output(tmp_path / "b", full_parent, child, "sequential")
    assert orphan == matched
    if not hashable:
        return
    seq = fk_output(tmp_path / "c", orphan_parent, child, "sequential", hashed=True)
    ooc = fk_output(tmp_path / "d", orphan_parent, child, "out_of_core")
    assert seq == ooc
    assert ooc == fk_output(tmp_path / "e", full_parent, child, "out_of_core")


@pytest.mark.parametrize(
    ("parent", "child"),
    [
        (pa.array([Decimal("1.50")], type=pa.decimal128(10, 2)), pa.array([Decimal("2.50")])),
        (
            pa.array([AWARE], type=pa.timestamp("us", tz="UTC")),
            pa.array([AWARE.replace(year=2032)], type=pa.timestamp("us", tz="UTC")),
        ),
    ],
    ids=["decimal", "aware"],
)
def test_identical_exact_pair_runs_sequential(tmp_path: Path, parent: pa.Array, child: pa.Array):
    """An identical decimal or zone-aware type is admitted: the orphan keeps its fake."""
    child = child.cast(parent.type)
    orphan = fk_output(tmp_path / "a", parent, child, "sequential")
    full = pa.concat_arrays([parent, child])
    assert orphan == fk_output(tmp_path / "b", full, child, "sequential")
