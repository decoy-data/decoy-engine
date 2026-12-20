"""EXACT-PRODUCED-INTS E1: generated derived columns keep exact integers on every route.

A derived literal picked by a counter gives an integer on some rows and a missing value on
others. Arrow must not infer a type from the rounded mix, and a mix no type holds is refused with
the registered value-free reason. Values are synthetic.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from decoy_engine import reasons
from decoy_engine.execution import ParquetTransactionalSink
from decoy_engine.execution._errors import ExecutionError
from decoy_engine.generation._streamed import run_generation
from decoy_engine.generation.synthesize import _generate_tables_from_config
from tests.unit.generation.test_declared_types_routes import parts
from tests.unit.generation.unique._gu_e2_support import cfg, table

BIG = 2**63 + 1
N = {"name": "n", "type": "sequence", "start": 1}


def _build(*derived: tuple[str, str]) -> dict[str, Any]:
    cols = [N, *({"name": n, "type": "derived", "expression": e} for n, e in derived)]
    return cfg([table("t", 6, cols)])


def _picked(table: pa.Table, value: int) -> list[int | None]:
    """`value` on every row whose counter is not 2, a missing cell on the others (at least one)."""
    want = [None if int(n) == 2 else value for n in table.column("n").to_pylist()]
    assert None in want
    return want


def routes(config: dict[str, Any], tmp_path: Path) -> dict[str, pa.Table]:
    prepared, kwargs = parts(copy.deepcopy(config))
    out = {"oracle": _generate_tables_from_config(prepared, **kwargs)["t"]}
    sink = ParquetTransactionalSink(tmp_path / "out")
    result = run_generation(prepared, batch_rows=4, legacy_kwargs=kwargs, sink=sink)
    assert (result.mode, result.reason) == ("streamed", "eligible")
    out["streamed"] = pq.read_table(tmp_path / "out" / "t.parquet")
    return out


def refused(config: dict[str, Any], tmp_path: Path, route: str) -> ExecutionError:
    prepared, kwargs = parts(copy.deepcopy(config))
    with pytest.raises(ExecutionError) as exc:
        if route == "oracle":
            _generate_tables_from_config(prepared, **kwargs)
        else:
            run_generation(
                prepared,
                batch_rows=4,
                legacy_kwargs=kwargs,
                sink=ParquetTransactionalSink(tmp_path / "out"),
            )
    return exc.value


def test_a_large_unsigned_literal_beside_a_missing_row_stays_exact(tmp_path: Path) -> None:
    config = _build(("u", f'{BIG} if n != "2" else None'), ("copy", "u"), ("d", f"u - {2**63}"))
    for route, got in routes(config, tmp_path).items():
        assert got.schema.field("u").type == pa.uint64(), route
        assert got.column("u").to_pylist() == _picked(got, BIG), route
        assert got.column("copy").to_pylist() == got.column("u").to_pylist(), route
        assert got.column("d").to_pylist() == _picked(got, 1), route


def test_a_signed_integer_column_is_int64(tmp_path: Path) -> None:
    config = _build(("s", '-5 if n != "2" else None'))
    for route, got in routes(config, tmp_path).items():
        assert got.schema.field("s").type == pa.int64(), route
        assert got.column("s").to_pylist() == _picked(got, -5), route


@pytest.mark.parametrize("route", ["oracle", "streamed"])
def test_an_impossible_signed_and_unsigned_mix_is_refused_value_free(
    tmp_path: Path, route: str
) -> None:
    config = _build(("m", f'{BIG} if n != "2" else -1'))
    err = refused(config, tmp_path, route)
    assert err.code == reasons.runtime.GENERATION_VALUE_TYPE_MISMATCH
    assert str(BIG) not in str(err)
    assert err.__cause__ is None and err.__context__ is None


@pytest.mark.parametrize("route", ["oracle", "streamed"])
def test_an_integer_a_float_cannot_hold_beside_a_float_is_refused(
    tmp_path: Path, route: str
) -> None:
    config = _build(("m", f'{2**53 + 1} if n != "2" else 1.5'))
    assert refused(config, tmp_path, route).code == reasons.runtime.GENERATION_VALUE_TYPE_MISMATCH


def test_float_and_text_and_empty_derived_columns_keep_arrow_inference(tmp_path: Path) -> None:
    config = _build(("f", "n * 0.5"), ("s", 'concat(n, "x")'), ("z", "None"))
    for route, got in routes(config, tmp_path).items():
        assert got.schema.field("f").type == pa.float64(), route
        assert got.schema.field("s").type == pa.string(), route
        assert got.column("z").null_count == 6, route


MARKER = "PRIVATE-CELL-7f3a9c"


@pytest.mark.parametrize("route", ["oracle", "streamed"])
def test_a_text_and_integer_mix_is_refused_without_quoting_the_cell(
    tmp_path: Path, route: str, caplog: pytest.LogCaptureFixture
) -> None:
    config = _build(("m", f'"{MARKER}" if n != "2" else 5'))
    with caplog.at_level("DEBUG"):
        err = refused(config, tmp_path, route)
    assert err.code == reasons.runtime.GENERATION_VALUE_TYPE_MISMATCH
    assert MARKER not in str(err) and MARKER not in repr(err)
    assert MARKER not in caplog.text
    assert err.__cause__ is None and err.__context__ is None
